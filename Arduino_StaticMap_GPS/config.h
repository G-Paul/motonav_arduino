#pragma once
#include <Arduino.h>
#include "pin_config.h"

/* ==== Global app configuration ==== */
#ifndef TILE_ROOT
#define TILE_ROOT "/tiles"      // SD path root for tiles
#endif

// Start zoom. Must match the tiles you generated (z=15..18 commonly)
#ifndef DEFAULT_ZOOM
#define DEFAULT_ZOOM 16
#endif

// Rendering zoom (<1 shrinks the view slightly to avoid corner clipping when rotated)
#ifndef MAP_ZOOM
#define MAP_ZOOM 1.0f
#endif

// LVGL tick period
#ifndef EXAMPLE_LVGL_TICK_PERIOD_MS
#define EXAMPLE_LVGL_TICK_PERIOD_MS 2
#endif

// GPS serial parameters (pins are from pin_config.h; override here if needed)
#ifndef GPS_BAUD
#define GPS_BAUD 115200
#endif
#ifndef GPS_RX
#define GPS_RX 44
#endif
#ifndef GPS_TX
#define GPS_TX 43
#endif

// ZOOM
// #ifndef Z_MIN
// #define Z_MIN 12
// #endif
// #ifndef Z_MAX
// #define Z_MAX 20
// #endif
