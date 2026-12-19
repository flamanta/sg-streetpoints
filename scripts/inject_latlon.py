"""Turn raw/*.geojson into slim data/*.geojson with lat/lon injected as properties.

Usage: inject_latlon.py [--raw-dir raw] [--out-dir data]
Fails (without touching existing output) if any dataset is empty or not all Points.
"""
import argparse
import json
import sys
from collections import Counter
from pathlib import Path

PRECISION = 8  # ~1 mm


def slim(ds, raw):
    if raw.get("type") != "FeatureCollection" or not raw.get("features"):
        sys.exit(f"{ds['name']}: empty or not a FeatureCollection")
    features = []
    for f in raw["features"]:
        geom = f.get("geometry")
        if not geom or geom.get("type") != "Point":
            sys.exit(f"{ds['name']}: non-Point or missing geometry")
        lon, lat = (round(c, PRECISION) for c in geom["coordinates"][:2])
        props = {k: f["properties"].get(k) for k in ds["slim_props"]}
        # Text, not numbers, so the exact 8 decimals (trailing zeros included) survive. The LTA lamp
        # post tiles carry these as their only exact coordinates (tile geometry is accurate to ~15 cm),
        # and build_site.py checks the bus stop file against them before dropping them.
        props["lat"], props["lon"] = f"{lat:.{PRECISION}f}", f"{lon:.{PRECISION}f}"
        features.append(
            {"type": "Feature", "properties": props,
             "geometry": {"type": "Point", "coordinates": [lon, lat]}}
        )
    return {"type": "FeatureCollection", "features": features}


GROUP_PRECISION = 6  # ~11 cm: signal heads this close share a pole, so they become one point
MAX_SKIPPED = 0.01   # fail if more than 1% of a grouped dataset has no geometry


def group_by_location(ds, raw):
    """One point per location instead of one per signal head.

    The traffic signal dataset has one point per signal head, and a pole or gantry usually carries
    several (a ground signal plus a pedestrian signal, say), all at the same spot. Heads whose
    coordinates agree to GROUP_PRECISION decimals become one point at their average position, with
    SIGNALS listing the heads by type ("Ground Signal ×2\\nPedestrian Signal ×1", one per line) and
    UNIQUE_ID set to the smallest head id so every point still has a unique id. Left out: heads without
    geometry (5 of 44,922 in 2026-12), and repeats of a head (same coordinates, type and bearing; 400
    in 2026-12), which are probably duplicate records. Heads with no type name (8) count towards the
    point but are not listed; a point of only such heads (3 in 2026-12) gets SIGNALS "Type not recorded".
    """
    if raw.get("type") != "FeatureCollection" or not raw.get("features"):
        sys.exit(f"{ds['name']}: empty or not a FeatureCollection")
    groups, seen, skipped, repeats = {}, set(), 0, 0
    for f in raw["features"]:
        geom = f.get("geometry")
        if not geom:
            skipped += 1
            continue
        if geom.get("type") != "Point":
            sys.exit(f"{ds['name']}: non-Point geometry")
        lon, lat = geom["coordinates"][:2]
        head = (lon, lat, f["properties"].get("TYP_NAM"), f["properties"].get("BEARG_NUM"))
        if head in seen:
            repeats += 1
            continue
        seen.add(head)
        key = (round(lon, GROUP_PRECISION), round(lat, GROUP_PRECISION))
        groups.setdefault(key, []).append((lon, lat, f["properties"]))
    if skipped > MAX_SKIPPED * len(raw["features"]):
        sys.exit(f"{ds['name']}: {skipped} of {len(raw['features'])} features have no geometry")
    features = []
    for heads in groups.values():
        lon = round(sum(h[0] for h in heads) / len(heads), PRECISION)
        lat = round(sum(h[1] for h in heads) / len(heads), PRECISION)
        types = Counter(h[2]["TYP_NAM"] for h in heads if h[2].get("TYP_NAM"))
        props = {
            "UNIQUE_ID": min(h[2]["UNIQUE_ID"] for h in heads),
            "SIGNALS": "\n".join(f"{t} ×{n}" for t, n in sorted(types.items(), key=lambda kv: (-kv[1], kv[0]))) or "Type not recorded",
            "lat": f"{lat:.{PRECISION}f}", "lon": f"{lon:.{PRECISION}f}",
        }
        features.append({"type": "Feature", "properties": props, "geometry": {"type": "Point", "coordinates": [lon, lat]}})
    print(f"{ds['name']}: {sum(len(h) for h in groups.values()):,} signal heads at {len(groups):,} locations, {skipped} without geometry and {repeats} repeated heads skipped")
    return {"type": "FeatureCollection", "features": features}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--config", default="config/datasets.json")
    ap.add_argument("--raw-dir", default="raw")
    ap.add_argument("--out-dir", default="data")
    args = ap.parse_args()

    out_dir = Path(args.out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    results = {}
    for ds in json.loads(Path(args.config).read_text()):
        raw = json.loads((Path(args.raw_dir) / f"{ds['name']}.geojson").read_text())
        results[ds["name"]] = (group_by_location if ds.get("group_by_location") else slim)(ds, raw)
    # write only after every dataset validated
    for name, fc in results.items():
        path = out_dir / f"{name}.geojson"
        path.write_text(json.dumps(fc, separators=(",", ":")) + "\n")
        print(f"{name}: {len(fc['features']):,} features, {path.stat().st_size:,} bytes")


if __name__ == "__main__":
    main()
