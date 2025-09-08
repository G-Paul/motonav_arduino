import argparse, math, requests, sys
from io import BytesIO
from PIL import Image, ImageDraw
from pyproj import Transformer

# --- Args ---
p = argparse.ArgumentParser(description="Generate monochrome map bitmap from OSM roads.")
p.add_argument("--lat", type=float, required=True, help="Center latitude")
p.add_argument("--lon", type=float, required=True, help="Center longitude")
p.add_argument("--radius", type=int, default=200, help="Radius in meters (e.g., 200)")
p.add_argument("--size", type=int, default=466, help="Image size (square), default 466")
p.add_argument("--thickness", type=int, default=3, help="Baseline road thickness in px")
p.add_argument("--outfile", type=str, default="map_466x466", help="Output base filename (no extension)")
args = p.parse_args()

LAT, LON = args.lat, args.lon
R = args.radius
SIZE = args.size
CENTER = SIZE // 2
PADDING = 0  # keep 0; you can add margin if you like

# pixels per meter to fit the chosen radius into the image radius
px_per_m = (CENTER - PADDING) / R

# Local projection centered at (LAT, LON) using Transverse Mercator
transformer = Transformer.from_crs(
    "EPSG:4326",
    f"+proj=tmerc +lat_0={LAT} +lon_0={LON} +k=1 +x_0=0 +y_0=0 +ellps=WGS84",
    always_xy=True
)

# --- Fetch roads from Overpass ---
# Highway-only ways within R meters of (LAT, LON)
overpass = "https://overpass-api.de/api/interpreter"
query = f"""
[out:json][timeout:25];
(
  way(around:{R},{LAT},{LON})["highway"];
);
(._;>;);
out geom;
"""
print("Querying Overpass…", file=sys.stderr)
resp = requests.post(overpass, data=query)
resp.raise_for_status()
data = resp.json()

# Highway class → thickness multiplier
CLASS_W = {
    "motorway": 1.8, "trunk": 1.6,
    "primary": 1.4, "secondary": 1.2, "tertiary": 1.1,
    "residential": 1.0, "unclassified": 1.0, "living_street": 1.0,
    "service": 0.9, "track": 0.8, "path": 0.8, "footway": 0.8, "cycleway": 0.8
}

# --- Draw roads to grayscale image ---
img = Image.new("L", (SIZE, SIZE), 0)    # black background
draw = ImageDraw.Draw(img)

def to_xy(lat, lon):
    x, y = transformer.transform(lon, lat)   # meters relative to center
    sx = CENTER + x * px_per_m
    sy = CENTER - y * px_per_m
    return (sx, sy)

count = 0
for el in data.get("elements", []):
    if el.get("type") != "way": 
        continue
    tags = el.get("tags", {})
    hw = tags.get("highway", "")
    geom = el.get("geometry")
    if not geom or len(geom) < 2: 
        continue

    # choose thickness
    w = max(1, round(args.thickness * CLASS_W.get(hw, 1.0)))

    # polyline -> list of (x,y)
    pts = [to_xy(p["lat"], p["lon"]) for p in geom]

    # draw with joints: draw segment-by-segment (ImageDraw supports width)
    draw.line(pts, fill=255, width=w, joint="curve")
    count += 1

print(f"Drew {count} ways.", file=sys.stderr)

# Optional: mask outside circle (to mimic round display)
mask = Image.new("L", (SIZE, SIZE), 0)
mdraw = ImageDraw.Draw(mask)
mdraw.ellipse((PADDING, PADDING, SIZE-PADDING-1, SIZE-PADDING-1), fill=255)
img = Image.composite(img, Image.new("L", (SIZE, SIZE), 0), mask)

# Save preview PNG
png_path = f"{args.outfile}_map.png"
img.save(png_path)
print(f"Saved {png_path}")

# --- 1-bit export (packed bits, MSB first per byte) ---
img1 = img.convert("1")  # threshold to 1-bit
raw1 = img1.tobytes()    # already packed 8 pixels/byte, row-major, MSB first

h1_path = f"{args.outfile}_1b.h"
with open(h1_path, "w") as f:
    f.write("// 1-bit packed bitmap, MSB first per byte\n")
    f.write(f"// Size: {SIZE}x{SIZE}\n")
    f.write(f"#define MAP_W {SIZE}\n#define MAP_H {SIZE}\n\n")
    f.write(f"const unsigned char mapBits[{len(raw1)}] = {{\n  ")
    for i, b in enumerate(raw1):
        f.write(f"0x{b:02X},")
        if (i + 1) % 16 == 0:
            f.write("\n  ")
        else:
            f.write(" ")
    f.write("\n};\n")
print(f"Saved {h1_path}  ({len(raw1)} bytes)")

# --- RGB565 export (white=0xFFFF, black=0x0000) ---
rgb = img.convert("RGB")
w, h = rgb.size
rgb565 = bytearray()
px = rgb.load()
for y in range(h):
    for x in range(w):
        r, g, b = px[x, y]
        # map to 565 (here it's just black/white, but this works for grayscale too)
        r5 = (r >> 3) & 0x1F
        g6 = (g >> 2) & 0x3F
        b5 = (b >> 3) & 0x1F
        val = (r5 << 11) | (g6 << 5) | b5
        rgb565.append(val >> 8)
        rgb565.append(val & 0xFF)

h2_path = f"{args.outfile}_rgb565.h"
with open(h2_path, "w") as f:
    f.write("// RGB565 bitmap (2 bytes/pixel)\n")
    f.write(f"// Size: {SIZE}x{SIZE}\n")
    f.write(f"#define MAP_W {SIZE}\n#define MAP_H {SIZE}\n\n")
    f.write(f"const unsigned short mapRGB565[{w*h}] = {{\n  ")
    # emit as 0xFFFF/0x0000 pairs (read from rgb565 bytes)
    for i in range(0, len(rgb565), 2):
        val = (rgb565[i] << 8) | rgb565[i+1]
        f.write(f"0x{val:04X},")
        if ((i//2)+1) % 12 == 0:
            f.write("\n  ")
        else:
            f.write(" ")
    f.write("\n};\n")
print(f"Saved {h2_path}  ({len(rgb565)} bytes)")
