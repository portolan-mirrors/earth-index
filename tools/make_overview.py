"""Build the true-colour overview COG of one mosaic period from its TCI files.

Every upstream ``TCI.tif`` is an 8-bit RGB COG in EPSG:3857 on the
GoogleMapsCompatible grid, nearly all at zoom 14, with internal overviews down to zoom 8.
Each is read at zoom 7 (about 1.2 km a pixel at the equator) with average
resampling, which GDAL serves from the zoom 8 overview: a few ranged reads
per tile, not the full-resolution pixels. Because the tiles sit on the same
grid, a block is placed by integer offsets with no reprojection.

MGRS tiles overlap. Where two tiles cover a pixel, the first in id order wins,
so the result does not depend on thread timing. The overview is RGBA (alpha 0
where no tile has data), DEFLATE-compressed, with band statistics over the
pixels that have data. It is a picture for maps and previews; the
reflectances are in the linked band files.

    python tools/make_overview.py 2023-01-01_2024-01-01
"""
from __future__ import annotations

import argparse
import math
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
import build_index  # noqa: E402
import upstream  # noqa: E402

CID = build_index.MOSAICS
ZOOM = 7
HALF = 20037508.342789244          # half the Web Mercator world, metres
RES = 2 * HALF / (256 * 2 ** ZOOM)  # metres per pixel at ZOOM
GDAL_ENV = {
    "GDAL_DISABLE_READDIR_ON_OPEN": "EMPTY_DIR",
    "CPL_VSIL_CURL_ALLOWED_EXTENSIONS": ".tif",
    "GDAL_HTTP_MAX_RETRY": "5",
    "GDAL_HTTP_RETRY_DELAY": "2",
    "VSI_CACHE": "FALSE",
}


def overview_path(period: str) -> Path:
    return build_index.CATALOG / CID / "overviews" / f"{period}.tif"


def tci_hrefs(period: str) -> list[str]:
    """The TCI hrefs of the period's partition, in item id order."""
    import pyarrow.parquet as pq
    table = pq.read_table(build_index.partition_path(CID, period), columns=["id", "assets"])
    out = []
    for row in sorted(table.to_pylist(), key=lambda r: r["id"]):
        tci = (row["assets"] or {}).get("TCI")
        if tci and tci.get("href"):
            out.append(tci["href"])
    return out


def read_block(href: str):
    """(col, row, rgb, valid) of one TCI at ZOOM, offsets in world pixels."""
    import rasterio
    from rasterio.enums import Resampling
    with rasterio.Env(**GDAL_ENV), rasterio.open(f"/vsicurl/{href}") as src:
        if src.crs.to_epsg() != 3857 or src.count != 3:
            raise SystemExit(f"{href}: expected 3 bands in EPSG:3857, got {src.count} in {src.crs}")
        t = src.transform
        # Most files are at zoom 14; a few are coarser (zoom 6 was seen). Any
        # power-of-two pixel size of the zoom grid places exactly.
        scale = RES / t.a
        level = math.log2(scale)
        if abs(level - round(level)) > 1e-6 or abs(t.e + t.a) > 1e-9:
            raise SystemExit(f"{href}: pixel size {t.a} is not on the GoogleMapsCompatible grid")
        col = (t.c + HALF) / RES
        row = (HALF - t.f) / RES
        if abs(col - round(col)) > 1e-6 or abs(row - round(row)) > 1e-6:
            raise SystemExit(f"{href}: origin is not on the zoom-{ZOOM} pixel grid")
        h, w = math.ceil(src.height / scale), math.ceil(src.width / scale)
        rgb = src.read(out_shape=(3, h, w), resampling=Resampling.average, masked=True)
    valid = ~np.ma.getmaskarray(rgb).any(axis=0)
    return int(round(col)), int(round(row)), np.ma.filled(rgb, 0).astype(np.uint8), valid


def statistics(rgba: np.ndarray, step: int = 4) -> list[dict]:
    """GDAL STATISTICS_* tags per band, over a 1-in-``step`` pixel sample.

    Colour bands count only pixels with data (alpha 255); alpha counts all.
    """
    sample = rgba[:, ::step, ::step]
    valid = sample[3] == 255
    out = []
    for band in range(4):
        values = sample[band] if band == 3 else sample[band][valid]
        values = values.astype(np.float64).ravel()
        if values.size == 0:
            values = np.zeros(1)
        out.append({
            "STATISTICS_MINIMUM": f"{values.min():g}",
            "STATISTICS_MAXIMUM": f"{values.max():g}",
            "STATISTICS_MEAN": f"{values.mean():.6f}",
            "STATISTICS_STDDEV": f"{values.std():.6f}",
            "STATISTICS_VALID_PERCENT": f"{100 * valid.mean():.4f}" if band < 3 else "100",
        })
    return out


def build(period: str, out: Path | None = None) -> dict:
    import rasterio
    from rasterio.enums import ColorInterp
    from rasterio.transform import from_origin
    hrefs = tci_hrefs(period)
    if not hrefs:
        raise SystemExit(f"{period}: no item has a TCI asset")
    out = out or overview_path(period)
    blocks = []
    with ThreadPoolExecutor(upstream.WORKERS) as pool:
        for n, block in enumerate(pool.map(read_block, hrefs), 1):
            blocks.append(block)
            if n % 1000 == 0 or n == len(hrefs):
                print(f"  {n}/{len(hrefs)} TCI read", flush=True)
    # Only the window the tiles cover is allocated.
    c0 = min(b[0] for b in blocks)
    r0 = min(b[1] for b in blocks)
    c1 = max(b[0] + b[2].shape[2] for b in blocks)
    r1 = max(b[1] + b[2].shape[1] for b in blocks)
    rgba = np.zeros((4, r1 - r0, c1 - c0), np.uint8)
    for col, row, rgb, valid in blocks:  # id order: the first tile wins
        h, w = valid.shape
        win = rgba[:, row - r0:row - r0 + h, col - c0:col - c0 + w]
        free = valid & (win[3] == 0)
        win[:3][:, free] = rgb[:, free]
        win[3][free] = 255
    del blocks
    out.parent.mkdir(parents=True, exist_ok=True)
    tmp = out.with_name(out.stem + ".tmp.tif")
    west, north = -HALF + c0 * RES, HALF - r0 * RES
    profile = {
        "driver": "COG", "width": c1 - c0, "height": r1 - r0, "count": 4, "dtype": "uint8",
        "crs": "EPSG:3857", "transform": from_origin(west, north, RES, RES),
        "compress": "DEFLATE", "predictor": 2, "level": 9, "blocksize": 512,
        "overview_resampling": "average", "bigtiff": "IF_SAFER",
    }
    with rasterio.open(tmp, "w", **profile) as dst:
        dst.colorinterp = [ColorInterp.red, ColorInterp.green, ColorInterp.blue, ColorInterp.alpha]
        dst.write(rgba)
        dst.update_tags(source=f"{len(hrefs)} TCI.tif files of {CID} {period}",
                        resampling=f"average to zoom {ZOOM} from each file's internal overviews")
        for band, stats in enumerate(statistics(rgba), start=1):
            dst.update_tags(band, **stats)
    tmp.replace(out)
    east, south = -HALF + c1 * RES, HALF - r1 * RES
    lon = lambda x: math.degrees(x / 6378137.0)  # noqa: E731
    lat = lambda y: math.degrees(2 * math.atan(math.exp(y / 6378137.0)) - math.pi / 2)  # noqa: E731
    return {"tiles": len(hrefs), "zoom": ZOOM, "shape": [r1 - r0, c1 - c0],
            "bbox": [lon(west), lat(south), lon(east), lat(north)],
            "proj_bbox": [west, south, east, north],
            "size": out.stat().st_size, "sha256": build_index.sha256_file(out)}


def update_state(period: str, info: dict) -> None:
    import json
    path = build_index.STATE / f"{CID}.json"
    state = json.loads(path.read_text())
    entry = state["periods"][period]
    entry["overview"] = info
    entry["pending"] = [p for p in entry.get("pending", []) if p != "overview"]
    build_index.write_json(path, state)


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("periods", nargs="+")
    args = ap.parse_args()
    for period in args.periods:
        info = build(period)
        update_state(period, info)
        print(period, info, flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
