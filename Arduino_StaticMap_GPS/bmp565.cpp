#include "bmp565.h"

/* Minimal BMP headers (little endian) */
#pragma pack(push,1)
struct BMPHeader {
  uint16_t bfType;       // 'BM'
  uint32_t bfSize;
  uint16_t r1, r2;
  uint32_t bfOffBits;

  uint32_t biSize;       // 40
  int32_t  biWidth;
  int32_t  biHeight;     // +ve=bottom-up, -ve=top-down
  uint16_t biPlanes;     // 1
  uint16_t biBitCount;   // 16 or 24
  uint32_t biCompression;// 0=BI_RGB, 3=BI_BITFIELDS
  uint32_t biSizeImage;
  int32_t  biXPelsPerMeter;
  int32_t  biYPelsPerMeter;
  uint32_t biClrUsed;
  uint32_t biClrImportant;
};
#pragma pack(pop)

bool bmp_blit_tile(File &f, uint16_t *dst, int dstW, int dstH, int dstX, int dstY){
  BMPHeader h;
  if (f.read((uint8_t*)&h, sizeof(h)) != sizeof(h)) return false;
  if (h.bfType != 0x4D42 || h.biPlanes != 1) return false;

  bool ok=false;
  if (h.biBitCount == 24 && h.biCompression == 0) ok = true;
  if (h.biBitCount == 16 && (h.biCompression == 0 || h.biCompression == 3)) ok = true;
  if (!ok) return false;

  const int w = h.biWidth;
  const int H = abs(h.biHeight);
  const bool bottomUp = (h.biHeight > 0);
  const uint32_t rowBytes = (h.biBitCount == 24) ? ((w*3 + 3)&~3) : ((w*2 + 3)&~3);

  std::unique_ptr<uint8_t[]> row(new uint8_t[rowBytes]);
  if(!row) return false;

  for(int y=0; y<H; ++y){
    int srcRow = bottomUp ? (H-1-y) : y;
    f.seek(h.bfOffBits + srcRow * rowBytes);
    if (f.read(row.get(), rowBytes) != (int)rowBytes) return false;

    uint16_t *line = dst + (dstY + y) * dstW + dstX;
    if (h.biBitCount == 24){
      for (int x=0; x<w; ++x){
        uint8_t b=row[x*3+0], g=row[x*3+1], r=row[x*3+2];
        line[x] = (uint16_t)((r>>3)<<11 | (g>>2)<<5 | (b>>3));
      }
    } else {
      const uint16_t *src16 = reinterpret_cast<const uint16_t*>(row.get());
      for (int x=0; x<w; ++x) line[x] = src16[x]; // already RGB565
    }
  }
  return true;
}
