#include <Arduino.h>
#include <FS.h>
#include <SD_MMC.h>
#include "esp_heap_caps.h"

#include "pin_config.h"
#include "config.h"
#include "gfx_lvgl.h"
#include "bmp565.h"
#include "slippy_map.h"
#include "gps_nmea.h"
#include "serial_cli.h"

/* =========================
   Global render context
   ========================= */
struct App {
  lv_obj_t   *img_obj = nullptr;
  lv_img_dsc_t dsc{};

  uint16_t *canvas768 = nullptr;
  uint16_t *view466   = nullptr;
  uint16_t *rot466    = nullptr;

  double lat = 0.0, lon = 0.0;
  float  heading_deg = 0.0f;
  bool   have_fix = false;

  int last_tile_x = 0, last_tile_y = 0;
  bool have_last_tile = false;

  int z = DEFAULT_ZOOM;
  volatile bool pending_update = false;

  lv_obj_t *no_fix_label = nullptr;

  // serial control
  bool gps_follow = true;   // if false, manual POS overrides GPS until "GPS" command
} app;

/* =========================
   Render pipeline
   ========================= */
static void update_view_now()
{
  if (!app.have_fix) return;

  double px, py;
  lonlat_to_global_px(app.lon, app.lat, app.z, px, py);
  int tx = (int)floor(px / 256.0);
  int ty = (int)floor(py / 256.0);

  const bool need_compose = (!app.have_last_tile) || (tx != app.last_tile_x) || (ty != app.last_tile_y);
  if (need_compose) {
    compose_tiles_3x3(app.canvas768, app.z, app.lat, app.lon);
    app.last_tile_x = tx; app.last_tile_y = ty; app.have_last_tile = true;
  }

  crop_center_466(app.view466, app.canvas768, app.lat, app.lon, app.z);
  rotate_rgb565_zoom(app.rot466, app.view466, 466, 466, /*angle=*/-app.heading_deg, MAP_ZOOM);

  if (app.no_fix_label) { lv_obj_del(app.no_fix_label); app.no_fix_label = nullptr; }
  gfxlvgl_update_img(&app.dsc, app.img_obj);
}

/* =========================
   Setup
   ========================= */
static String gpsLine;     // NMEA from Serial2
static String usbLine;     // CLI from USB CDC Serial

void setup() {
  Serial.begin(115200);
  Serial2.begin(GPS_BAUD, SERIAL_8N1, GPS_RX, GPS_TX);

  if (!gfxlvgl_init()) while (true) delay(1000);

  SD_MMC.setPins(SDMMC_CLK, SDMMC_CMD, SDMMC_DATA);
  if(!SD_MMC.begin("/sdcard", true)){
    lv_obj_t *lbl = lv_label_create(lv_scr_act());
    lv_label_set_text(lbl, "SD_MMC mount failed");
    lv_obj_center(lbl);
    while (true) delay(1000);
  }

  app.canvas768 = (uint16_t*)heap_caps_malloc(768*768*2, MALLOC_CAP_SPIRAM | MALLOC_CAP_8BIT);
  app.view466   = (uint16_t*)heap_caps_malloc(466*466*2, MALLOC_CAP_SPIRAM | MALLOC_CAP_8BIT);
  app.rot466    = (uint16_t*)heap_caps_malloc(466*466*2, MALLOC_CAP_SPIRAM | MALLOC_CAP_8BIT);
  if(!app.canvas768 || !app.view466 || !app.rot466){
    lv_obj_t *lbl = lv_label_create(lv_scr_act());
    lv_label_set_text(lbl, "PSRAM alloc failed");
    lv_obj_center(lbl);
    while (true) delay(1000);
  }

  app.dsc.header.cf = LV_IMG_CF_TRUE_COLOR;
  app.dsc.header.always_zero = 0; app.dsc.header.reserved = 0;
  app.dsc.header.w = 466; app.dsc.header.h = 466;
  app.dsc.data_size = 466 * 466 * sizeof(lv_color_t);
  app.dsc.data = (const uint8_t*)app.rot466;

  app.img_obj = gfxlvgl_create_img_obj(&app.dsc);
  gfxlvgl_create_nav_pointer();              // orange pointer
  app.no_fix_label = gfxlvgl_show_no_fix();  // “No GPS Fix”

  app.z = DEFAULT_ZOOM; app.have_fix = false; app.have_last_tile = false; app.gps_follow = true;

  Serial.println("CLI ready:");
  Serial.println("  POS <lat> <lon> <heading_deg>");
  Serial.println("  Z <level>");
  Serial.println("  GPS");
}

/* =========================
   Loop
   ========================= */
void loop() {
  gfxlvgl_task();

  /* ---- Read GPS (Serial2) ---- */
  while (Serial2.available()) {
    char c = (char)Serial2.read();
    if (c == '\r') continue;
    if (c == '\n') {
      if (gpsLine.length() > 6) {
        NmeaResult res;
        if (nmea_parse_line(gpsLine, res) && res.have_fix) {
          // Only apply if GPS follow is enabled
          if (app.gps_follow) {
            app.lat = res.lat;
            app.lon = res.lon;
            // Keep north-up; if you want course-up later: app.heading_deg = res.course_deg;
            app.have_fix = true;
            app.pending_update = true;

          } else {
            // Still note that we have a fix (so map can render if user switches to GPS)
            app.have_fix = true;
          }
        }
      }
      gpsLine = "";
    } else if (gpsLine.length() < 127) {
      gpsLine += c;
    } else {
      gpsLine = ""; // overflow guard
    }
  }

  /* ---- Read USB CLI (Serial) ---- */
  while (Serial.available()) {
    char c = (char)Serial.read();
    if (c == '\r') continue;
    if (c == '\n') {
      if (usbLine.length() > 0) {
        CliCmd cmd;
        if (cli_parse_line(usbLine, cmd)) {
          switch (cmd.type) {
            case CliCmd::POS: {
              if (!isnan(cmd.lat) && !isnan(cmd.lon)) {
                // Clamp to Web Mercator bounds
                double lat = cmd.lat, lon = cmd.lon;
                if (lat < -85.0511) lat = -85.0511; if (lat > 85.0511) lat = 85.0511;
                while (lon < -180.0) lon += 360.0; while (lon > 180.0) lon -= 360.0;

                app.lat = lat; app.lon = lon;
                app.heading_deg = cmd.heading;
                app.have_fix = true;
                app.pending_update = true;
                app.gps_follow = false; // manual override
                Serial.printf("OK POS lat=%.6f lon=%.6f head=%.1f (GPS follow OFF)\n", app.lat, app.lon, app.heading_deg);
              } else {
                Serial.println("ERR POS usage: POS <lat> <lon> <heading_deg>");
              }
            } break;

            case CliCmd::ZOOM: {
              int z = cmd.zoom;
              if (z >= 0) {
                #ifdef Z_MIN
                if (z < Z_MIN) z = Z_MIN;
                #endif
                #ifdef Z_MAX
                if (z > Z_MAX) z = Z_MAX;
                #endif
                if (z != app.z) {
                  app.z = z;
                  app.have_last_tile = false; // force re-stitch
                  app.pending_update = true;
                }
                Serial.printf("OK Z=%d\n", app.z);
              } else {
                Serial.println("ERR Z usage: Z <level>");
              }
            } break;

            case CliCmd::GPS: {
              app.gps_follow = true;
              Serial.println("OK GPS follow ON");
              // We’ll re-center on next valid NMEA fix
            } break;

            default: break;
          }
        } else {
          Serial.println("ERR unknown command. Use: POS / Z / GPS");
        }
      }
      usbLine = "";
    } else if (usbLine.length() < 127) {
      usbLine += c;
    } else {
      usbLine = ""; // overflow guard
    }
  }

  if (app.pending_update && app.have_fix) {
    app.pending_update = false;
    update_view_now();
  }

  
}
