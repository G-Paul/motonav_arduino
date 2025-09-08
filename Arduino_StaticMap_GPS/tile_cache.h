#pragma once
#include <Arduino.h>
#include <FS.h>

/* One 256x256 RGB565 tile = 256*256*2 = 131072 bytes */
#ifndef TILE_CACHE_CAP
#define TILE_CACHE_CAP 28        // ~3.5 MiB in PSRAM (adjust to taste)
#endif

#ifndef PREFETCH_RADIUS
#define PREFETCH_RADIUS 2        // 5x5 around center
#endif

/* Initialize the cache (allocs PSRAM per tile). Returns false if OOM. */
bool tile_cache_init();

/* Clear all entries (keeps allocations). */
void tile_cache_reset();

/* Returns pointer to cached tile if present & valid, else nullptr (non-blocking). */
uint16_t* tile_cache_peek(int z, int x, int y);

/* Queue a prefetch if not cached. Non-blocking. Returns true if queued. */
bool tile_cache_request(int z, int x, int y);

/* Service one queued load (blocking SD read/parse).
   - max_ms: time budget (0 = load at most one tile).
   Returns true if a tile was loaded. */
bool tile_cache_service(uint32_t max_ms = 0);

/* Convenience: enqueue a prioritized 5×5 neighborhood around (tx,ty). */
void tile_cache_prefetch_around(int z, int tx, int ty, float heading_deg = NAN);

/* Utility for wrapping/clamping tile coords. */
int  tile_wrap_x(int z, int x);
int  tile_clamp_y(int z, int y);
