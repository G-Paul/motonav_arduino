#include "slippy_map.h"
#include <FS.h>
#include <SD_MMC.h>
#include <math.h>
#include "config.h"
#include "bmp565.h"
#include "tile_cache.h"


#ifndef M_PI
#define M_PI 3.14159265358979323846
#endif

static inline int floor_div256(double px){ return (int)floor(px / 256.0); }

void lonlat_to_global_px(double lon, double lat, int z, double &px, double &py){
  double n = (double)(1<<z) * 256.0;
  px = (lon + 180.0) / 360.0 * n;
  double s = sin(lat * M_PI/180.0);
  py = (1.0 - log((1.0 + s)/(1.0 - s)) / (2.0*M_PI)) / 2.0 * n;
}

void global_px_to_lonlat(double px, double py, int z, double &lon, double &lat){
  double n = (double)(1<<z) * 256.0;
  lon = px / n * 360.0 - 180.0;
  double yy = M_PI * (1.0 - 2.0 * (py / n));
  lat = (180.0 / M_PI) * atan(sinh(yy));
}

bool compose_tiles_3x3(uint16_t *canvas768, int z, double centerLat, double centerLon)
{
  // Clear to black
  for (int i=0;i<768*768;i++) canvas768[i] = 0x0000;

  // Determine center tile
  double px, py; lonlat_to_global_px(centerLon, centerLat, z, px, py);
  int tx = floor_div256(px);
  int ty = floor_div256(py);

  // Stitch 3×3 tiles into the canvas
  for (int dy=-1; dy<=1; ++dy){
    for (int dx=-1; dx<=1; ++dx){
      int X = tx + dx, Y = ty + dy;
      char path[160];
      snprintf(path, sizeof(path), "%s/%d/%d/%d.bmp", TILE_ROOT, z, X, Y);
      File f = SD_MMC.open(path, FILE_READ);
      if(!f) continue;
      bmp_blit_tile(f, canvas768, 768, 768, (dx+1)*256, (dy+1)*256);
      f.close();
    }
  }
  return true;
}


void crop_center_466(uint16_t *dst466, const uint16_t *src768, double centerLat, double centerLon, int z)
{
  double px, py; lonlat_to_global_px(centerLon, centerLat, z, px, py);
  int tx = floor_div256(px);
  int ty = floor_div256(py);
  double ux = px - tx*256;
  double uy = py - ty*256;

  // In our 3×3 placement, (tx,ty) is tile index (1,1) -> top-left pixel (256,256)
  int centerX = 256 + (int)round(ux);
  int centerY = 256 + (int)round(uy);

  int x0 = centerX - 233;
  int y0 = centerY - 233;

  for(int y=0; y<466; ++y){
    const uint16_t *src = src768 + (y0 + y) * 768 + x0;
    uint16_t *dst = dst466 + y * 466;
    memcpy(dst, src, 466 * sizeof(uint16_t));
  }
}

void rotate_rgb565_zoom(uint16_t *dst, const uint16_t *src, int w, int h, float angle_deg, float zoom){
  const float cx = (w - 1) * 0.5f;
  const float cy = (h - 1) * 0.5f;
  const float theta = angle_deg * (float)M_PI / 180.0f;
  const float ct = cosf(theta), st = sinf(theta);
  const float invz = zoom <= 0.f ? 1.f : (1.f/zoom);

  // Clear to black
  for (int i=0;i<w*h;i++) dst[i] = 0x0000;

  // Nearest-neighbor rotate
  for(int y=0; y<h; ++y){
    float dy = ((float)y - cy) * invz;
    for(int x=0; x<w; ++x){
      float dx = ((float)x - cx) * invz;
      float sx = cx + ( dx*ct + dy*st);
      float sy = cy + (-dx*st + dy*ct);
      int isx = (int)roundf(sx), isy = (int)roundf(sy);
      if((unsigned)isx < (unsigned)w && (unsigned)isy < (unsigned)h){
        dst[y*w + x] = src[isy*w + isx];
      }
    }
  }
}
