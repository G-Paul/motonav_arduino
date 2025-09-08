#!/usr/bin/env python3
import argparse, math, sys, time, re, json
from typing import List, Tuple, Optional
import requests
import serial

# ------------------------
# Polyline decoding
# ------------------------
def decode_polyline(polyline_str: str) -> List[Tuple[float, float]]:
    """Decodes a Google Encoded Polyline into [(lat, lon), ...]."""
    coords = []
    index, lat, lng = 0, 0, 0
    length = len(polyline_str)

    while index < length:
        result, shift = 0, 0
        while True:
            if index >= length: break
            b = ord(polyline_str[index]) - 63
            index += 1
            result |= (b & 0x1f) << shift
            shift += 5
            if b < 0x20:
                break
        dlat = ~(result >> 1) if (result & 1) else (result >> 1)
        lat += dlat

        result, shift = 0, 0
        while True:
            if index >= length: break
            b = ord(polyline_str[index]) - 63
            index += 1
            result |= (b & 0x1f) << shift
            shift += 5
            if b < 0x20:
                break
        dlng = ~(result >> 1) if (result & 1) else (result >> 1)
        lng += dlng

        coords.append((lat / 1e5, lng / 1e5))
    return coords

# ------------------------
# Distance / bearing / resample
# ------------------------
def haversine_m(lat1, lon1, lat2, lon2) -> float:
    R = 6371000.0
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dphi = math.radians(lat2 - lat1)
    dlmb = math.radians(lon2 - lon1)
    a = math.sin(dphi/2)**2 + math.cos(p1)*math.cos(p2)*math.sin(dlmb/2)**2
    return 2*R*math.asin(math.sqrt(a))

def bearing_deg(lat1, lon1, lat2, lon2) -> float:
    # 0° = North, 90° = East
    phi1, phi2 = math.radians(lat1), math.radians(lat2)
    dlmb = math.radians(lon2 - lon1)
    y = math.sin(dlmb) * math.cos(phi2)
    x = math.cos(phi1)*math.sin(phi2) - math.sin(phi1)*math.cos(phi2)*math.cos(dlmb)
    brng = math.degrees(math.atan2(y, x))
    return (brng + 360.0) % 360.0

def lerp(a, b, t):
    return a + (b - a) * t

def resample_route(points: List[Tuple[float, float]], step_m: float) -> List[Tuple[float, float]]:
    """Resample along the polyline every step_m meters (includes start & end)."""
    if len(points) < 2:
        return points[:]
    # Precompute segment lengths and cumulative
    seg_len = []
    for i in range(len(points)-1):
        d = haversine_m(points[i][0], points[i][1], points[i+1][0], points[i+1][1])
        seg_len.append(d)
    cum = [0.0]
    for d in seg_len:
        cum.append(cum[-1] + d)
    total = cum[-1]
    if total == 0:
        return [points[0]]

    out = []
    s = 0.0
    while s < total:
        # find segment containing distance s
        # binary search would be nicer, linear is fine for moderate sizes
        i = 0
        while i < len(seg_len) and cum[i+1] < s:
            i += 1
        if i >= len(seg_len):
            break
        seg_s = s - cum[i]
        L = seg_len[i] if seg_len[i] > 0 else 1e-9
        t = seg_s / L
        lat = lerp(points[i][0], points[i+1][0], t)
        lon = lerp(points[i][1], points[i+1][1], t)
        out.append((lat, lon))
        s += step_m
    # Ensure final endpoint included
    if not out or out[-1] != points[-1]:
        out.append(points[-1])
    return out

# ------------------------
# Scrape Google Maps route for encoded polylines
# ------------------------
ENC_POLY_PATTS = [
    r'"encodedPolyline"\s*:\s*"([^"]+)"',
    r'"points"\s*:\s*"([^"]+)"',            # some payloads
    r'\\\"encodedPolyline\\\"\s*:\s*\\\"([^\\]+)\\\"',  # double-escaped
]

def extract_polyline_from_url(url: str, timeout=20) -> Optional[List[Tuple[float,float]]]:
    """Fetches the Maps page and extracts the longest encoded polyline."""
    try:
        # Follow short links
        resp = requests.get(url, timeout=timeout, headers={
            "User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 "
                          "(KHTML, like Gecko) Chrome/124.0 Safari/537.36"
        }, allow_redirects=True)
        resp.raise_for_status()
        html = resp.text
    except Exception as e:
        print(f"[!] Failed to fetch URL: {e}")
        return None

    candidates = []
    for patt in ENC_POLY_PATTS:
        for m in re.finditer(patt, html):
            enc = m.group(1)
            # unescape \uXXXX and backslashes if needed
            try:
                enc_clean = bytes(enc, "utf-8").decode("unicode_escape")
            except Exception:
                enc_clean = enc
            try:
                pts = decode_polyline(enc_clean)
                if len(pts) >= 2:
                    candidates.append(pts)
            except Exception:
                pass

    # Fallback: parse /dir/<lat,lon>/<lat,lon>/ segments if present
    if not candidates and "/maps/dir/" in resp.url:
        parts = resp.url.split("/maps/dir/")[-1].split("/")
        pts = []
        for p in parts:
            if "," in p:
                a, b = p.split(",", 1)
                try:
                    lat = float(a)
                    lon = float(b)
                    pts.append((lat, lon))
                except Exception:
                    pass
        if len(pts) >= 2:
            candidates.append(pts)

    if not candidates:
        return None

    # Choose the longest candidate
    def poly_len(p):
        return sum(haversine_m(p[i][0], p[i][1], p[i+1][0], p[i+1][1]) for i in range(len(p)-1))
    candidates.sort(key=poly_len, reverse=True)
    return candidates[0]

# ------------------------
# Serial send
# ------------------------
def open_serial(port: str, baud: int) -> serial.Serial:
    ser = serial.Serial(port, baudrate=baud, timeout=1)
    # give the MCU a moment in case it toggles on open
    time.sleep(1.0)
    return ser

def send_pos(ser: serial.Serial, lat: float, lon: float, heading: float):
    line = f"POS {lat:.6f} {lon:.6f} {heading:.1f}\n"
    ser.write(line.encode("ascii"))
    # Optional: read back any echo/logs
    # sys.stdout.write(ser.read_all().decode(errors="ignore"))

def send_gps_follow(ser: serial.Serial):
    ser.write(b"GPS\n")

# ------------------------
# Main
# ------------------------
def main():
    ap = argparse.ArgumentParser(description="Stream a Google Maps route over serial as POS lat lon heading")
    ap.add_argument("--url", required=True, help="Google Maps route link (can be maps.app.goo.gl short link)")
    ap.add_argument("--speed-kmh", type=float, required=True, help="Playback speed in km/h")
    ap.add_argument("--port", required=True, help="Serial port (e.g., COM7 or /dev/ttyACM0)")
    ap.add_argument("--baud", type=int, default=115200, help="Serial baud (default 115200)")
    ap.add_argument("--rate", type=float, default=5.0, help="Updates per second to device (default 5 Hz)")
    ap.add_argument("--resume-gps", action="store_true", help="Send GPS at the end to resume GPS-follow on device")
    ap.add_argument("--dry-run", action="store_true", help="Don't open serial; just print stats")
    args = ap.parse_args()

    speed_mps = args.speed_kmh * 1000.0 / 3600.0
    if speed_mps <= 0:
        print("Speed must be > 0")
        sys.exit(1)
    if args.rate <= 0:
        print("Rate must be > 0")
        sys.exit(1)

    print("[*] Fetching route…")
    pts = extract_polyline_from_url(args.url)
    if not pts or len(pts) < 2:
        print("[!] Could not extract a route from the URL. "
              "Make sure it's a directions link. You can also try opening the link in a browser and "
              "pasting the full long URL here.")
        sys.exit(2)

    # Compute total length
    total_m = sum(haversine_m(pts[i][0], pts[i][1], pts[i+1][0], pts[i+1][1]) for i in range(len(pts)-1))
    step_m = speed_mps / args.rate
    resampled = resample_route(pts, step_m)

    est_seconds = total_m / speed_mps if speed_mps > 0 else 0
    print(f"[*] Route points (raw): {len(pts)}")
    print(f"[*] Route length: {total_m/1000.0:.2f} km")
    print(f"[*] Playback: {args.speed_kmh:.1f} km/h @ {args.rate:.2f} Hz → step {step_m:.1f} m")
    print(f"[*] Resampled points: {len(resampled)}")
    print(f"[*] Estimated time: {est_seconds/60.0:.1f} min")

    ser = None
    if not args.dry_run:
        try:
            ser = open_serial(args.port, args.baud)
            print(f"[*] Serial open on {args.port} @ {args.baud}")
            # Ensure device exits GPS-follow (manual override will happen on first POS)
            # (Your firmware turns GPS follow OFF when it sees POS)
        except Exception as e:
            print(f"[!] Failed to open serial: {e}")
            sys.exit(3)

    # Stream
    last = None
    try:
        for i, (lat, lon) in enumerate(resampled):
            if i == 0:
                # first heading from next point if available
                if len(resampled) > 1:
                    heading = bearing_deg(lat, lon, resampled[i+1][0], resampled[i+1][1])
                else:
                    heading = 0.0
            else:
                prev = resampled[i-1]
                heading = bearing_deg(prev[0], prev[1], lat, lon)

            if ser:
                send_pos(ser, lat, lon, heading)
            else:
                print(f"POS {lat:.6f} {lon:.6f} {heading:.1f}")
            time.sleep(1.0 / args.rate)
            last = (lat, lon, heading)

        print("[*] Finished route playback.")
        if ser and args.resume_gps:
            # Hand control back to board's GPS follow mode
            send_gps_follow(ser)
            print("[*] Sent 'GPS' to resume GPS-follow mode.")

    except KeyboardInterrupt:
        print("\n[!] Interrupted by user.")
    finally:
        if ser:
            ser.close()

if __name__ == "__main__":
    main()
