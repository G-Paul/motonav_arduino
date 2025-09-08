#pragma once
#include <Arduino.h>

/* Parsed NMEA result (we only need position now; speed/course kept for future use) */
struct NmeaResult {
  bool   have_fix = false;
  double lat = 0.0;
  double lon = 0.0;
  float  speed_kn = NAN;     // from RMC, if present
  float  course_deg = NAN;   // from RMC, if present
};

/* Parse a full NMEA sentence (String with '$'..'*XX'), checking checksum.
   Handles $--RMC and $--GGA. Returns true if parsed; result.have_fix==true for valid fix. */
bool nmea_parse_line(const String &line, NmeaResult &out);
