#include "tile_cache.h"
#include "bmp565.h"
#include "config.h"
#include <SD_MMC.h>
#include <esp_heap_caps.h>

struct Tile {
  int z = -1, x = -1, y = -1;
  uint16_t *data = nullptr;   // 256x256 RGB565
  uint32_t last_used = 0;     // LRU (millis)
  bool valid = false;         // true if data filled
};

static Tile *g_tiles = nullptr;
static int   g_cap = TILE_CACHE_CAP;

/* Simple FIFO queue for requests */
struct Req { int z, x, y; };
static Req g_queue[128];
static uint16_t g_qhead = 0, g_qtail = 0;

static inline bool q_empty(){ return g_qhead == g_qtail; }
static inline bool q_full(){ return (uint16_t)(g_qtail + 1) == g_qhead; }
static inline void q_push(const Req &r){ if(!q_full()){ g_queue[g_qtail++] = r; } }
static inline bool q_pop(Req &r){
  if(q_empty()) return false;
  r = g_queue[g_qhead++]; return true;
}

/* ------------ helpers ------------ */
int tile_wrap_x(int z, int x){
  int n = 1 << z;
  int m = x % n; if (m < 0) m += n; return m;
}
int tile_clamp_y(int z, int y){
  int n = (1 << z) - 1;
  if (y < 0) return 0;
  if (y > n) return n;
  return y;
}
static int find_match(int z, int x, int y){
  for(int i=0;i<g_cap;i++){
    if(g_tiles[i].valid && g_tiles[i].z==z && g_tiles[i].x==x && g_tiles[i].y==y) return i;
  }
  return -1;
}
static int find_free_or_evict(){
  // free slot?
  for(int i=0;i<g_cap;i++) if(!g_tiles[i].data) return i;
  // else LRU victim
  uint32_t best = 0xFFFFFFFF; int vi = 0;
  for(int i=0;i<g_cap;i++){
    if(g_tiles[i].last_used < best){ best = g_tiles[i].last_used; vi = i; }
  }
  return vi;
}

/* ------------ public API ------------ */
bool tile_cache_init(){
  if (g_tiles) return true;
  g_tiles = (Tile*)heap_caps_calloc(g_cap, sizeof(Tile), MALLOC_CAP_8BIT | MALLOC_CAP_SPIRAM);
  if(!g_tiles) return false;
  // pre-alloc data buffers so loads don’t fragment later
  for(int i=0;i<g_cap;i++){
    g_tiles[i].data = (uint16_t*)heap_caps_malloc(256*256*2, MALLOC_CAP_SPIRAM | MALLOC_CAP_8BIT);
    if(!g_tiles[i].data) return false;
  }
  return true;
}
void tile_cache_reset(){
  if(!g_tiles) return;
  for(int i=0;i<g_cap;i++){
    g_tiles[i].valid = false;
    g_tiles[i].z = g_tiles[i].x = g_tiles[i].y = -1;
    g_tiles[i].last_used = 0;
  }
  g_qhead = g_qtail = 0;
}

uint16_t* tile_cache_peek(int z, int x, int y){
  if(!g_tiles) return nullptr;
  x = tile_wrap_x(z, x);
  y = tile_clamp_y(z, y);
  int idx = find_match(z,x,y);
  if(idx < 0) return nullptr;
  g_tiles[idx].last_used = millis();
  return g_tiles[idx].data;
}

bool tile_cache_request(int z, int x, int y){
  x = tile_wrap_x(z, x);
  y = tile_clamp_y(z, y);
  if (find_match(z,x,y) >= 0) return false;       // already cached
  if (q_full()) return false;
  // avoid duplicates already queued
  for(uint16_t i=g_qhead; i!=g_qtail; ++i){
    uint16_t k = i;
    if (k >= (uint16_t) (sizeof(g_queue)/sizeof(g_queue[0]))) k = 0; // not needed in this linear inc scheme but safe
  }
  // Very small duplicate check (linear)
  for(uint16_t i=g_qhead; i<g_qtail; ++i){
    if (g_queue[i].z==z && g_queue[i].x==x && g_queue[i].y==y) return false;
  }
  q_push(Req{z,x,y});
  return true;
}

static bool load_tile_into_slot(int slot, int z, int x, int y){
  char path[160];
  snprintf(path, sizeof(path), "%s/%d/%d/%d.bmp", TILE_ROOT, z, x, y);
  File f = SD_MMC.open(path, FILE_READ);
  if(!f) {
    // Mark invalid (don’t keep stale zxy)
    g_tiles[slot].valid = false;
    return false;
  }
  // Decode BMP directly into the tile buffer (256x256)
  bool ok = bmp_blit_tile(f, g_tiles[slot].data, 256, 256, 0, 0);
  f.close();
  if(!ok){
    g_tiles[slot].valid = false;
    return false;
  }
  g_tiles[slot].z = z; g_tiles[slot].x = x; g_tiles[slot].y = y;
  g_tiles[slot].last_used = millis();
  g_tiles[slot].valid = true;
  return true;
}

bool tile_cache_service(uint32_t max_ms){
  if(!g_tiles || q_empty()) return false;
  uint32_t t0 = millis();

  Req r;
  if(!q_pop(r)) return false;

  // already cached due to race? (another service earlier)
  if (find_match(r.z, r.x, r.y) >= 0) return true;

  int slot = find_free_or_evict();
  bool ok = load_tile_into_slot(slot, r.z, r.x, r.y);
  (void)ok;

  if (max_ms){
    uint32_t dt = millis() - t0;
    if (dt >= max_ms) return ok;
  }
  return ok;
}

/* Bias prefetch order by heading so tiles "ahead" load first */
static float dot_heading(int dx, int dy, float hdg_deg){
  if (isnan(hdg_deg)) return 0.f;
  float a = hdg_deg * (float)M_PI / 180.f;
  float hx = sinf(a), hy = -cosf(a); // heading 0=N => vector (0,-1)
  float nx = (float)dx, ny = (float)dy;
  float len = sqrtf(nx*nx + ny*ny); if (len < 1e-6f) return 1.f;
  nx/=len; ny/=len;
  return nx*hx + ny*hy; // higher = more aligned
}

void tile_cache_prefetch_around(int z, int tx, int ty, float heading_deg){
  const int n = 1 << z;
  struct Item { int x,y; float prio; };
  Item items[(PREFETCH_RADIUS*2+1)*(PREFETCH_RADIUS*2+1)];
  int cnt=0;
  for(int dy=-PREFETCH_RADIUS; dy<=PREFETCH_RADIUS; ++dy){
    for(int dx=-PREFETCH_RADIUS; dx<=PREFETCH_RADIUS; ++dx){
      int X = tile_wrap_x(z, tx+dx);
      int Y = tile_clamp_y(z, ty+dy);
      float r = sqrtf((float)(dx*dx+dy*dy));
      float h = dot_heading(dx,dy,heading_deg);
      float pr = (PREFETCH_RADIUS+1 - r) + h*0.5f; // nearer first, then heading
      items[cnt++] = Item{X,Y,pr};
    }
  }
  // simple selection sort by prio desc
  for(int i=0;i<cnt;i++){
    int best=i;
    for(int j=i+1;j<cnt;j++) if(items[j].prio > items[best].prio) best=j;
    if(best!=i){ Item t=items[i]; items[i]=items[best]; items[best]=t; }
    // skip center if already cached
    if (tile_cache_peek(z, items[i].x, items[i].y)) continue;
    tile_cache_request(z, items[i].x, items[i].y);
  }
}
