#pragma once
#include <Arduino.h>

/* Web Mercator helpers */
void lonlat_to_global_px(double lon, double lat, int z, double &px, double &py);
void global_px_to_lonlat(double px, double py, int z, double &lon, double &lat);

/* Compose a 3×3 grid of 256×256 tiles around center into a 768×768 canvas.
   Looks up tiles at: TILE_ROOT/z/x/y.bmp (from config.h) using SD_MMC. */
bool compose_tiles_3x3(uint16_t *canvas768, int z, double centerLat, double centerLon);

/* Crop a 466×466 view centered on lat/lon from the 3×3 canvas. */
void crop_center_466(uint16_t *dst466, const uint16_t *src768, double centerLat, double centerLon, int z);

/* Software rotate (nearest) + optional zoom of a 466×466 RGB565 image. */
void rotate_rgb565_zoom(uint16_t *dst, const uint16_t *src, int w, int h, float angle_deg, float zoom);
