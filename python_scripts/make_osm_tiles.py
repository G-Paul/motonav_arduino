# save as make_osm_tiles.py
# pip install requests pillow pyproj

import os, math, requests
from PIL import Image, ImageDraw
from pyproj import Transformer

# --- CONFIG ---
LAT, LON = 22.35074, 88.43763  #Home
Z = 18                         # zoom (17..18 good for 200–500 m windows)
TILE_RADIUS = 2                # how many tiles around center (2 => 5x5 pack)
OUT_DIR = "tiles"              # output folder: tiles/Z/X/Y.bmp
ROAD_W = {"motorway":3,"trunk":3,"primary":2,"secondary":2,"tertiary":2,
          "residential":2,"unclassified":2,"service":2,"track":1,"path":1,
          "footway":1,"cycleway":1}

def latlon_to_tile_xy(lat, lon, z):
    n = 2 ** z
    xt = (lon + 180.0) / 360.0 * n
    yt = (1.0 - math.log(math.tan(math.radians(lat)) + 1.0/math.cos(math.radians(lat))) / math.pi) / 2.0 * n
    return xt, yt

def tile_bounds(x, y, z):
    n = 2**z
    lon1 = x / n * 360.0 - 180.0
    lat1 = math.degrees(math.atan(math.sinh(math.pi * (1 - 2*y / n))))
    lon2 = (x+1) / n * 360.0 - 180.0
    lat2 = math.degrees(math.atan(math.sinh(math.pi * (1 - 2*(y+1) / n))))
    # returns (minlat, minlon, maxlat, maxlon)
    return (lat2, lon1, lat1, lon2)

def lonlat_to_global_px(lon, lat, z):
    n = 2**z * 256
    x = (lon + 180.0) / 360.0 * n
    y = (1.0 - math.log(math.tan(math.radians(lat)) + 1.0/math.cos(math.radians(lat))) / math.pi) / 2.0 * n
    return x, y

# center tile
xt, yt = latlon_to_tile_xy(LAT, LON, Z)
xc, yc = int(math.floor(xt)), int(math.floor(yt))

# overall bbox to download once
xmin, ymin = xc - TILE_RADIUS, yc - TILE_RADIUS
xmax, ymax = xc + TILE_RADIUS, yc + TILE_RADIUS
minlat, minlon, maxlat, maxlon = 90, 180, -90, -180
for y in range(ymin, ymax+1):
    for x in range(xmin, xmax+1):
        lat2, lon1, lat1, lon2 = tile_bounds(x, y, Z)
        minlat = min(minlat, lat2); maxlat = max(maxlat, lat1)
        minlon = min(minlon, lon1); maxlon = max(maxlon, lon2)

# fetch OSM ways once
print("Downloading OSM roads for bbox:", minlat, minlon, maxlat, maxlon)
overpass = "https://overpass-api.de/api/interpreter"
query = f"""
[out:json][timeout:60];
way({minlat},{minlon},{maxlat},{maxlon})["highway"];
(._;>;);
out geom;
"""
r = requests.post(overpass, data=query)
r.raise_for_status()
data = r.json()

# build output tiles
for y in range(ymin, ymax+1):
    for x in range(xmin, xmax+1):
        # create empty tile (black background)
        img = Image.new("RGB", (256,256), (0,0,0))
        draw = ImageDraw.Draw(img)

        # top-left of this tile in global pixel space
        gx0, gy0 = x*256, y*256

        # draw each way (polyline)
        for el in data.get("elements", []):
            if el.get("type") != "way": continue
            tags = el.get("tags", {})
            hw = tags.get("highway")
            if not hw: continue
            w = ROAD_W.get(hw, 1)
            geom = el.get("geometry")
            if not geom or len(geom) < 2: continue

            pts = []
            for p in geom:
                px, py = lonlat_to_global_px(p["lon"], p["lat"], Z)
                pts.append((px - gx0, py - gy0))   # tile-local pixels

            # draw clipped automatically
            draw.line(pts, fill=(255,255,255), width=w, joint="curve")

        # ensure folder
        p = os.path.join(OUT_DIR, str(Z), str(x))
        os.makedirs(p, exist_ok=True)
        img.save(os.path.join(p, f"{y}.bmp"), format="BMP")
        print("wrote", f"tiles/{Z}/{x}/{y}.bmp")
