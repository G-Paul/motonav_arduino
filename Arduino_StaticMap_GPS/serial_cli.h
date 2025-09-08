#pragma once
#include <Arduino.h>

struct CliCmd {
  enum Type { NONE, POS, ZOOM, GPS } type = NONE;
  double lat = 0.0;
  double lon = 0.0;
  float  heading = 0.0f;
  int    zoom = -1;
};

/* Parse one console line. Supports:
   - POS <lat> <lon> <heading_deg>
   - Z <level>
   - GPS
   Returns true if line parsed (even if incomplete/invalid args), false if not a CLI cmd.
*/
bool cli_parse_line(const String& line, CliCmd& out);
