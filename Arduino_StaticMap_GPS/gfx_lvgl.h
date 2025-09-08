#pragma once
#include <lvgl.h>

/* Initialize display, LVGL draw buf, tick timer, and screen bg */
bool gfxlvgl_init();

/* Create an LVGL image object centered on the screen, bound to an
   lv_img_dsc_t that points to your RGB565 buffer (466×466). */
lv_obj_t* gfxlvgl_create_img_obj(lv_img_dsc_t* dsc);

/* Call periodically in loop() to service LVGL */
void gfxlvgl_task();

/* Overlay: create the fixed north-up navigation pointer (orange triangle) */
// lv_obj_t* gfxlvgl_create_nav_pointer();
lv_obj_t* gfxlvgl_create_nav_pointer(int canvas_w = 44, int canvas_h = 54);

/* Overlay: “No GPS Fix” label while waiting for the first valid fix */
lv_obj_t* gfxlvgl_show_no_fix();

/* Update the LVGL image source after you’ve rendered into the backing buffer */
inline void gfxlvgl_update_img(lv_img_dsc_t* dsc, lv_obj_t* img) {
  lv_img_set_src(img, dsc);
}
