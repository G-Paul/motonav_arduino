#include "gfx_lvgl.h"
#include "Arduino_GFX_Library.h"
#include "config.h"

// These come from your panel’s pin config
#include "pin_config.h"

// ---- Internal state ----
static lv_disp_draw_buf_t s_draw_buf;
static lv_color_t s_lvbuf[LCD_WIDTH * 30]; // modest partial buffer

static Arduino_DataBus *s_bus = nullptr;
static Arduino_GFX     *s_gfx = nullptr;

static void lvgl_tick_cb(void *) { lv_tick_inc(EXAMPLE_LVGL_TICK_PERIOD_MS); }

static void rounder_cb(lv_disp_drv_t *, lv_area_t *a){
  if(a->x1 & 1) a->x1--; if(a->y1 & 1) a->y1--;
  if(!(a->x2 & 1)) a->x2++; if(!(a->y2 & 1)) a->y2++;
}

static void flush_cb(lv_disp_drv_t *disp, const lv_area_t *area, lv_color_t *color_p){
  uint32_t w = area->x2 - area->x1 + 1;
  uint32_t h = area->y2 - area->y1 + 1;
#if (LV_COLOR_16_SWAP != 0)
  s_gfx->draw16bitBeRGBBitmap(area->x1, area->y1, (uint16_t*)&color_p->full, w, h);
#else
  s_gfx->draw16bitRGBBitmap(area->x1, area->y1, (uint16_t*)&color_p->full, w, h);
#endif
  lv_disp_flush_ready(disp);
}

bool gfxlvgl_init() {
  // Init display (QSPI bus + CO5300 panel)
  s_bus = new Arduino_ESP32QSPI(LCD_CS, LCD_SCLK, LCD_SDIO0, LCD_SDIO1, LCD_SDIO2, LCD_SDIO3);
  s_gfx = new Arduino_CO5300(s_bus, LCD_RESET, 0, false, LCD_WIDTH, LCD_HEIGHT, 6, 0, 0, 0);

  if (!s_gfx->begin()) return false;
  s_gfx->Display_Brightness(255);

  //  // >>> Smoke test: draw directly via Arduino_GFX (bypasses LVGL)
  // s_gfx->fillScreen(BLACK);
  // s_gfx->fillRect(10, 10, 60, 60, 0xF800);   // small red square
  // delay(50);

  lv_init();

  lv_disp_draw_buf_init(&s_draw_buf, s_lvbuf, NULL, LCD_WIDTH * 30);

  static lv_disp_drv_t disp_drv;
  lv_disp_drv_init(&disp_drv);
  disp_drv.hor_res = LCD_WIDTH;
  disp_drv.ver_res = LCD_HEIGHT;
  disp_drv.flush_cb = flush_cb;
  disp_drv.rounder_cb = rounder_cb;
  disp_drv.draw_buf = &s_draw_buf;
  lv_disp_drv_register(&disp_drv);

  // LVGL tick timer
  const esp_timer_create_args_t tick_args = { .callback = &lvgl_tick_cb, .name = "lvgl_tick" };
  esp_timer_handle_t tick_timer = nullptr;
  esp_timer_create(&tick_args, &tick_timer);
  esp_timer_start_periodic(tick_timer, EXAMPLE_LVGL_TICK_PERIOD_MS * 1000);

  // Solid black background
  lv_obj_set_style_bg_color(lv_scr_act(), lv_color_black(), 0);
  lv_obj_set_style_bg_opa(lv_scr_act(), LV_OPA_COVER, 0);

  return true;
}

lv_obj_t* gfxlvgl_create_img_obj(lv_img_dsc_t* dsc) {
  lv_obj_t* img = lv_img_create(lv_scr_act());
  lv_img_set_src(img, dsc);
  lv_obj_center(img);
  lv_obj_move_background(img);
  return img;
}

void gfxlvgl_task() {
  lv_timer_handler();
  delay(5);
}

// Simple solid orange triangle (fixed, north-up)
lv_obj_t* gfxlvgl_create_nav_pointer(int canvas_w, int canvas_h) {
  if (canvas_w <= 0) canvas_w = 44;
  if (canvas_h <= 0) canvas_h = 54;

  size_t sz = LV_IMG_BUF_SIZE_TRUE_COLOR_ALPHA(canvas_w, canvas_h);
  uint8_t *buf = (uint8_t*)heap_caps_malloc(sz, MALLOC_CAP_8BIT | MALLOC_CAP_SPIRAM);
  if(!buf) buf = (uint8_t*)heap_caps_malloc(sz, MALLOC_CAP_8BIT);

  lv_obj_t *canvas = lv_canvas_create(lv_scr_act());
  lv_canvas_set_buffer(canvas, buf, canvas_w, canvas_h, LV_IMG_CF_TRUE_COLOR_ALPHA);
  lv_canvas_fill_bg(canvas, lv_color_black(), LV_OPA_TRANSP);

  const int cx=canvas_w/2, tip_y=12, base_y=canvas_h-8;
  const int base_half=(int)(canvas_w*0.34f);
  lv_point_t tri[3]={{cx,tip_y},{cx-base_half,base_y},{cx+base_half,base_y}};

  lv_draw_rect_dsc_t d; lv_draw_rect_dsc_init(&d);
  d.bg_color = lv_color_hex(0xE07A00);
  d.bg_opa   = LV_OPA_COVER;
  d.border_opa = 0;

  lv_canvas_draw_polygon(canvas, tri, 3, &d);
  lv_obj_center(canvas);
  lv_obj_move_foreground(canvas);
  return canvas;
}

lv_obj_t* gfxlvgl_show_no_fix() {
  lv_obj_t *lbl = lv_label_create(lv_scr_act());
  lv_obj_set_style_text_color(lbl, lv_color_hex(0xFFB000), 0);
  lv_obj_set_style_text_font(lbl, &lv_font_montserrat_20, 0);
  lv_label_set_text(lbl, "No GPS Fix");
  lv_obj_center(lbl);
  return lbl;
}
