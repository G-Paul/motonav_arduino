#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Generate simple colored OSM tiles (24-bit BMP) for your device.

- One Overpass query for the bounding box (radius around center)
- Draws: water, parks/greens, buildings, roads & waterways
- Saves to /tiles/{z}/{x}/{y}.bmp (24-bit BI_RGB)

Usage:
  python color_tiles_osm.py --center 22.35074,88.43763 --radius-km 10 --zooms 16,17 --out ./tiles

Requires:
  pip install pillow requests
"""

import os, math, time, argparse, requests
from PIL import Image, ImageDraw

# ---------------- Slippy helpers ----------------

def lonlat_to_global_px(lon, lat, z):
    n = (1<<z) * 256.0
    x = (lon + 180.0) / 360.0 * n
    s = math.sin(math.radians(lat))
    y = (1.0 - math.log((1.0 + s)/(1.0 - s)) / (2.0*math.pi)) / 2.0 * n
    return x, y

def deg2num(lat, lon, z):
    x, y = lonlat_to_global_px(lon, lat, z)
    return int(x//256), int(y//256)

def tile_bounds(x, y, z):
    # returns south, west, north, east (lat/lon)
    n = 1 << z
    lon_w = x / n * 360.0 - 180.0
    lon_e = (x+1) / n * 360.0 - 180.0
    def merc2lat(a): return math.degrees(math.atan(math.sinh(math.pi * (1 - 2*a))))
    lat_n = merc2lat(y / n)
    lat_s = merc2lat((y+1) / n)
    return lat_s, lon_w, lat_n, lon_e

def bbox_for_center_radius(center_lat, center_lon, radius_km):
    # approximate degrees
    dlat = radius_km / 110.574
    dlon = radius_km / (111.320 * math.cos(math.radians(center_lat)))
    south = center_lat - dlat
    north = center_lat + dlat
    west  = center_lon - dlon
    east  = center_lon + dlon
    return south, west, north, east

# ---------------- Overpass fetch ----------------

OSM_FILTER = """
[out:json][timeout:60];
(
  way["natural"="water"]({s},{w},{n},{e});
  way["waterway"]({s},{w},{n},{e});
  way["leisure"="park"]({s},{w},{n},{e});
  way["landuse"~"grass|meadow|forest|farmland"]({s},{w},{n},{e});
  way["building"]({s},{w},{n},{e});
  way["highway"]({s},{w},{n},{e});
);
(._;>;);
out body;
"""

def overpass_fetch(south, west, north, east):
    q = OSM_FILTER.format(s=south, w=west, n=north, e=east)
    url = "https://overpass-api.de/api/interpreter"
    r = requests.post(url, data={'data': q}, timeout=120)
    r.raise_for_status()
    j = r.json()
    nodes = {}
    ways = []
    for el in j.get("elements", []):
        if el["type"] == "node":
            nodes[el["id"]] = (el["lat"], el["lon"])
    for el in j.get("elements", []):
        if el["type"] == "way":
            coords = []
            ok = True
            for nid in el.get("nodes", []):
                if nid in nodes:
                    coords.append(nodes[nid])
                else:
                    ok = False
                    break
            if ok and coords:
                ways.append({"tags": el.get("tags", {}), "coords": coords})
    return ways

# ---------------- Styling ----------------

# Colors (RGB)
COL_BG       = (246, 246, 246)   # light land
COL_WATER    = (178, 211, 255)   # blue
COL_PARK     = (198, 234, 196)   # green-ish
COL_BUILDING = (220, 208, 192)   # tan
COL_RIVER    = (160, 190, 240)   # light blue
COL_ROAD_MJ  = (255, 255, 255)   # major roads white
COL_ROAD_MD  = (255, 255, 255)   # medium roads white
COL_ROAD_MN  = (255, 255, 255)   # minor roads white
COL_ROAD_OUT = (180, 180, 180)   # grey casing (optional - we’ll skip casing for simplicity)

# Simple width by class (in pixels; tweak per zoom)
def road_width(z, highway_tag):
    hw = (highway_tag or "").lower()
    base = 1.5 if z <= 15 else 2.0 if z == 16 else 3.0 if z == 17 else 4.0
    if "motorway" in hw:     return base + 2.5
    if "trunk" in hw:        return base + 2.0
    if "primary" in hw:      return base + 1.5
    if "secondary" in hw:    return base + 1.0
    if "tertiary" in hw:     return base + 0.5
    if "residential" in hw:  return base + 0.0
    if "service" in hw:      return base - 0.5
    if "track" in hw:        return max(1.0, base - 0.75)
    return max(1.0, base - 0.5)

def road_color(highway_tag):
    hw = (highway_tag or "").lower()
    if any(k in hw for k in ("motorway","trunk","primary")): return COL_ROAD_MJ
    if any(k in hw for k in ("secondary","tertiary")):       return COL_ROAD_MD
    return COL_ROAD_MN

# ---------------- Drawing helpers ----------------

def pix_in_tile(lat, lon, z, tile_x, tile_y):
    gx, gy = lonlat_to_global_px(lon, lat, z)
    return int(round(gx - tile_x*256)), int(round(gy - tile_y*256))

def draw_polyline(draw, coords, z, tx, ty, color, width):
    pts = []
    for (lat, lon) in coords:
        x, y = pix_in_tile(lat, lon, z, tx, ty)
        pts.append((x, y))
    if len(pts) >= 2:
        draw.line(pts, fill=color, width=int(max(1, round(width))))

def is_closed(coords):
    return len(coords) >= 3 and coords[0] == coords[-1]

def draw_polygon(draw, coords, z, tx, ty, fill):
    pts = []
    for (lat, lon) in coords:
        x, y = pix_in_tile(lat, lon, z, tx, ty)
        pts.append((x, y))
    if len(pts) >= 3:
        draw.polygon(pts, fill=fill)

# ---------------- Render one tile ----------------

def render_tile(ways, z, tx, ty, out_dir):
    im = Image.new("RGB", (256, 256), COL_BG)
    dr = ImageDraw.Draw(im, "RGBA")

    # Background polys: water, parks/landuse greens
    for w in ways:
        tg = w["tags"]
        coords = w["coords"]
        if is_closed(coords):
            if tg.get("natural") == "water" or tg.get("landuse") == "reservoir":
                draw_polygon(dr, coords, z, tx, ty, COL_WATER)
            elif tg.get("leisure") == "park" or (tg.get("landuse") in ("grass","meadow","forest","farmland")):
                draw_polygon(dr, coords, z, tx, ty, COL_PARK)

    # Buildings (under roads so roads stay visible)
    for w in ways:
        tg = w["tags"]
        if "building" in tg and is_closed(w["coords"]):
            draw_polygon(dr, w["coords"], z, tx, ty, COL_BUILDING)

    # Waterways (rivers/streams)
    for w in ways:
        tg = w["tags"]
        if "waterway" in tg:
            ww = tg["waterway"]
            width = 2.0 if ww in ("stream") else 3.0 if ww in ("canal") else 4.0
            draw_polyline(dr, w["coords"], z, tx, ty, COL_RIVER, width)

    # Roads on top
    for w in ways:
        tg = w["tags"]
        if "highway" in tg:
            col = road_color(tg["highway"])
            width = road_width(z, tg["highway"])
            draw_polyline(dr, w["coords"], z, tx, ty, col, width)

    # Save 24-bit BMP (BI_RGB)
    out_path = os.path.join(out_dir, str(z), str(tx), f"{ty}.bmp")
    os.makedirs(os.path.dirname(out_path), exist_ok=True)
    im.save(out_path, format="BMP")

# ---------------- Main ----------------

def main():
    ap = argparse.ArgumentParser(description="Generate colored OSM BMP tiles for your device.")
    ap.add_argument("--center", required=True, help="lat,lon  e.g. 22.35074,88.43763")
    ap.add_argument("--radius-km", type=float, required=True, help="radius around center")
    ap.add_argument("--zooms", required=True, help="comma list, e.g. 16,17 or 15,16,17,18")
    ap.add_argument("--out", required=True, help="output tiles folder (root)")
    args = ap.parse_args()

    lat0, lon0 = map(float, args.center.split(","))
    south, west, north, east = bbox_for_center_radius(lat0, lon0, args.radius_km)

    print(f"[*] Overpass bbox: S={south:.5f} W={west:.5f} N={north:.5f} E={east:.5f}")
    print("[*] Fetching OSM data (one request)…")
    ways = overpass_fetch(south, west, north, east)
    print(f"[*] Ways fetched: {len(ways)}")
    if not ways:
        print("[!] No data returned; try a larger radius or a different area.")
        return

    zooms = [int(z.strip()) for z in args.zooms.split(",") if z.strip()]
    for z in zooms:
        x0, y0 = deg2num(north, west, z)  # NW corner
        x1, y1 = deg2num(south, east, z)  # SE corner
        # Ensure inclusive range
        xs = range(min(x0,x1), max(x0,x1)+1)
        ys = range(min(y0,y1), max(y0,y1)+1)
        total = len(xs)*len(ys)
        print(f"[*] Rendering Z={z} → {total} tiles (x:{xs.start}-{xs.stop-1}, y:{ys.start}-{ys.stop-1})")

        done = 0
        t0 = time.time()
        for tx in xs:
            for ty in ys:
                render_tile(ways, z, tx, ty, args.out)
                done += 1
                if done % 50 == 0:
                    dt = time.time()-t0
                    print(f"  - {done}/{total} tiles ({dt:.1f}s)")

    print("[*] Done. Copy the /tiles folder to your SD card.")

if __name__ == "__main__":
    main()
