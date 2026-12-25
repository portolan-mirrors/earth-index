"""Build the footprint tiles of one collection from its period partitions.

One polygon per upstream item (an MGRS tile in one period), in a PMTiles
layer named ``tiles``, zooms 0 to 8. The attributes are what the styles colour
by:

- every collection: ``id``, ``period``, ``files`` (assets kept), ``gb``
  (their total size in GB, one decimal);
- mosaics: ``good_pxl_pct`` (the publisher's share of unmasked pixels, as a
  percentage, absent where the publisher gives none) and ``scenes`` (the
  number of Sentinel-2 scenes in ``generated_from``);
- embeddings: ``embeddings`` (rows in the file) and ``processed`` (the month
  of the publisher's ``last_updated``).

    python tools/build_footprints.py sentinel2-yearly-embeddings
"""
from __future__ import annotations

import argparse
import json
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import build_catalog  # noqa: E402
import build_index  # noqa: E402

LAYER = "tiles"
MAXZOOM = 8


def footprints_path(cid: str) -> Path:
    return build_index.CATALOG / cid / "footprints.pmtiles"


def ensure_partition(cid: str, period: str, entry: dict) -> Path:
    """The local partition, downloaded from the publication when absent.

    A CI runner holds only the partitions it rebuilt; the tiles cover every
    period, so the others are fetched and checked against the state.
    """
    import urllib.request
    path = build_index.partition_path(cid, period)
    if not path.exists():
        url = build_catalog.index_url(cid, period)
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_name(path.name + ".download")
        with urllib.request.urlopen(url, timeout=300) as resp, tmp.open("wb") as out:
            shutil.copyfileobj(resp, out)
        tmp.replace(path)
    if build_index.sha256_file(path) != entry["index"]["sha256"]:
        raise SystemExit(f"{path}: does not match the state's sha256; rebuild the index")
    return path


def features(cid: str, periods: list[str]):
    import pyarrow.parquet as pq
    import shapely
    for period in periods:
        path = build_index.partition_path(cid, period)
        table = pq.read_table(path)
        geoms = table.column("geometry").to_pylist()
        for row, wkb in zip(table.drop_columns(["geometry"]).to_pylist(), geoms):
            assets = [a for a in (row["assets"] or {}).values() if a]
            props = {"id": row["id"], "period": period, "files": len(assets),
                     "gb": round(sum(a["file:size"] for a in assets) / 1e9, 1)}
            if cid == build_index.MOSAICS:
                good = row.get("good_pxl_pct")
                if good is not None:
                    props["good_pxl_pct"] = round(100 * good, 1)
                props["scenes"] = len(row.get("generated_from") or [])
            else:
                props["embeddings"] = row["table:row_count"]
                props["processed"] = str(row.get("last_updated") or "")[:7]
            geom = shapely.geometry.mapping(shapely.from_wkb(wkb))
            yield {"type": "Feature", "properties": props, "geometry": geom}


def header_bounds(path: Path) -> list[float]:
    """The bounds in a PMTiles v3 header: four int32 at byte 102, in 1e-7 degrees."""
    import struct
    with path.open("rb") as handle:
        head = handle.read(127)
    if len(head) < 127 or head[:7] != b"PMTiles" or head[7] != 3:
        raise SystemExit(f"{path}: not a PMTiles v3 file")
    return [v / 1e7 for v in struct.unpack("<4i", head[102:118])]


def build(cid: str) -> dict:
    state_path = build_index.STATE / f"{cid}.json"
    state = json.loads(state_path.read_text())
    periods = sorted(state["periods"])
    for period in periods:
        ensure_partition(cid, period, state["periods"][period])
    out = footprints_path(cid)
    out.parent.mkdir(parents=True, exist_ok=True)
    n = 0
    months: set = set()
    with tempfile.TemporaryDirectory() as tmpdir:
        src = Path(tmpdir) / "tiles.geojsonl"
        with src.open("w") as handle:
            for feature in features(cid, periods):
                months.add(feature["properties"].get("processed"))
                handle.write(json.dumps(feature, separators=(",", ":")) + "\n")
                n += 1
        tmp = Path(tmpdir) / "out.pmtiles"
        subprocess.run(["tippecanoe", "-q", "-o", str(tmp), "-l", LAYER, "-Z0", f"-z{MAXZOOM}",
                        "--no-feature-limit", "--no-tile-size-limit",
                        "--detect-shared-borders", "--simplification=4", "--force", str(src)],
                       check=True)
        shutil.move(str(tmp), str(out))
    info = {"features": n, "layer": LAYER, "maxzoom": MAXZOOM, "bounds": header_bounds(out),
            "size": out.stat().st_size, "sha256": build_index.sha256_file(out)}
    if cid == build_index.EMBEDDINGS:
        # The processing-month style's categories: every value the tiles hold.
        # Kept with the tiles, so the two cannot separate.
        info["processing_months"] = sorted(m for m in months if m)
    state["footprints"] = info
    state.pop("pending_footprints", None)
    build_index.write_json(state_path, state)
    return info


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("collections", nargs="+")
    args = ap.parse_args()
    for cid in args.collections:
        print(cid, build(cid), flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
