#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Render GTA-style offline tiles (24-bit BMP) from OpenStreetMap, with buildings (ways + multipolygons).

Usage:
  python gta_style_tiles.py --center 22.35074,88.43763 --radius-km 8 --zooms 16,17 --out ./tiles

Deps:
  pip install pillow requests
"""

import os, math, time, argparse, requests
from collections import defaultdict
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

def bbox_for_center_radius(center_lat, center_lon, radius_km):
    dlat = radius_km / 110.574
    dlon = radius_km / (111.320 * math.cos(math.radians(center_lat)))
    return center_lat - dlat, center_lon - dlon, center_lat + dlat, center_lon + dlon

# ---------------- Overpass fetch (includes relations) ----------------
OSM_FILTER = """
[out:json][timeout:120];
(
  way["natural"="water"]({s},{w},{n},{e});
  relation["natural"="water"]["type"="multipolygon"]({s},{w},{n},{e});

  way["waterway"]({s},{w},{n},{e});

  way["leisure"="park"]({s},{w},{n},{e});
  relation["leisure"="park"]["type"="multipolygon"]({s},{w},{n},{e});

  way["landuse"~"grass|meadow|forest|farmland"]({s},{w},{n},{e});
  relation["landuse"~"grass|meadow|forest|farmland"]["type"="multipolygon"]({s},{w},{n},{e});

  way["building"]({s},{w},{n},{e});
  relation["building"]["type"="multipolygon"]({s},{w},{n},{e});

  way["highway"]({s},{w},{n},{e});
  way["railway"]({s},{w},{n},{e});
);
(._;>;);
out body;
"""

def overpass_fetch(south, west, north, east):
    q = OSM_FILTER.format(s=south, w=west, n=north, e=east)
    r = requests.post("https://overpass-api.de/api/interpreter", data={'data': q}, timeout=240)
    r.raise_for_status()
    j = r.json()
    nodes = {}
    ways  = {}
    rels  = []
    for el in j.get("elements", []):
        if el["type"] == "node":
            nodes[el["id"]] = (el["lat"], el["lon"])
    for el in j.get("elements", []):
        if el["type"] == "way":
            ways[el["id"]] = {"tags": el.get("tags", {}), "nodes": el.get("nodes", [])}
    for el in j.get("elements", []):
        if el["type"] == "relation":
            rels.append({"tags": el.get("tags", {}), "members": el.get("members", [])})
    return nodes, ways, rels

# ---------------- GTA theme palette ----------------
COL_BG         = (36, 39, 41)       # dark charcoal land
COL_WATER      = (72, 106, 120)     # teal water fill
COL_WATERLINE  = (62, 92, 105)      # waterway stroke
COL_PARK       = (70, 88, 74)       # muted green park
COL_BUILDING_F = (74, 78, 83)       # building slab fill (slightly lighter than bg)
COL_BUILDING_O = (26, 28, 30)       # building outline
COL_ROAD_FILL  = (170, 173, 174)    # road light fill
COL_ROAD_CASE  = (60, 63, 66)       # road dark casing
COL_ROAD_GLOW  = (0, 0, 0, 90)      # road halo
COL_RAIL       = (110, 110, 110)

def road_width(z, highway):
    hw = (highway or "").lower()
    base = 2.0 if z <= 15 else 3.0 if z == 16 else 4.0 if z == 17 else 5.0
    if "motorway" in hw:     return base + 4.0
    if "trunk" in hw:        return base + 3.0
    if "primary" in hw:      return base + 2.0
    if "secondary" in hw:    return base + 1.5
    if "tertiary" in hw:     return base + 1.0
    if "residential" in hw:  return base + 0.5
    if "service" in hw:      return max(1.5, base)
    if "track" in hw:        return max(1.5, base - 0.5)
    return max(1.5, base)

# ---------------- Geometry helpers ----------------
def pix_in_tile(lat, lon, z, tx, ty):
    gx, gy = lonlat_to_global_px(lon, lat, z)
    return int(round(gx - tx*256)), int(round(gy - ty*256))

def draw_polyline(draw, coords, z, tx, ty, color, width):
    pts = [(pix_in_tile(lat, lon, z, tx, ty)) for (lat, lon) in coords]
    if len(pts) >= 2:
        draw.line(pts, fill=color, width=int(max(1, round(width))), joint="curve")

def draw_polygon(draw, coords, z, tx, ty, fill, outline=None, outline_w=1):
    pts = [(pix_in_tile(lat, lon, z, tx, ty)) for (lat, lon) in coords]
    if len(pts) >= 3:
        draw.polygon(pts, fill=fill, outline=outline)
        if outline and outline_w > 1:
            # beef up outline
            draw.line(pts + [pts[0]], fill=outline, width=outline_w)

# --------- Multipolygon assembly (outer/inner rings from member ways) ---------
def assemble_rings(member_way_ids, ways, nodes):
    """Chain member ways into closed rings (list of list of (lat,lon))."""
    # Build sequences of node lists
    segments = []
    for wid in member_way_ids:
        w = ways.get(wid)
        if not w: continue
        nids = w["nodes"]
        if len(nids) < 2: continue
        segments.append(list(nids))

    # Index endpoints -> segments
    start_map = defaultdict(list)
    end_map   = defaultdict(list)
    for i, seg in enumerate(segments):
        start_map[seg[0]].append(i)
        end_map[seg[-1]].append(i)

    used = [False]*len(segments)
    rings = []

    for i in range(len(segments)):
        if used[i]: continue
        ring = segments[i][:]
        used[i] = True

        # grow forward
        while ring[0] != ring[-1]:
            tail = ring[-1]
            # find a segment whose start or end matches tail
            nxt = None; rev = False
            for j in range(len(segments)):
                if used[j] or j == i: continue
                s = segments[j]
                if s[0] == tail: nxt = j; rev = False; break
                if s[-1] == tail: nxt = j; rev = True; break
            if nxt is None:
                break  # open ring; give up
            used[nxt] = True
            seq = segments[nxt][:]
            if rev: seq.reverse()
            ring.extend(seq[1:])  # append without duplicating joint
            if len(ring) > 2 and ring[0] == ring[-1]:
                break
        # Only accept closed rings
        if len(ring) >= 4 and ring[0] == ring[-1]:
            # map node ids to lat/lon; drop if any missing
            coords = []
            ok = True
            for nid in ring:
                if nid not in nodes: ok=False; break
                coords.append(nodes[nid])
            if ok:
                rings.append(coords)
    return rings

def extract_polygons_from_relation(rel, ways, nodes):
    """Return list of (outer, [inners]) rings in lat/lon for a MP relation."""
    outers, inners = [], []
    outer_ids, inner_ids = [], []
    for m in rel.get("members", []):
        if m.get("type") != "way": continue
        role = (m.get("role") or "").lower()
        if role == "outer" or role == "":
            outer_ids.append(m["ref"])
        elif role == "inner":
            inner_ids.append(m["ref"])
    outer_rings = assemble_rings(outer_ids, ways, nodes)
    inner_rings = assemble_rings(inner_ids, ways, nodes)
    # we won't do ring-in-ring assignment; just attach all inners to all outers
    res = []
    for o in outer_rings:
        res.append((o, inner_rings))
    return res

# ---------------- Render one tile ----------------
def render_tile(nodes, ways, rels, z, tx, ty, out_dir, debug_borders=False):
    im = Image.new("RGB", (256, 256), COL_BG)
    dr = ImageDraw.Draw(im, "RGBA")

    # --- Polygons (relations first so big lakes/parks draw correctly) ---
    for r in rels:
        tg = r["tags"]
        if tg.get("type") != "multipolygon": continue
        use_water = (tg.get("natural") == "water" or tg.get("landuse") == "reservoir")
        use_park  = (tg.get("leisure") == "park" or tg.get("landuse") in ("grass","meadow","forest","farmland"))
        use_bldg  = ("building" in tg)

        if not (use_water or use_park or use_bldg):
            continue

        for outer, inners in extract_polygons_from_relation(r, ways, nodes):
            # outer
            if use_water:
                draw_polygon(dr, outer, z, tx, ty, COL_WATER)
            elif use_park:
                draw_polygon(dr, outer, z, tx, ty, COL_PARK)
            elif use_bldg:
                draw_polygon(dr, outer, z, tx, ty, COL_BUILDING_F, outline=COL_BUILDING_O, outline_w=2)
            # holes
            if inners:
                carve = COL_BG if not use_water else COL_BG  # same bg carve for simplicity
                for inn in inners:
                    draw_polygon(dr, inn, z, tx, ty, carve)

    # Way-polygons: water/park/building
    for wid, w in ways.items():
        tg = w["tags"]
        nids = w["nodes"]
        if len(nids) < 3: continue
        # closed?
        if nids[0] != nids[-1]: continue
        coords = []
        ok=True
        for nid in nids:
            if nid not in nodes: ok=False; break
            coords.append(nodes[nid])
        if not ok or len(coords) < 3: continue

        if tg.get("natural") == "water" or tg.get("landuse") == "reservoir":
            draw_polygon(dr, coords, z, tx, ty, COL_WATER)
        elif tg.get("leisure") == "park" or tg.get("landuse") in ("grass","meadow","forest","farmland"):
            draw_polygon(dr, coords, z, tx, ty, COL_PARK)
        elif "building" in tg:
            draw_polygon(dr, coords, z, tx, ty, COL_BUILDING_F, outline=COL_BUILDING_O, outline_w=2)

    # Waterways (rivers/streams)
    for wid, w in ways.items():
        tg = w["tags"]
        if "waterway" in tg:
            ww = tg["waterway"]
            width = 2.0 if ww in ("stream","ditch","drain") else 3.0 if ww in ("canal") else 4.0
            coords = [(nodes[nid]) for nid in w["nodes"] if nid in nodes]
            if len(coords) >= 2:
                draw_polyline(dr, coords, z, tx, ty, COL_WATERLINE, width)

    # Railways
    for wid, w in ways.items():
        tg = w["tags"]
        if "railway" in tg:
            coords = [(nodes[nid]) for nid in w["nodes"] if nid in nodes]
            if len(coords) >= 2:
                draw_polyline(dr, coords, z, tx, ty, COL_RAIL, 2.0 if z <= 16 else 3.0)

    # Roads (glow → casing → fill)
    for phase in ("glow","case","fill"):
        for wid, w in ways.items():
            tg = w["tags"]
            if "highway" not in tg: continue
            coords = [(nodes[nid]) for nid in w["nodes"] if nid in nodes]
            if len(coords) < 2: continue
            width = road_width(z, tg["highway"])
            if phase == "glow":
                draw_polyline(dr, coords, z, tx, ty, COL_ROAD_GLOW, width + 4.0)
            elif phase == "case":
                draw_polyline(dr, coords, z, tx, ty, COL_ROAD_CASE, width + 2.0)
            else:
                draw_polyline(dr, coords, z, tx, ty, COL_ROAD_FILL, width)

    if debug_borders:
        dr.rectangle([(0,0),(255,255)], outline=(90,90,90), width=1)

    out_path = os.path.join(out_dir, str(z), str(tx), f"{ty}.bmp")
    os.makedirs(os.path.dirname(out_path), exist_ok=True)
    im.save(out_path, format="BMP")

# ---------------- Main ----------------
def main():
    ap = argparse.ArgumentParser(description="GTA-style OSM tile renderer (24-bit BMP) with buildings.")
    ap.add_argument("--center", required=True, help="lat,lon  e.g. 22.35074,88.43763")
    ap.add_argument("--radius-km", type=float, required=True, help="radius around center")
    ap.add_argument("--zooms", required=True, help="comma list, e.g. 16,17 or 15,16,17,18")
    ap.add_argument("--out", required=True, help="output tiles folder (root)")
    ap.add_argument("--debug-borders", action="store_true", help="draw thin tile borders")
    args = ap.parse_args()

    lat0, lon0 = map(float, args.center.split(","))
    south, west, north, east = bbox_for_center_radius(lat0, lon0, args.radius_km)

    print(f"[*] Overpass bbox: S={south:.5f} W={west:.5f} N={north:.5f} E={east:.5f}")
    print("[*] Fetching OSM data (ways + relations)…")
    nodes, ways, rels = overpass_fetch(south, west, north, east)
    print(f"[*] Nodes: {len(nodes)}  Ways: {len(ways)}  Relations: {len(rels)}")
    if not ways and not rels:
        print("[!] No data returned; try a larger radius or different area.")
        return

    zooms = [int(z.strip()) for z in args.zooms.split(",") if z.strip()]
    for z in zooms:
        # tile ranges
        x0, y0 = deg2num(north, west, z)
        x1, y1 = deg2num(south, east, z)
        xs = range(min(x0,x1), max(x0,x1)+1)
        ys = range(min(y0,y1), max(y0,y1)+1)
        total = len(xs)*len(ys)
        print(f"[*] Rendering Z={z} → {total} tiles (x:{xs.start}-{xs.stop-1}, y:{ys.start}-{ys.stop-1})")

        done = 0; t0 = time.time()
        for tx in xs:
            for ty in ys:
                render_tile(nodes, ways, rels, z, tx, ty, args.out, args.debug_borders)
                done += 1
                if done % 50 == 0:
                    dt = time.time()-t0
                    print(f"  - {done}/{total} tiles ({dt:.1f}s)")

    print("[*] Done. Copy the /tiles folder to your SD card.")

if __name__ == "__main__":
    main()
