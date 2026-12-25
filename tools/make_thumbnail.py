"""Render each collection's framed 3:2 thumbnail over a light basemap.

The frame is the whole world at 1024 x 683 px in Web Mercator, centred on
12 degrees north so that the data's latitudes (about 84 S to 84 N for the
mosaics, 61 S to 70 N for the embeddings) fit, over the Esri World Light Gray
canvas. What is drawn on it is what the collection's default style shows:

- mosaics: the true-colour overview of the period the default style uses;
- embeddings: each tile footprint, coloured by its number of embeddings with
  the default style's steps and colours (build_catalog.EMB_STEPS).

A render with less than 5 percent of the frame coloured fails, and the
previous thumbnail is kept.

    python tools/make_thumbnail.py sentinel2-temporal-mosaics
"""
from __future__ import annotations

import argparse
import json
import math
import subprocess
import sys
import tempfile
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw

sys.path.insert(0, str(Path(__file__).resolve().parent))
import build_catalog  # noqa: E402
import build_index  # noqa: E402

W, H = 1024, 683
HALF = 20037508.342789244
R = 6378137.0
CENTRE_LAT = 12.0
MIN_COVER = 0.05
BASEMAP = """<GDAL_WMS><Service name="TMS"><ServerUrl>https://services.arcgisonline.com/ArcGIS/rest/services/Canvas/World_Light_Gray_Base/MapServer/tile/${z}/${y}/${x}</ServerUrl></Service>
<DataWindow><UpperLeftX>-20037508.34</UpperLeftX><UpperLeftY>20037508.34</UpperLeftY><LowerRightX>20037508.34</LowerRightX><LowerRightY>-20037508.34</LowerRightY><TileLevel>15</TileLevel><TileCountX>1</TileCountX><TileCountY>1</TileCountY><YOrigin>top</YOrigin></DataWindow>
<Projection>EPSG:3857</Projection><BlockSizeX>256</BlockSizeX><BlockSizeY>256</BlockSizeY><BandsCount>3</BandsCount></GDAL_WMS>"""


def frame() -> list[float]:
    cy = R * math.log(math.tan(math.pi / 4 + math.radians(CENTRE_LAT) / 2))
    half_h = HALF * H / W
    return [-HALF, cy - half_h, HALF, cy + half_h]


def warp(src: str, bounds: list[float], alg: str, tmp: Path) -> np.ndarray:
    """(bands, H, W) of ``src`` warped into the frame by the gdalwarp CLI.

    gdalwarp picks the source overview that fits (-ovr AUTO), which keeps the
    basemap to a few tiles.
    """
    out = tmp / f"{Path(src).stem}-frame.tif"
    subprocess.run(["gdalwarp", "-q", "-overwrite", "-t_srs", "EPSG:3857",
                    "-te", *map(str, bounds), "-ts", str(W), str(H), "-r", alg,
                    "-dstalpha", src, str(out)], check=True)
    import rasterio
    with rasterio.open(out) as ds:
        return ds.read()


def to_px(lon: float, lat: float, bounds: list[float]) -> tuple[float, float]:
    lat = max(min(lat, 85.0), -85.0)
    x = R * math.radians(lon)
    y = R * math.log(math.tan(math.pi / 4 + math.radians(lat) / 2))
    return ((x - bounds[0]) / (bounds[2] - bounds[0]) * W,
            (bounds[3] - y) / (bounds[3] - bounds[1]) * H)


def footprint_layer(cid: str, bounds: list[float]) -> np.ndarray:
    """RGBA (H, W, 4) of the embedding footprints in the default style's colours."""
    import pyarrow.parquet as pq
    import shapely
    img = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    draw = ImageDraw.Draw(img)
    state = build_catalog.load_state(cid)
    for period in sorted(state["periods"]):
        table = pq.read_table(build_index.partition_path(cid, period),
                              columns=["geometry", "table:row_count"])
        for wkb, rows in zip(table.column("geometry").to_pylist(),
                             table.column("table:row_count").to_pylist()):
            colour = build_catalog.step_colour(rows, build_catalog.EMB_STEPS)
            geom = shapely.from_wkb(wkb)
            for poly in getattr(geom, "geoms", [geom]):
                lons = [c[0] for c in poly.exterior.coords]
                if max(lons) - min(lons) > 180:   # crosses the antimeridian
                    continue
                pts = [to_px(x, y, bounds) for x, y in poly.exterior.coords]
                draw.polygon(pts, fill=colour + (255,))
    return np.asarray(img).astype(np.float32)


def render(cid: str) -> Path:
    state_path = build_index.STATE / f"{cid}.json"
    if cid == build_index.MOSAICS and state_path.exists():
        period = json.loads(state_path.read_text())["periods"].get(build_index.DEFAULT_PERIOD, {})
        if "overview" in period.get("pending", []):
            raise SystemExit(f"{cid}: the {build_index.DEFAULT_PERIOD} overview is pending; run "
                             f"tools/make_overview.py {build_index.DEFAULT_PERIOD} first")
    bounds = frame()
    cdir = build_index.CATALOG / cid
    with tempfile.TemporaryDirectory() as tmpdir:
        tmp = Path(tmpdir)
        wms = tmp / "basemap.xml"
        wms.write_text(BASEMAP)
        base = warp(str(wms), bounds, "bilinear", tmp)[:3].transpose(1, 2, 0).astype(np.float32)
        if cid == build_index.MOSAICS:
            src = cdir / "overviews" / f"{build_catalog.DEFAULT_PERIOD}.tif"
            layer = warp(str(src), bounds, "average", tmp)[:4].transpose(1, 2, 0).astype(np.float32)
        else:
            layer = footprint_layer(cid, bounds)
    alpha = layer[..., 3:4] / 255
    img = base * (1 - alpha) + layer[..., :3] * alpha
    cover = float((alpha[..., 0] > 0).mean())
    if cover < MIN_COVER:
        raise SystemExit(f"{cid}: only {cover:.0%} of the frame is coloured; "
                         "keeping the previous thumbnail")
    out = cdir / "thumbnail.png"
    Image.fromarray(np.clip(img, 0, 255).astype(np.uint8)).save(out, optimize=True)
    print(f"{cid}: {cover:.0%} of the frame coloured -> {out}")
    if state_path.exists():
        state = json.loads(state_path.read_text())
        if state.pop("pending_thumbnail", None):
            build_index.write_json(state_path, state)
    return out


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("collections", nargs="+")
    args = ap.parse_args()
    for cid in args.collections:
        render(cid)
    return 0


def render_pending(cid: str) -> bool:
    """Render the thumbnail if the state marks it stale (render clears the mark)."""
    path = build_index.STATE / f"{cid}.json"
    if not json.loads(path.read_text()).get("pending_thumbnail"):
        return False
    render(cid)
    return True


if __name__ == "__main__":
    raise SystemExit(main())
