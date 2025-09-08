import osmnx as ox
from PIL import Image, ImageOps

def make_map(lat, lon, radius=500, size=466, outfile="map.bmp"):
    # Download road graph from OpenStreetMap
    G = ox.graph_from_point((lat, lon), dist=radius, network_type='drive')

    # Plot roads only
    fig, ax = ox.plot_graph(G, node_size=0, edge_color='white',
                            bgcolor='black', show=False, close=True)

    # Save to PNG temporarily
    tempfile = "temp.png"
    fig.savefig(tempfile, dpi=100, bbox_inches='tight', pad_inches=0)

    # Convert to exact display size, 16-bit BMP (RGB565)
    img = Image.open(tempfile).convert("RGB")
    img = ImageOps.fit(img, (size, size), method=Image.LANCZOS)

    img.save(outfile, format="BMP")
    print(f"Saved {outfile} ({size}x{size})")

if __name__ == "__main__":
    make_map(12.9716, 77.5946)  # Example: Bengaluru center
