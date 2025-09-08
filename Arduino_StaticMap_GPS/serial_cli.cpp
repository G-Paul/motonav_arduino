#include "serial_cli.h"
#include <ctype.h>
#include <string.h>
#include <stdlib.h>

static void str_toupper_inplace(char *s){
  for (; *s; ++s) *s = toupper((unsigned char)*s);
}

bool cli_parse_line(const String& line, CliCmd& out) {
  out = CliCmd{};
  if (line.length() == 0) return false;

  char buf[128];
  line.substring(0, (int)min((size_t)127, (size_t)line.length())).toCharArray(buf, sizeof(buf));

  // Trim leading spaces
  char *p = buf;
  while (*p == ' ' || *p == '\t') ++p;

  // Extract first token (command)
  char cmd[8] = {0};
  int n = 0;
  while (*p && !isspace((unsigned char)*p) && n < 7) cmd[n++] = *p++;
  cmd[n] = 0;
  if (n == 0) return false;

  char cmd_up[8]; strncpy(cmd_up, cmd, sizeof(cmd_up)); cmd_up[7] = 0;
  str_toupper_inplace(cmd_up);

  // Skip whitespace after command
  while (*p == ' ' || *p == '\t') ++p;

  if (!strcmp(cmd_up, "GPS")) {
    out.type = CliCmd::GPS;
    return true;
  }

  if (!strcmp(cmd_up, "Z")) {
    // Z <level>
    int z = -1;
    if (sscanf(p, "%d", &z) == 1) {
      out.type = CliCmd::ZOOM; out.zoom = z; return true;
    } else {
      out.type = CliCmd::ZOOM; out.zoom = -1; return true; // parsed command but missing arg
    }
  }

  if (!strcmp(cmd_up, "POS")) {
    double lat=0, lon=0; float head=0;
    if (sscanf(p, "%lf %lf %f", &lat, &lon, &head) == 3) {
      out.type = CliCmd::POS; out.lat = lat; out.lon = lon; out.heading = head; return true;
    } else {
      out.type = CliCmd::POS; return true; // command recognized but args invalid
    }
  }

  return false; // not a known CLI command
}
