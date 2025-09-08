# make_tiles_radius.py
# Roads-only tile packer for offline ESP32 map
# pip install requests pillow numpy

import os, math, json, requests, numpy as np
from PIL import Image, ImageDraw

CENTER_LAT = 22.35074
CENTER_LON = 88.43763
# (zoom, radius_km) rings — tweak as you like
RINGS = [(15, 30), (16, 20), (17, 8), (18, 3)]   # ~1.0 GiB total
OUT_ROOT = "tiles"
TIMEOUT = 180

# Draw widths (px) by highway class
ROAD_W = {"motorway":3,"trunk":3,"primary":2,"secondary":2,"tertiary":2,
          "residential":2,"unclassified":2,"service":2,"track":1,
          "path":1,"footway":1,"cycleway":1}

def meters_per_tile(lat_deg, z):
    return (40075016.686 * math.cos(math.radians(lat_deg))) / (1<<z)

def bbox_from_center_radius(lat, lon, radius_km):
    dlat = radius_km / 111.0
    dlon = radius_km / (111.0 * math.cos(math.radians(lat)))
    return (lat - dlat, lon - dlon, lat + dlat, lon + dlon)  # (S,W,N,E)

def lonlat_to_global_px(lon, lat, z):
    n = (1<<z) * 256.0
    x = (lon + 180.0) / 360.0 * n
    s = math.sin(math.radians(lat))
    y = (1.0 - math.log((1.0 + s)/(1.0 - s)) / (2.0*math.pi)) / 2.0 * n
    return x, y

def latlon_to_tile_xy(lat, lon, z):
    x = (lon + 180.0) / 360.0 * (1<<z)
    y = (1.0 - math.log(math.tan(math.radians(lat)) + 1.0/math.cos(math.radians(lat))) / math.pi) / 2.0 * (1<<z)
    return int(math.floor(x)), int(math.floor(y))

def tile_range_for_bbox(z, bbox):
    S,W,N,E = bbox
    x0,y0 = latlon_to_tile_xy(N, W, z)
    x1,y1 = latlon_to_tile_xy(S, E, z)
    if x1 < x0: x0,x1 = x1,x0
    if y1 < y0: y0,y1 = y1,y0
    return x0, x1, y0, y1

def fetch_osm_roads(bbox):
    S,W,N,E = bbox
    # pad a bit so edge roads render at borders
    pad = 0.01
    S,W,N,E = S-pad, W-pad, N+pad, E+pad
    overpass = "https://overpass-api.de/api/interpreter"
    q = f"""
    [out:json][timeout:{TIMEOUT}];
    way({S},{W},{N},{E})["highway"];
    (._;>;);
    out geom;
    """
    print("Fetching OSM roads… bbox:", S, W, N, E)
    r = requests.post(overpass, data=q.encode("utf-8"), timeout=TIMEOUT+30)
    r.raise_for_status()
    data = r.json()
    ways = [el for el in data.get("elements", []) if el.get("type")=="way" and "geometry" in el]
    print(f"Got {len(ways)} ways")
    return ways

def draw_tile_rgb565(ways, z, x, y):
    # draw into 8-bit mask for crisp lines, then convert to RGB565
    mask = Image.new("L", (256,256), 0)
    d = ImageDraw.Draw(mask)

    gx0, gy0 = x*256.0, y*256.0
    for el in ways:
        hw = el.get("tags", {}).get("highway")
        if not hw: continue
        w = ROAD_W.get(hw, 1)
        geom = el["geometry"]
        if len(geom) < 2: continue
        pts = [lonlat_to_global_px(p["lon"], p["lat"], z) for p in geom]
        pts = [(px - gx0, py - gy0) for (px,py) in pts]
        d.line(pts, fill=255, width=w, joint="curve")

    # convert mask → RGB565 array: black background, white roads
    arr = np.zeros((256,256), dtype=np.uint16)
    arr[ np.array(mask) >= 128 ] = 0xFFFF  # white roads

    return arr

def write_bmp565(path, arr):
    # arr: uint16 RGB565, top-left origin
    h, w = arr.shape
    # BMP headers (BITMAPFILEHEADER + BITMAPINFOHEADER + BI_BITFIELDS masks)
    file_header_size = 14
    info_header_size = 40
    masks_size = 12
    row_bytes = w*2
    # rows padded to 4 bytes (already multiple of 4 for 256*2=512)
    image_size = row_bytes * h
    offset = file_header_size + info_header_size + masks_size
    file_size = offset + image_size

    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "wb") as f:
        # BITMAPFILEHEADER
        f.write(b"BM")
        f.write((file_size).to_bytes(4, "little"))
        f.write((0).to_bytes(2, "little"))  # reserved1
        f.write((0).to_bytes(2, "little"))  # reserved2
        f.write((offset).to_bytes(4, "little"))
        # BITMAPINFOHEADER
        f.write((info_header_size).to_bytes(4, "little"))
        f.write((w).to_bytes(4, "little", signed=True))
        f.write((h).to_bytes(4, "little", signed=True))   # positive => bottom-up
        f.write((1).to_bytes(2, "little"))                # planes
        f.write((16).to_bytes(2, "little"))               # bpp
        f.write((3).to_bytes(4, "little"))                # BI_BITFIELDS
        f.write((image_size).to_bytes(4, "little"))
        f.write((2835).to_bytes(4, "little"))             # ~72 DPI
        f.write((2835).to_bytes(4, "little"))
        f.write((0).to_bytes(4, "little"))                # colors used
        f.write((0).to_bytes(4, "little"))                # important
        # masks (R,G,B)
        f.write((0xF800).to_bytes(4, "little"))
        f.write((0x07E0).to_bytes(4, "little"))
        f.write((0x001F).to_bytes(4, "little"))
        # pixel data (bottom-up)
        for row in range(h-1, -1, -1):
            f.write(arr[row].tobytes())

def main():
    # Single fetch for the largest ring
    max_r = max(r for (_, r) in RINGS)
    bbox = bbox_from_center_radius(CENTER_LAT, CENTER_LON, max_r)
    ways = fetch_osm_roads(bbox)

    for z, rkm in RINGS:
        print(f"\n=== Rendering z={z}, radius={rkm} km ===")
        ring_bbox = bbox_from_center_radius(CENTER_LAT, CENTER_LON, rkm)
        x0,x1,y0,y1 = tile_range_for_bbox(z, ring_bbox)
        count = 0
        for y in range(y0, y1+1):
            for x in range(x0, x1+1):
                arr = draw_tile_rgb565(ways, z, x, y)
                out = os.path.join(OUT_ROOT, str(z), str(x), f"{y}.bmp")
                write_bmp565(out, arr)
                count += 1
                if count % 200 == 0:
                    print(f"… {count} tiles")
        print(f"z={z}: wrote ~{count} tiles to {OUT_ROOT}/{z}/")

if __name__ == "__main__":
    main()
