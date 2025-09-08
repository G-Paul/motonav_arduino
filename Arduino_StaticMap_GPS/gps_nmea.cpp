#include "gps_nmea.h"
#include <ctype.h>
#include <stdlib.h>

/* ---------- helpers ---------- */
static bool nmea_checksum_ok(const char *s){
  if (!s || s[0] != '$') return false;
  const char *aster = strchr(s, '*');
  if (!aster || strlen(aster) < 3) return false;
  uint8_t cksum = 0;
  for (const char *p = s+1; p < aster; ++p) cksum ^= (uint8_t)(*p);
  char hx[3] = { aster[1], aster[2], 0 };
  uint8_t want = (uint8_t)strtoul(hx, nullptr, 16);
  return cksum == want;
}

static bool parse_latlon_ddmm(const char *f_degmin, const char *f_hemi, bool isLat, double &out){
  if (!f_degmin || !*f_degmin || !f_hemi || !*f_hemi) return false;
  double val = atof(f_degmin);
  if (val <= 0) return false;
  int deg = (int)(val/100.0);
  double min = val - deg*100.0;
  double dec = deg + min/60.0;
  char h = toupper(*f_hemi);
  if (isLat && (h=='S')) dec = -dec;
  if (!isLat && (h=='W')) dec = -dec;
  out = dec;
  return true;
}

/* ---------- parser ---------- */
bool nmea_parse_line(const String &line, NmeaResult &out)
{
  out = NmeaResult(); // reset defaults

  if (line.length() < 6 || line[0] != '$') return false;

  char buf[128];
  line.substring(0, min(127, (int)line.length())).toCharArray(buf, sizeof(buf));
  if (!nmea_checksum_ok(buf)) return false;

  // RMC: $--RMC,time,status,lat,NS,lon,EW,speed,course,date,...
  if (strstr(buf, "RMC,")) {
    char *tok = strtok(buf, ",");  // $--RMC
    tok = strtok(NULL, ",");       // time
    tok = strtok(NULL, ",");       // status
    if (!tok) return false;
    bool active = (toupper(tok[0]) == 'A');

    char *latf = strtok(NULL, ",");
    char *ns   = strtok(NULL, ",");
    char *lonf = strtok(NULL, ",");
    char *ew   = strtok(NULL, ",");
    char *sp   = strtok(NULL, ","); // speed in knots
    char *crs  = strtok(NULL, ","); // course in degrees

    if (active && latf && ns && lonf && ew) {
      double lt, ln;
      if (parse_latlon_ddmm(latf, ns, true, lt) && parse_latlon_ddmm(lonf, ew, false, ln)) {
        out.have_fix = true; out.lat = lt; out.lon = ln;
        if (sp && *sp)  out.speed_kn = atof(sp);
        if (crs && *crs) out.course_deg = atof(crs);
        return true;
      }
    }
    return false;
  }

  // GGA: $--GGA,time,lat,NS,lon,EW,fix,numsats,hdop,alt,...
  if (strstr(buf, "GGA,")) {
    char *tok = strtok(buf, ","); // $--GGA
    tok = strtok(NULL, ",");      // time
    char *latf = strtok(NULL, ","); char *ns = strtok(NULL, ",");
    char *lonf = strtok(NULL, ","); char *ew = strtok(NULL, ",");
    char *fixq = strtok(NULL, ",");
    if (fixq && atoi(fixq) >= 1 && latf && ns && lonf && ew) {
      double lt, ln;
      if (parse_latlon_ddmm(latf, ns, true, lt) && parse_latlon_ddmm(lonf, ew, false, ln)) {
        out.have_fix = true; out.lat = lt; out.lon = ln;
        return true;
      }
    }
    return false;
  }

  // Unsupported sentence
  return false;
}
