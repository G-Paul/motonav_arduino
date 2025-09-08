#pragma once
#include <Arduino.h>
#include <FS.h>

/* Accepts:
   - 24bpp BMP, BI_RGB (0)
   - 16bpp BMP, BI_RGB (0) or BI_BITFIELDS (3) => RGB565

   Streams the BMP into a destination RGB565 buffer at (dstX, dstY).
*/
bool bmp_blit_tile(File &f, uint16_t *dst, int dstW, int dstH, int dstX, int dstY);
