"""Generate every STAC object, README.md, AGENTS.md and style under catalog/.

The input is the sync state (``work/state/*.json``, published at ``sync/`` in
the bucket), never the network: a rebuild from the same state writes the same
bytes. The state records, per collection and compositing period, the item
counts, the bbox, the partition's size and sha256, what was dropped and why,
and the overview and footprint tiles. ``tools/build_index.py``,
``tools/make_overview.py`` and ``tools/build_footprints.py`` write it.

The tree:

- ``catalog.json`` with two child collections, two of the collections of
  Earth Genome's STAC API whose ``license`` is ``CC-BY-4.0``;
- per collection: ``collection.json``, one item per compositing period
  (``<period>/<period>.json``), whose ``index`` asset is that period's
  stac-geoparquet partition of the upstream items, the footprint tiles, the
  styles and the thumbnail.

Nothing under catalog/ is hand-written: edit this file.

    python tools/build_catalog.py                    # from work/state/
    python tools/build_catalog.py --from-published   # fetch sync/ first (CI)
"""
from __future__ import annotations

import argparse
import json
import sys
import urllib.error
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))
import build_index  # noqa: E402
import upstream  # noqa: E402

CATALOG = ROOT / "catalog"
STATE = build_index.STATE
MOSAICS = build_index.MOSAICS
EMBEDDINGS = build_index.EMBEDDINGS
COLLECTIONS = (MOSAICS, EMBEDDINGS)

PUBLIC = "https://data.source.coop/portolan-mirrors/earth-index"
S3 = "s3://us-west-2.opendata.source.coop/portolan-mirrors/earth-index"
HOSTING = "https://source.coop/portolan-mirrors/earth-index"
REPO = "https://github.com/portolan-mirrors/earth-index"
BROWSER = "https://browser.portolan-sdi.org/#/external/data.source.coop/portolan-mirrors/earth-index"
CONTACT = "nissim@radiant.earth"
SCHEMA = "https://schemas.portolan-sdi.org/portolan/v0.3.0/schema.json"
EXT = {
    "file": "https://stac-extensions.github.io/file/v2.1.0/schema.json",
    "table": "https://stac-extensions.github.io/table/v1.2.0/schema.json",
    "contacts": "https://stac-extensions.github.io/contacts/v1.0.0/schema.json",
    "partition": "https://schemas.portolan-sdi.org/incubating/partition/v1.0.0/schema.json",
    "proj": "https://stac-extensions.github.io/projection/v2.0.0/schema.json",
    "web-map-links": "https://stac-extensions.github.io/web-map-links/v1.3.0/schema.json",
}
LICENCE_URL = "https://creativecommons.org/licenses/by/4.0/legalcode"
STAC_BROWSER = "https://browser.stac.earthgenome.org/collections"
SOURCE_COOP = {
    MOSAICS: "https://source.coop/earthgenome/sentinel2-temporal-mosaics",
    EMBEDDINGS: "https://source.coop/earthgenome/earthindexembeddings",
}
UPSTREAM_README = {
    MOSAICS: "https://data.source.coop/earthgenome/sentinel2-temporal-mosaics/README.md",
    EMBEDDINGS: "https://data.source.coop/earthgenome/earthindexembeddings/README.md",
}
V7 = "https://source.coop/earthgenome/earthindex-embeddings-v7"
SOFTCON = "https://github.com/zhu-xlab/softcon"
ATTRIBUTION = ("Earth Index by Earth Genome, CC BY 4.0. Contains modified Copernicus "
               "Sentinel data.")

# The period the default style and the thumbnail show: the latest period
# with near-global cover.
DEFAULT_PERIOD = build_index.DEFAULT_PERIOD
SECOND_PERIOD = "2022-01-01_2023-01-01"
# A Barcelona point (Placa de Catalunya), the publisher's own naming example
# is tile 31TDF; the recipes use it.
POINT = (2.1700, 41.3870)
POINT_TILE = "31TDF"

# Default embeddings style: embeddings per file, in steps (lower bound, colour).
# Nearly every file holds 233,000 to 236,000 points, slowly fewer towards the
# poles; the first class marks partial tiles.
EMB_STEPS = [(0, (227, 74, 51)), (200000, (255, 255, 204)), (233500, (161, 218, 180)),
             (234500, (65, 182, 196)), (235500, (34, 94, 168))]
# Good-pixel share of a mosaic tile, percent.
GOOD_STEPS = [(0, (215, 48, 39)), (90, (252, 141, 89)), (95, (254, 224, 139)),
              (98, (145, 207, 96)), (99.5, (26, 152, 80))]
# Colours of the regional and short periods (the global ones are drawn grey).
PERIOD_COLOURS = [(141, 211, 199), (190, 186, 218), (251, 128, 114), (128, 177, 211),
                  (253, 180, 98), (179, 222, 105), (252, 205, 229), (188, 128, 189)]


def step_colour(value: float, steps) -> tuple[int, int, int]:
    colour = steps[0][1]
    for lower, c in steps:
        if value >= lower:
            colour = c
    return colour


def hexc(c) -> str:
    return "#%02x%02x%02x" % tuple(c)


# ----------------------------------------------------------------- state

def load_state(cid: str) -> dict:
    return json.loads((STATE / f"{cid}.json").read_text())


def load_upstream_catalog() -> dict:
    path = STATE / "upstream.json"
    return json.loads(path.read_text()) if path.exists() else {}


def download_published(missing_ok: bool = False) -> list[str]:
    """Replace work/state/ with the published sync/ files. Returns their names."""
    names = [f"{cid}.json" for cid in COLLECTIONS] + ["upstream.json"]
    got = []
    for name in names:
        url = f"{PUBLIC}/sync/{name}"
        try:
            with urllib.request.urlopen(url, timeout=120) as resp:
                data = resp.read()
        except urllib.error.HTTPError as exc:
            if exc.code in (403, 404) and missing_ok:
                continue
            raise
        value = json.loads(data)
        build_index.write_json(STATE / name, value)
        got.append(name)
    return got


# ----------------------------------------------------------------- helpers

def fmt(n: int) -> str:
    return f"{n:,}"


def tb(n: int) -> str:
    return f"{n / 1e12:.2f} TB" if n >= 1e12 else f"{n / 1e9:.1f} GB"


def label(period: str) -> str:
    start, end = period.split("_")
    if start[4:] == "-01-01" and end[4:] == "-01-01" and int(end[:4]) == int(start[:4]) + 1:
        return start[:4]
    return f"{start} to {end}"


def index_url(cid: str, period: str) -> str:
    return f"{PUBLIC}/{cid}/index/period={period}/items.parquet"


def overview_url(period: str) -> str:
    return f"{PUBLIC}/{MOSAICS}/overviews/{period}.tif"


def browser(path: str) -> str:
    return f"{BROWSER}/{path}"


def nav_links(path: str) -> list[dict]:
    return [
        {"rel": "alternate", "href": browser(path), "type": "text/html",
         "title": "Open in the Portolan data browser"},
        {"rel": "vcs", "href": REPO, "type": "text/html", "title": "Source repository"},
        {"rel": "issues", "href": f"{REPO}/issues", "type": "text/html", "title": "Issue tracker"},
        {"rel": "about", "href": HOSTING, "type": "text/html",
         "title": "portolan-mirrors/earth-index on Source Cooperative"},
    ]


def nav_md(path: str) -> str:
    return (f"[Open in data browser]({browser(path)}) · [Source repository]({REPO}) · "
            f"[Report a problem]({REPO}/issues) · [Hosting repository]({HOSTING})")


def providers(cid: str) -> list[dict]:
    return [
        {"name": "Earth Genome", "roles": ["producer", "processor", "licensor"],
         "url": "https://earthgenome.org",
         "description": "Built the composites and the embeddings for Earth Index, and "
                        "publishes them on Source Cooperative and in its STAC API."},
        {"name": "Portolan Mirrors", "roles": ["host"], "url": HOSTING, "email": CONTACT,
         "description": "Maintains this catalog: the period indexes, the overviews and "
                        "footprint tiles, the STAC metadata and the documentation. It hosts "
                        "none of Earth Genome's files."},
    ]


def contacts() -> list[dict]:
    return [{"name": "Portolan Mirrors", "organization": "Portolan Mirrors",
             "emails": [{"value": CONTACT}],
             "links": [{"rel": "about", "href": HOSTING, "type": "text/html"}],
             "roles": ["host", "maintainer"]}]


def updated_of(state: dict) -> str:
    return max(p["synced"] for p in state["periods"].values())


def asset_file(info: dict) -> dict:
    return {"file:size": info["size"], "file:checksum": "1220" + info["sha256"]}


def write_json(path: Path, value) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, indent=2, ensure_ascii=False) + "\n")


def write_text(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text.rstrip() + "\n")


def bbox_polygon(b) -> dict:
    w, s, e, n = b
    return {"type": "Polygon", "coordinates": [[[w, s], [e, s], [e, n], [w, n], [w, s]]]}


def clamp(b) -> list[float]:
    """A bbox inside [-180, 180] x [-90, 90]: the publisher's footprints reach
    180.0000000000001, a rounding error on the antimeridian."""
    return [max(b[0], -180.0), max(b[1], -90.0), min(b[2], 180.0), min(b[3], 90.0)]


def union_bbox(boxes) -> list[float]:
    boxes = [clamp(b) for b in boxes]
    return [min(b[0] for b in boxes), min(b[1] for b in boxes),
            max(b[2] for b in boxes), max(b[3] for b in boxes)]


def local_file(path: Path) -> dict:
    """file:size and file:checksum of a file the generator wrote or tracks."""
    return {"file:size": path.stat().st_size,
            "file:checksum": "1220" + build_index.sha256_file(path)}


# ----------------------------------------------------------------- columns

COMMON_COLUMNS = [
    ("type", "string", "STAC object type, `Feature` in every row."),
    ("stac_version", "string", "STAC version of the publisher's item."),
    ("stac_extensions", "list<string>", "Extension schemas of the item: the publisher's, plus "
     "the file extension this mirror adds for `file:size` and `file:checksum`."),
    ("id", "string", "The publisher's item id, `<MGRS tile>_<start>_<end>`, for example "
     "`31TDF_2023-01-01_2024-01-01`. It is also the folder or file name in Earth Genome's "
     "bucket. Unique within the collection."),
    ("geometry", "geometry", "Footprint of the MGRS tile as a polygon in OGC:CRS84 "
     "longitude and latitude, as the publisher wrote it, with its constant `z = 0` "
     "dropped."),
    ("bbox", "struct<xmin, ymin, xmax, ymax>", "Bounding box of `geometry` in degrees, the "
     "GeoParquet covering column."),
    ("links", "list<struct<href, rel, type>>", "The publisher's links: `self` (the item in "
     "the STAC API), `collection`, `parent` and `root`."),
    ("collection", "string", "The publisher's collection id, which is also this mirror's "
     "collection id."),
    ("datetime", "timestamp", "Null: each item is a composite over an interval, given by "
     "`start_datetime` and `end_datetime`. Where the publisher omitted the key, the "
     "mirror wrote it as null."),
    ("start_datetime", "timestamp", "Start of the compositing period, inclusive."),
    ("end_datetime", "timestamp", "End of the compositing period. The publisher gives the "
     "first day after the period, so the 2023 period ends `2024-01-01T00:00:00Z`."),
    ("grid:code", "string", "The MGRS tile, as `MGRS-<tile>`, for example `MGRS-31TDF`."),
    ("mgrs:utm_zone", "string", "UTM zone number of the MGRS tile, as text."),
    ("last_updated", "string", "The publisher's processing date of the item, as text. Its "
     "format varies: a date in the mosaics, a date and time in the embeddings."),
]

MOSAIC_COLUMNS = COMMON_COLUMNS + [
    ("assets", "struct", "One asset per band file the publisher lists and this mirror found "
     "in the public bucket: `B01` to `B12`, `B8A` (no `B10`) and `TCI`. Each holds `href` "
     "(the file on data.source.coop), `type`, `title`, `description`, `roles` (`TCI` "
     "only: `thumbnail` and `visual`), `file:size` (bytes, from the bucket listing) and "
     "`file:checksum` (an MD5 multihash, only for files uploaded in one part). An asset "
     "absent from an item is null."),
    ("generated_from", "list<string>", "URLs of the Sentinel-2 L2A items in Element 84's "
     "Earth Search STAC that went into the composite, as the publisher lists them."),
    ("good_pxl_pct", "double", "The publisher's estimate of the share of good (unmasked) "
     "pixels, from 0 to 1 despite its name. The publisher's README calls it \"the "
     "estimated percentage of 'good' (non masked) pixels\"."),
    ("proj:epsg", "int64", "`3857`: every band file is in Web Mercator."),
    ("period", "string", "Not in the files: the Hive partition value from the path, "
     "`<start>_<end>`, which DuckDB adds with `hive_partitioning = true`."),
]

EMBEDDING_COLUMNS = COMMON_COLUMNS + [
    ("assets", "struct", "One asset, `embeddings`: `href` (the GeoParquet file on "
     "data.source.coop), `type`, `title`, `description` and `file:size` (bytes, from the "
     "bucket listing). Every file was uploaded in parts, so none has a checksum."),
    ("generated_from", "string", "URL of the item the embeddings were computed from. It "
     "names an item of the publisher's `sentinel2-yearly-mosaics` collection, whose STAC "
     "licence is `proprietary`, not of `sentinel2-temporal-mosaics`."),
    ("proj:code", "string", "`EPSG:4326`, the CRS of the points in the file."),
    ("proj:epsg", "string", "`4326`, as text: the publisher wrote the code as a string."),
    ("table:row_count", "int64", "Added by this mirror: the number of embeddings (rows) in "
     "the file, read from its Parquet footer."),
    ("period", "string", "Not in the files: the Hive partition value from the path, "
     "`<start>_<end>`, which DuckDB adds with `hive_partitioning = true`."),
]


def table_columns(cid: str) -> list[dict]:
    cols = MOSAIC_COLUMNS if cid == MOSAICS else EMBEDDING_COLUMNS
    return [{"name": n, "type": t, "description": d} for n, t, d in cols]


# ----------------------------------------------------------------- styles

BASEMAP_SOURCE = {
    "type": "raster", "tileSize": 256,
    "attribution": "Esri, HERE, Garmin, (c) OpenStreetMap contributors",
    "tiles": ["https://services.arcgisonline.com/ArcGIS/rest/services/Canvas/"
              "World_Light_Gray_Base/MapServer/tile/{z}/{y}/{x}"],
}


def raster_style(period: str, name: str) -> dict:
    description = (f"The true-colour overview of {label(period)} (the median composite's TCI "
                   "files at about 1.2 km a pixel), over a light basemap. Needs "
                   "maplibre-cog-protocol for the cog:// source.")
    return {
        "version": 8,
        "name": name,
        "metadata": {"description": description, "portolan:description": description},
        "sources": {
            "basemap": BASEMAP_SOURCE,
            "overview": {"type": "raster", "tileSize": 256, "url": f"cog://{overview_url(period)}",
                         "attribution": ATTRIBUTION},
        },
        "layers": [
            {"id": "basemap", "type": "raster", "source": "basemap"},
            {"id": "overview", "type": "raster", "source": "overview"},
        ],
    }


def step_expr(prop: str, steps, missing: str = "#cccccc") -> list:
    expr = ["step", ["get", prop], hexc(steps[0][1])]
    for lower, colour in steps[1:]:
        expr += [lower, hexc(colour)]
    return ["case", ["has", prop], expr, missing]


def fill_style(cid: str, name: str, description: str, fill: list, filt=None,
               under: list | None = None) -> dict:
    layers = [{"id": "basemap", "type": "raster", "source": "basemap"}]
    layers += under or []
    layer = {"id": "tiles", "type": "fill", "source": "tiles", "source-layer": "tiles",
             "paint": {"fill-color": fill, "fill-opacity": 0.8,
                       "fill-outline-color": "#555555"}}
    if filt:
        layer["filter"] = filt
    layers.append(layer)
    return {
        "version": 8, "name": name, "metadata": {"description": description,
                                                  "portolan:description": description},
        "sources": {"basemap": BASEMAP_SOURCE,
                    "tiles": {"type": "vector", "url": f"pmtiles://{PUBLIC}/{cid}/footprints.pmtiles",
                              "attribution": ATTRIBUTION}},
        "layers": layers,
    }


def styles(cid: str, state: dict) -> list[tuple[str, str, dict, bool]]:
    """(key, title, style, is_default) for every style of the collection."""
    if cid == MOSAICS:
        regional = [p for p in sorted(state["periods"]) if p not in (DEFAULT_PERIOD, SECOND_PERIOD)]
        match = ["match", ["get", "period"]]
        for p, c in zip(regional, PERIOD_COLOURS):
            match += [p, hexc(c)]
        match.append("#cccccc")
        good = ["step", ["get", "good_pxl_pct"], hexc(GOOD_STEPS[0][1])]
        for lower, c in GOOD_STEPS[1:]:
            good += [lower, hexc(c)]
        return [
            ("true-colour-2023", f"True colour, {label(DEFAULT_PERIOD)}",
             raster_style(DEFAULT_PERIOD, f"True colour, {label(DEFAULT_PERIOD)}"), True),
            ("true-colour-2022", f"True colour, {label(SECOND_PERIOD)}",
             raster_style(SECOND_PERIOD, f"True colour, {label(SECOND_PERIOD)}"), False),
            ("good-pixels-2023", f"Share of good pixels, {label(DEFAULT_PERIOD)}",
             fill_style(cid, f"Share of good pixels, {label(DEFAULT_PERIOD)}",
                        "Each MGRS tile of the 2023 composite, coloured by the publisher's "
                        "`good_pxl_pct` (shown in percent): the share of pixels left after "
                        "cloud masking.", good,
                        filt=["==", ["get", "period"], DEFAULT_PERIOD]), False),
            ("other-periods", "Regional and short periods",
             fill_style(cid, "Regional and short periods",
                        "The tiles of the periods other than 2022 and 2023: the 2018 to "
                        "2021 composites over part of South America, and the short 2024 "
                        "windows. 2022 and 2023 are not drawn.", match,
                        filt=["match", ["get", "period"], regional, True, False]), False),
        ]
    months = sorted({v.get("processed", "") for v in footprint_months(state)})
    match = ["match", ["get", "processed"]]
    for m, c in zip(months, PERIOD_COLOURS):
        match += [m, hexc(c)]
    match.append("#cccccc")
    return [
        ("embeddings-per-tile", "Embeddings per tile",
         fill_style(cid, "Embeddings per tile",
                    "Each MGRS tile coloured by the number of embeddings in its file (rows, "
                    "from the Parquet footer). Red marks files with fewer than 200,000, "
                    "far below their neighbours.", step_expr("embeddings", EMB_STEPS)), True),
        ("processing-month", "Month of processing",
         fill_style(cid, "Month of processing",
                    "Each MGRS tile coloured by the month of the publisher's `last_updated`, "
                    "when the file was computed.", match), False),
    ]


def footprint_months(state: dict) -> list[dict]:
    months = state["footprints"].get("processing_months")
    if not months:
        raise SystemExit(f"{state['collection']}: the footprint state lists no processing "
                         "month; rebuild the footprints (tools/build_footprints.py)")
    return [{"processed": m} for m in months]


# ----------------------------------------------------------------- STAC

def period_item(cid: str, period: str, entry: dict) -> dict:
    item_id = period
    assets = {
        "index": {
            "href": f"../index/period={period}/items.parquet",
            "type": "application/vnd.apache.parquet",
            "roles": ["data"],
            "title": f"Item index, {label(period)} (stac-geoparquet)",
            "description": (f"One row per upstream item of {label(period)}, with the "
                            "publisher's fields and the URLs, sizes and, where the bucket "
                            "has one, MD5 checksums of its files."),
            "table:row_count": entry["items"],
            "table:primary_geometry": "geometry",
            **asset_file(entry["index"]),
        },
    }
    if cid == MOSAICS and "overview" in entry:
        ov = entry["overview"]
        assets["overview"] = {
            "href": f"../overviews/{period}.tif",
            "type": "image/tiff; application=geotiff; profile=cloud-optimized",
            "roles": ["overview", "visual"],
            "title": f"True-colour overview, {label(period)}",
            "description": (f"RGBA COG in EPSG:3857 at about 1.2 km a pixel (zoom {ov['zoom']}), "
                            f"averaged from the internal overviews of the {fmt(ov['tiles'])} "
                            "TCI files of the period. Alpha is 0 where no tile has data."),
            "start_datetime": entry["start_datetime"],
            "end_datetime": entry["end_datetime"],
            "proj:code": "EPSG:3857",
            "proj:bbox": ov["proj_bbox"],
            "proj:shape": ov["shape"],
            **asset_file(ov),
        }
    what = "MGRS tiles" if cid == MOSAICS else "embedding files"
    exts = [EXT["file"], EXT["table"]] + ([EXT["proj"]] if "overview" in assets else [])
    return {
        "type": "Feature",
        "stac_version": "1.1.0",
        "stac_extensions": exts,
        "id": item_id,
        "collection": cid,
        "bbox": clamp(entry["bbox"]),
        "geometry": bbox_polygon(clamp(entry["bbox"])),
        "properties": {
            "title": f"{label(period)}: index of {fmt(entry['items'])} {what}",
            "description": (f"The {label(period)} partition of the index: one stac-geoparquet "
                            f"row per upstream item, {fmt(entry['items'])} rows linking "
                            f"{fmt(entry['assets'])} files ({tb(entry['bytes'])}) in place on "
                            "Source Cooperative."),
            "datetime": None,
            "start_datetime": entry["start_datetime"],
            "end_datetime": entry["end_datetime"],
            "updated": entry["synced"],
            "earthindex:source_updated": entry["source_updated"],
            "table:columns": table_columns(cid),
        },
        "assets": assets,
        "links": [
            {"rel": "root", "href": "../../catalog.json", "type": "application/json"},
            {"rel": "parent", "href": "../collection.json", "type": "application/json"},
            {"rel": "collection", "href": "../collection.json", "type": "application/json"},
        ],
    }


TITLES = {
    MOSAICS: "Earth Index Sentinel-2 L2A temporal mosaics, 2018 to 2024",
    EMBEDDINGS: "Earth Index Sentinel-2 yearly embeddings, 2024 (SoftCon)",
}

KEYWORDS = {
    MOSAICS: ["Sentinel-2", "L2A", "cloud-free mosaic", "median composite", "surface "
              "reflectance", "MGRS", "COG", "Earth Index", "Earth Genome"],
    EMBEDDINGS: ["Sentinel-2", "embeddings", "foundation model", "SoftCon", "DINOv2",
                 "similarity search", "GeoParquet", "MGRS", "Earth Index", "Earth Genome"],
}


def collection_description(cid: str, state: dict) -> str:
    periods = state["periods"]
    n_items = sum(p["items"] for p in periods.values())
    n_bytes = sum(p["bytes"] for p in periods.values())
    if cid == MOSAICS:
        return (
            f"An index of Earth Genome's [cloud-free Sentinel-2 composites]({SOURCE_COOP[MOSAICS]}) "
            "for [Earth Index](https://earthindex.ai): one item per MGRS tile and period, each "
            "with 12 surface-reflectance bands and a true-colour image as COGs in Web Mercator. "
            "In the words of the [STAC collection]"
            f"({upstream.STAC}/collections/{MOSAICS}), Sentinel-2 L2A scenes are \"masked using "
            "the SCL band, then aggregated over a 1 year period. The median non-masked pixel "
            f"values are then selected\". This mirror links {fmt(n_items)} items ({tb(n_bytes)}) in place and "
            f"adds one stac-geoparquet index per period, true-colour overviews and footprint "
            f"tiles. 2022 and 2023 are near-global; the other periods are regional. Read "
            "[AGENTS.md](AGENTS.md) before you query.")
    emb = sum(p.get("embeddings", 0) for p in periods.values())
    return (
        f"An index of Earth Genome's [Earth Index embeddings]({SOURCE_COOP[EMBEDDINGS]}) for "
        f"2024: one GeoParquet file per MGRS tile, {fmt(emb)} embeddings in all, each a "
        "384-dimension float32 vector from the [SoftCon]"
        f"({SOFTCON}) DINOv2 ViT-S/14 model at a point. This mirror links {fmt(n_items)} files "
        f"({tb(n_bytes)}) in place and adds a stac-geoparquet index, with the row count of "
        "every file, and footprint tiles. The publisher has since released a [V7 generation]"
        f"({V7}) with another model, whose vectors are not comparable. Read [AGENTS.md]"
        "(AGENTS.md) before you query.")


def collection(cid: str, state: dict) -> dict:
    periods = state["periods"]
    cdir = CATALOG / cid
    boxes = [clamp(p["bbox"]) for _, p in sorted(periods.items())]
    intervals = [[p["start_datetime"], p["end_datetime"]] for _, p in sorted(periods.items())]
    start = min(i[0] for i in intervals)
    end = max(i[1] for i in intervals)
    # The overall extent covers the footprint tiles too: tippecanoe's bounds
    # reach -180 where an antimeridian footprint was split.
    covered = boxes + [state["footprints"]["bounds"]]
    spatial = [union_bbox(covered)] + (boxes if len(boxes) > 1 else [])
    temporal = [[start, end]] + (intervals if len(intervals) > 1 else [])
    assets = {
        "thumbnail": {"href": "./thumbnail.png", "type": "image/png", "roles": ["thumbnail"],
                      "title": ("True colour, " + label(DEFAULT_PERIOD)) if cid == MOSAICS
                      else "Embeddings per tile",
                      "description": "The default style at the full extent, over a light "
                                     "basemap.",
                      **local_file(cdir / "thumbnail.png")},
        "footprints": {"href": "./footprints.pmtiles", "type": "application/vnd.pmtiles",
                       "roles": ["visual"],
                       "title": "Tile footprints (PMTiles, built from the index)",
                       "description": "Vector tiles, layer `tiles`, zooms 0 to 8: one polygon "
                                      "per item and period, with the attributes the styles "
                                      "colour by.",
                       **asset_file(state["footprints"])},
    }
    for key, title, style, default in styles(cid, state):
        assets[f"style-{key}"] = {
            "href": f"./styles/{key}.json", "type": "application/vnd.mapbox.style+json",
            "roles": ["style", "default"] if default else ["style"],
            "title": title, "description": style["metadata"]["portolan:description"],
            **local_file(cdir / "styles" / f"{key}.json")}
    links = [
        {"rel": "root", "href": "../catalog.json", "type": "application/json"},
        {"rel": "parent", "href": "../catalog.json", "type": "application/json"},
        {"rel": "self", "href": f"{PUBLIC}/{cid}/collection.json", "type": "application/json"},
        {"rel": "describedby", "href": "./README.md", "type": "text/markdown",
         "title": "Collection README"},
        {"rel": "agents", "href": "./AGENTS.md", "type": "text/markdown",
         "title": "Collection agent guide"},
        {"rel": "via", "href": f"{STAC_BROWSER}/{cid}", "type": "text/html",
         "title": "The collection in Earth Genome's STAC Browser"},
        {"rel": "canonical", "href": f"{upstream.STAC}/collections/{cid}",
         "type": "application/json", "title": "The collection in Earth Genome's STAC API"},
        {"rel": "related", "href": SOURCE_COOP[cid], "type": "text/html",
         "title": "Earth Genome's files on Source Cooperative"},
        {"rel": "license", "href": LICENCE_URL, "type": "text/html",
         "title": "Creative Commons Attribution 4.0 International"},
        {"rel": "related", "href": f"../{EMBEDDINGS if cid == MOSAICS else MOSAICS}/collection.json",
         "type": "application/json",
         "title": TITLES[EMBEDDINGS if cid == MOSAICS else MOSAICS]},
        {"rel": "pmtiles", "href": "./footprints.pmtiles", "type": "application/vnd.pmtiles",
         "title": "Tile footprints", "pmtiles:layers": ["tiles"]},
        *nav_links(f"{cid}/collection.json"),
    ]
    if cid == EMBEDDINGS:
        links.insert(9, {"rel": "related", "href": V7, "type": "text/html",
                         "title": "Earth Index Embeddings V7 (newer, another model, not mirrored)"})
    for period in sorted(periods):
        links.append({"rel": "item", "href": f"./{period}/{period}.json",
                      "type": "application/geo+json", "title": label(period)})
    n_rows = sum(p["items"] for p in periods.values())
    return {
        "type": "Collection",
        "stac_version": "1.1.0",
        "stac_extensions": [SCHEMA, EXT["table"], EXT["partition"], EXT["file"], EXT["contacts"],
                            EXT["web-map-links"]],
        "id": cid,
        "title": TITLES[cid],
        "description": collection_description(cid, state),
        "license": "CC-BY-4.0",
        "keywords": KEYWORDS[cid],
        "providers": providers(cid),
        "contacts": contacts(),
        "attribution": ATTRIBUTION,
        "extent": {"spatial": {"bbox": spatial}, "temporal": {"interval": temporal}},
        "updated": updated_of(state),
        "earthindex:source_updated": max(p["source_updated"] for p in periods.values()),
        "partition:scheme": "hive",
        "partition:strategy": "attribute",
        "partition:keys": [{"name": "period", "type": "string",
                            "description": "Compositing period, `<start>_<end>`, for example "
                                           "`2023-01-01_2024-01-01`. The value is in the path "
                                           "only, not in the files."}],
        "partition:file_count": len(periods),
        "partition:glob": f"{S3}/{cid}/index/period=*/items.parquet",
        "table:row_count": n_rows,
        "table:primary_geometry": "geometry",
        "table:columns": table_columns(cid),
        "item_assets": {"index": {"type": "application/vnd.apache.parquet", "roles": ["data"],
                                  "title": "Item index partition (stac-geoparquet)"}},
        "assets": assets,
        "links": links,
    }


def root(states: dict) -> dict:
    return {
        "type": "Catalog",
        "stac_version": "1.1.0",
        "stac_extensions": [SCHEMA, EXT["contacts"]],
        "id": "earth-index",
        "title": "Earth Index Sentinel-2 mosaics and embeddings (Earth Genome)",
        "description": (
            "A Portolan catalog of two openly licensed collections of [Earth Genome]"
            "(https://earthgenome.org)'s [Earth Index](https://earthindex.ai) STAC API: "
            "cloud-free Sentinel-2 composites (2018 to 2024, near-global for 2022 and 2023) "
            "and 2024 image embeddings from a foundation model, both CC BY 4.0. Earth "
            "Genome's files stay where they are on Source Cooperative. This catalog adds an "
            "index per period as stac-geoparquet, overviews and footprint maps. The README "
            "lists the API's other collections and their licences; none is included. Read "
            "[AGENTS.md](AGENTS.md) before you query."),
        "keywords": ["Sentinel-2", "embeddings", "cloud-free mosaic", "Earth Index",
                     "Earth Genome", "STAC", "GeoParquet", "COG"],
        "contacts": contacts(),
        "updated": max(updated_of(s) for s in states.values()),
        "links": [
            {"rel": "root", "href": "./catalog.json", "type": "application/json",
             "title": "Earth Index (Earth Genome)"},
            {"rel": "self", "href": f"{PUBLIC}/catalog.json", "type": "application/json"},
            {"rel": "describedby", "href": "./README.md", "type": "text/markdown",
             "title": "Catalog README"},
            {"rel": "agents", "href": "./AGENTS.md", "type": "text/markdown",
             "title": "Catalog agent guide"},
            {"rel": "icon", "href": "./_assets/icon.png", "type": "image/png",
             "title": "Earth Index mirror icon"},
            {"rel": "via", "href": "https://browser.stac.earthgenome.org/", "type": "text/html",
             "title": "Earth Genome's STAC Browser"},
            {"rel": "canonical", "href": f"{upstream.STAC}/", "type": "application/json",
             "title": "Earth Genome's STAC API"},
            {"rel": "license", "href": LICENCE_URL, "type": "text/html",
             "title": "Creative Commons Attribution 4.0 International"},
            *nav_links("catalog.json"),
            *[{"rel": "child", "href": f"./{cid}/collection.json", "type": "application/json",
               "title": TITLES[cid]} for cid in COLLECTIONS],
        ],
    }


# ----------------------------------------------------------------- docs

def period_table(cid: str, state: dict) -> str:
    rows = ["| Period | Items | Files | Size | Files with an MD5 | Index |",
            "|---|---:|---:|---:|---:|---|"]
    for period, p in sorted(state["periods"].items()):
        rows.append(f"| {label(period)} | {fmt(p['items'])} | {fmt(p['assets'])} | "
                    f"{tb(p['bytes'])} | {fmt(p['assets_with_md5'])} | "
                    f"[items.parquet]({index_url(cid, period)}) |")
    return "\n".join(rows)


def dropped_text(cid: str, state: dict) -> str:
    lines = []
    for period, d in sorted(state.get("dropped_periods", {}).items()):
        items = f"{fmt(d['items'])} item{'' if d['items'] == 1 else 's'}"
        files = {r: n for r, n in d["assets"].items() if r != "no assets upstream"}
        why = "; ".join(f"{fmt(n)} file{'' if n == 1 else 's'} {r}"
                        for r, n in sorted(files.items()))
        if "no assets upstream" in d["assets"]:
            empty = d["assets"]["no assets upstream"]
            why = "; ".join(filter(None, [why, "no assets upstream" if empty == d["items"]
                                          else f"{fmt(empty)} item{'' if empty == 1 else 's'} with no assets upstream"]))
        lines.append(f"- The whole {label(period)} period, {items}: {why}.")
    for period, p in sorted(state["periods"].items()):
        for item_id, reasons in sorted(p["dropped_items"].items()):
            lines.append(f"- Item `{item_id}` ({label(period)}): {'; '.join(reasons)}.")
        kept = {r: n for r, n in p["dropped_assets"].items() if r != "no assets upstream"}
        if kept:
            reasons = ", ".join(f"{fmt(n)} {r}" for r, n in sorted(kept.items()))
            lines.append(f"- In {label(period)}, files left out: {reasons}.")
    return "\n".join(lines) or "- Nothing: every item and file the API lists is public."


def mosaics_readme(state: dict) -> str:
    cid = MOSAICS
    d = DEFAULT_PERIOD
    return f"""# {TITLES[cid]}

{nav_md(f"{cid}/collection.json")}

{collection_description(cid, state)}

![True colour, {label(d)}](thumbnail.png)

## What the data is

Earth Genome builds these composites for [Earth Index](https://earthindex.ai), its search
engine for the Earth's surface. Each item is one [MGRS](https://en.wikipedia.org/wiki/Military_Grid_Reference_System)
tile over one period. The [publisher's README]({UPSTREAM_README[cid]}) says the files are "COG
encoded GeoTiffs in Web Mercator (EPSG:3857)", that "All bands (except B10 as this was generated
from L2A) are available at their original native resolution", and that `generated_from` lists
"the Sentinel L2A assets which contributed". The scenes come from Element 84's
[Earth Search](https://earth-search.aws.element84.com/v1) catalogue of Sentinel-2 L2A.

An item has up to 13 files: the 12 L2A bands `B01` to `B12` and `B8A` (no `B10`), and `TCI`,
an 8-bit true-colour image. The STAC asset type of each is a cloud-optimized GeoTIFF.

| Period | Items | Files | Size | Files with an MD5 | Index |
|---|---:|---:|---:|---:|---|
{chr(10).join(period_table(cid, state).splitlines()[2:])}

2022 and 2023 cover most land between about 84 S and 84 N. 2018 to 2021 cover the same part of
northern South America each year, and the three short 2024 windows cover small areas. The
[footprint styles](#styles) show where.

## Quickstart

Find the 2023 tile over central Barcelona, and the URL of its true-colour file:

```sql
INSTALL spatial; LOAD spatial;
SELECT id, good_pxl_pct, assets.TCI.href AS tci, assets.B04."file:size" AS b04_bytes
FROM read_parquet('{index_url(cid, d)}')
WHERE ST_Intersects(geometry, ST_Point({POINT[0]}, {POINT[1]}))
ORDER BY id;
```

Near a tile edge the point can fall in two overlapping MGRS tiles, and the query then returns
both. [AGENTS.md](AGENTS.md) has more recipes: every period at once, reading pixels, and the overview.

## Styles

| Style | What it shows |
|---|---|
| True colour, {label(d)} (default) | The {label(d)} overview over a basemap |
| True colour, {label(SECOND_PERIOD)} | The {label(SECOND_PERIOD)} overview |
| Share of good pixels, {label(d)} | Each tile by `good_pxl_pct`, in percent |
| Regional and short periods | Where the periods other than 2022 and 2023 are |

## Licence and attribution

The STAC API gives the licence of this collection as `CC-BY-4.0` ([Creative Commons Attribution
4.0]({LICENCE_URL})), and the publisher's README says it "only requires attribution". Credit
"{ATTRIBUTION}" The mosaics are derived from Copernicus Sentinel-2 data.

## Known limitations

- Most band files were uploaded in parts, so their ETag is not a digest of the bytes. Those
  carry `file:size` only; the column "Files with an MD5" above counts the others.
- What this mirror leaves out, because the files are not public or not there:
{chr(10).join("  " + line for line in dropped_text(cid, state).splitlines())}
- `good_pxl_pct` is a share from 0 to 1, not a percentage, despite its name.
  <!-- claim check: SELECT id, good_pxl_pct FROM read_parquet('{index_url(cid, d)}') WHERE good_pxl_pct < 0 OR good_pxl_pct > 1 -->
- The publisher's newer imagery (V7, STAC collection `sentinel2-yearly-mosaics-v7`) gives
  `other` as its licence in the STAC API, so it is not included.
- The files are in Web Mercator, so a pixel's ground size shrinks with the cosine of the
  latitude. The tile's UTM zone is in `mgrs:utm_zone` if you need to reproject.
- The publisher's README mentions a [tile cache archive](https://data.source.coop/earthgenome/sentinel2-temporal-mosaics/cache.tar.gz)
  of zoom levels 0 to 8. It is not an asset of the STAC items, and this mirror does not
  index it.

## Provenance

Built by [`tools/`]({REPO}/tree/main/tools) from the STAC API
(`{upstream.STAC}/collections/{cid}/items`) and an anonymous listing of
`s3://{upstream.BUCKET}/{upstream.COLLECTIONS[cid]}`, which gives each file's size and ETag.
A [weekly sync]({REPO}/blob/main/.github/workflows/sync.yml) repeats both and rebuilds a period
only when its items or files changed. `updated` on each item is the time of its last rebuild;
`earthindex:source_updated` is the newest `last_updated` the publisher wrote in it.
"""


def mosaics_agents(state: dict) -> str:
    cid = MOSAICS
    d = DEFAULT_PERIOD
    return f"""# AGENTS.md: {cid}

Every claim here is quoted from the publisher or measured from the files. The collection's
`table:columns` describe each index column. This guide covers what they do not.

## Layout

- One item per compositing period, `<period>/<period>.json`. Its `index` asset is
  `index/period=<start>_<end>/items.parquet`: stac-geoparquet, one row per upstream item
  (an MGRS tile in that period), sorted by `id`.
- Every period at once: `{S3}/{cid}/index/period=*/items.parquet` with
  `hive_partitioning = true`, which adds a `period` column. HTTPS URLs do not glob.
- Each mosaic period item also has an `overview` asset, `overviews/<period>.tif`.
- The band files stay in Earth Genome's bucket, `https://data.source.coop/{upstream.COLLECTIONS[cid]}<id>/<band>.tif`.

## Join keys

- `id` is `<MGRS tile>_<start>_<end>`; `grid:code` is `MGRS-<tile>`. The same MGRS tile in
  another period has another `id` and the same `grid:code`.
- The embeddings collection uses the same MGRS tiles. Its `generated_from` points at
  `stac.earthgenome.org/collections/sentinel2-yearly-mosaics/items/<tile>_2024-01-01_2025-01-01`,
  an item of another collection, not this one: join on `grid:code` and treat the match as the
  same place, not the same pixels.

## CRS

- Band files and overviews: EPSG:3857 (Web Mercator), on the GoogleMapsCompatible grid
  (`gdalinfo` of a TCI file shows the tiling scheme `GoogleMapsCompatible` at zoom 14, about
  9.55 m a pixel in projected metres; a few files are coarser). Ground distance per pixel is
  smaller away from the equator.
- Index `geometry` and `bbox`: OGC:CRS84 longitude and latitude.

## Quirks

- `good_pxl_pct` runs from 0 to 1. Multiply by 100 for a percentage. Every period's partition
  has the same columns; `good_pxl_pct` is null where the publisher gave no value (all of
  2019).
- `datetime` is null; filter on `start_datetime` and `end_datetime`. `end_datetime` is the first
  day after the period.
- Not every file carries `file:checksum`: only single-part uploads have an MD5 ETag. Compare
  with `file:size`, or hash the file yourself.
- A few items have only some files. Count them with `assets.B01 IS NULL`.
- Neighbouring MGRS tiles overlap at their edges, so a point can fall in two rows of one period.
- `generated_from` lists, in the publisher's words, "the Sentinel L2A assets which contributed
  to this asset"; how many pixels each gave is not recorded.

## Recipes

Every period at once, from the partitions (DuckDB reads the public bucket anonymously):

```sql
SET s3_region = 'us-west-2';
SELECT period, count(*) AS items, round(avg(good_pxl_pct), 3) AS mean_good
FROM read_parquet('{S3}/{cid}/index/period=*/items.parquet', hive_partitioning = true)
GROUP BY period
ORDER BY period;
```

The history of one MGRS tile across periods:

```sql
SET s3_region = 'us-west-2';
SELECT period, id, good_pxl_pct, len(generated_from) AS scenes
FROM read_parquet('{S3}/{cid}/index/period=*/items.parquet', hive_partitioning = true)
WHERE "grid:code" = 'MGRS-20LKP'
ORDER BY period;
```

Read a 512 x 512 pixel window of red reflectance from a band file, with rasterio:

```python
import duckdb
import rasterio
from rasterio.windows import Window

con = duckdb.connect()
con.sql("INSTALL spatial; LOAD spatial;")
href = con.execute(\"\"\"
    SELECT assets.B04.href
    FROM read_parquet('{index_url(cid, d)}')
    WHERE id = '{POINT_TILE}_{d}'
\"\"\").fetchone()[0]
with rasterio.Env(GDAL_DISABLE_READDIR_ON_OPEN="EMPTY_DIR"):
    with rasterio.open(href) as src:
        red = src.read(1, window=Window(4096, 4096, 512, 512))
        print(src.crs, src.res, src.nodata, red.dtype, red.shape, int(red.max()))
```

Read the {label(d)} overview around a point:

```python
import rasterio
from rasterio.windows import from_bounds

url = "{overview_url(d)}"
with rasterio.open(url) as src:
    window = from_bounds(200000, 4900000, 300000, 5150000, src.transform)
    rgba = src.read(window=window)
    print(src.crs, rgba.shape, int((rgba[3] == 255).sum()), "pixels with data")
```

## Related

[{EMBEDDINGS}](../{EMBEDDINGS}/AGENTS.md) holds Earth Genome's 2024 embeddings on the same MGRS
tiles.
"""


def mean_mb(period_entry: dict) -> str:
    """The mean file size of a period, from the state, in whole MB."""
    return fmt(round(period_entry["bytes"] / period_entry["assets"] / 1e6))


def embeddings_readme(state: dict) -> str:
    cid = EMBEDDINGS
    (period, p), = sorted(state["periods"].items())
    url = f"https://data.source.coop/{upstream.COLLECTIONS[cid]}2024/{POINT_TILE}_{period}.parquet"
    return f"""# {TITLES[cid]}

{nav_md(f"{cid}/collection.json")}

{collection_description(cid, state)}

![Embeddings per tile](thumbnail.png)

## What the data is

An embedding is a vector that a neural network computes for a small patch of an image. Patches
that look alike get vectors that are close together, so the vectors support "find more places
like this one" searches and small classifiers without running a model. Earth Genome computed
these for [Earth Index](https://earthindex.ai) from yearly Sentinel-2 composites, one file per
MGRS tile, named "according to their original UTM grid number, concatenated with the start
and end dates" ([publisher's README]({UPSTREAM_README[cid]})).

| Period | Files | Embeddings | Size | Index |
|---|---:|---:|---:|---|
| {label(period)} | {fmt(p['items'])} | {fmt(p['embeddings'])} | {tb(p['bytes'])} | [items.parquet]({index_url(cid, period)}) |

## The embedding format

Each file is GeoParquet with three columns (from the publisher's README and the files' own
schema):

| Column | Parquet type | Meaning |
|---|---|---|
| `id` | uint64 | An identifier of the point. The publisher does not say how it is built. |
| `embedding` | list of float32 | The vector, 384 values |
| `geometry` | WKB point, WGS 84 | The point the vector describes |

Every file's footer carries the publisher's `emb` metadata, and this mirror read all of them
(the files it could not read are listed under [Known limitations](#known-limitations)):
<!-- claim check: SELECT id FROM read_parquet('{index_url(cid, period)}') WHERE "table:row_count" IS NULL OR "table:row_count" < 1 -->

- **Model**: `dinov2_vits14_softcon`, "SoftCon", family DinoV2, "Multi-label Guided Soft
  Contrastive Learning for Efficient Earth Observation Pretraining" ([source]({SOFTCON})).
  The footer adds: "The class token is extracted from the last layer of the transformer model."
- **Dimensions**: 384 (`"dim": 384`).
- **Data type**: float32. The Arrow schema in every footer is `fixed_size_list<float>[384]`,
  which pyarrow reads as is; DuckDB reads the Parquet list as `FLOAT[]`, so cast it to
  `FLOAT[384]` for its array functions.
- **Quantization**: none (`"quantization": "None"`). Values are raw model outputs, not unit
  vectors: normalise before a dot product, or use cosine similarity.
- **Source imagery**: the footer names "Sentinel2 Temporal Mosaics"; each STAC item's
  `generated_from` names an item of the `sentinel2-yearly-mosaics` collection (see
  [Known limitations](#known-limitations)).

The publisher does not document the patch size, the stride, the band order or the scaling fed
to the model for this product.

## Read the vector for one point

The embedding nearest central Barcelona, from tile `{POINT_TILE}`:

```sql
INSTALL spatial; LOAD spatial;
SELECT id, ST_AsText(geometry) AS point, len(embedding) AS dims, embedding[1:4] AS first_values
FROM read_parquet('{url}')
ORDER BY ST_Distance(geometry, ST_Point({POINT[0]}, {POINT[1]}))
LIMIT 1;
```

DuckDB reads only the columns it needs, so this takes seconds on a file of
{mean_mb(p)} MB on average. To find the
file for any other point, query the index:

```sql
INSTALL spatial; LOAD spatial;
SELECT id, assets.embeddings.href AS file, "table:row_count" AS embeddings
FROM read_parquet('{index_url(cid, period)}')
WHERE ST_Intersects(geometry, ST_Point(-122.42, 37.77));
```

[AGENTS.md](AGENTS.md) shows a similarity search and how to read the footer metadata.

## Styles

| Style | What it shows |
|---|---|
| Embeddings per tile (default) | Each tile by its number of embeddings |
| Month of processing | Each tile by the month of the publisher's `last_updated` |

## Licence and attribution

The STAC API gives the licence of this collection as `CC-BY-4.0` ([Creative Commons Attribution
4.0]({LICENCE_URL})), and so does every file's footer (`"license": "CC-BY-4.0"`). Credit
"{ATTRIBUTION}"

## Known limitations

- The publisher marks this product deprecated: "This product is no longer updated. The latest
  generation is Earth Index Embeddings V7". It also warns that V7 "uses a different model ...
  so vectors from the two products are not comparable and must not be mixed in one index or
  similarity search". The STAC API's `ssl4eo_yearly_embeddings_v7` (also `CC-BY-4.0`) names
  the model the V7 README gives, "SSL4EO-S12 DINO ViT-S/16", not this product's SoftCon, and
  keeps its files in another bucket (`s3://ei-ssl4eo-embeddings`). It is outside the scope of
  this mirror and not included.
- What this mirror leaves out, because the files are not public, not there or not readable:
{chr(10).join("  " + line for line in dropped_text(cid, state).splitlines())}
- Every file was uploaded in parts, so no file has an MD5 checksum; compare `file:size`.
- The publisher's README says the files are "in EPSG:4626 projection"; the files' GeoParquet
  metadata says WGS 84, EPSG:4326, which is what `proj:code` says too.
- `generated_from` on each item names the `sentinel2-yearly-mosaics` collection, whose STAC
  licence is `proprietary`; the imagery itself is not mirrored here. The 2024 period of the
  [temporal mosaics](../{MOSAICS}/README.md) is not public either.
- The number of points per file is in `table:row_count`. The files far below their
  neighbours (the red tiles of the default style) are listed by:

```sql
SELECT id, "table:row_count" AS embeddings
FROM read_parquet('{index_url(cid, period)}')
WHERE "table:row_count" < 200000
ORDER BY embeddings;
```

  The publisher does not say why these files are smaller.

## Provenance

Built by [`tools/`]({REPO}/tree/main/tools) from the STAC API
(`{upstream.STAC}/collections/{cid}/items`), an anonymous listing of
`s3://{upstream.BUCKET}/{upstream.COLLECTIONS[cid]}` and a read of every file's Parquet
footer (row count, model and dimension). A [weekly sync]({REPO}/blob/main/.github/workflows/sync.yml)
repeats them and rereads only files whose ETag changed.
"""


def embeddings_agents(state: dict) -> str:
    cid = EMBEDDINGS
    (period, p), = sorted(state["periods"].items())
    url = f"https://data.source.coop/{upstream.COLLECTIONS[cid]}2024/{POINT_TILE}_{period}.parquet"
    return f"""# AGENTS.md: {cid}

Every claim here is quoted from the publisher or measured from the files. The collection's
`table:columns` describe the index; the README describes the embedding files.

## Layout

- One item, `{period}/{period}.json`, whose `index` asset is
  `index/period={period}/items.parquet`: stac-geoparquet, one row per embedding file.
- The embedding files stay in Earth Genome's bucket:
  `https://data.source.coop/{upstream.COLLECTIONS[cid]}2024/<MGRS tile>_{period}.parquet`.
  The file name without `.parquet` is the item `id`.

## Join keys

- Index to files: `assets.embeddings.href`. One file per row.
- To the mosaics: `grid:code`, for example `MGRS-{POINT_TILE}`, is the same MGRS tile in
  [{MOSAICS}](../{MOSAICS}/AGENTS.md). The embeddings were computed from another collection
  (see `generated_from`), so a mosaic pixel and an embedding describe the same place, not
  necessarily the same composite.
- Inside a file, `id` is unique per point; the publisher does not say how it is built, so do
  not decode it.

## CRS

The points are WGS 84 longitude and latitude (the files' GeoParquet `geo` metadata).
`ST_Distance` on them is in degrees; use `ST_Distance_Sphere` for metres.

## Quirks

- `embedding` is `FLOAT[]`, not `FLOAT[384]`. Cast it before `array_cosine_similarity` or
  `array_inner_product`.
- The vectors are not normalised. Use cosine similarity, or normalise first.
- A file holds {fmt(round(p["embeddings"] / p["items"]))} rows and {mean_mb(p)} MB on average. Select the columns you need:
  DuckDB then reads only those.
- Vectors from Earth Genome's V7 product (another model) are not comparable with these.
- `proj:epsg` is the string `"4326"` in the index, not an integer.

## Recipes

Footer metadata of one file, including the model and the dimension:

```sql
SELECT decode(value) AS emb
FROM parquet_kv_metadata('{url}')
WHERE decode(key) = 'emb';
```

Similarity search inside one tile: the five points most like the one nearest central
Barcelona.

```sql
INSTALL spatial; LOAD spatial;
SET enable_progress_bar = false;  -- the scan takes seconds, so keep stdout clean for scripts
WITH tile AS (
    SELECT id, geometry, embedding::FLOAT[384] AS v
    FROM read_parquet('{url}')
),
query AS (
    SELECT v FROM tile
    ORDER BY ST_Distance(geometry, ST_Point({POINT[0]}, {POINT[1]}))
    LIMIT 1
)
SELECT tile.id, ST_AsText(tile.geometry) AS point,
       round(array_cosine_similarity(tile.v, query.v), 4) AS similarity
FROM tile, query
ORDER BY similarity DESC
LIMIT 5;
```

From a point anywhere to its vector, in Python: the index finds the file, then the file is read.

```python
import duckdb

lon, lat = 2.3522, 48.8566  # Paris
con = duckdb.connect()
con.sql("INSTALL spatial; LOAD spatial;")
href = con.execute(f\"\"\"
    SELECT assets.embeddings.href
    FROM read_parquet('{index_url(cid, period)}')
    WHERE ST_Intersects(geometry, ST_Point({{lon}}, {{lat}}))
    ORDER BY id LIMIT 1
\"\"\").fetchone()[0]
row = con.execute(f\"\"\"
    SELECT id, embedding FROM read_parquet('{{href}}')
    ORDER BY ST_Distance(geometry, ST_Point({{lon}}, {{lat}})) LIMIT 1
\"\"\").fetchone()
print(href.rsplit("/", 1)[-1], row[0], len(row[1]))
```

Embeddings per UTM zone, from the index alone:

```sql
SELECT "mgrs:utm_zone" AS zone, count(*) AS files, sum("table:row_count") AS embeddings
FROM read_parquet('{index_url(cid, period)}')
GROUP BY zone
ORDER BY embeddings DESC
LIMIT 5;
```
"""


def root_readme(states: dict, others: dict) -> str:
    rows = []
    for cid in COLLECTIONS:
        s = states[cid]
        n = sum(p["items"] for p in s["periods"].values())
        rows.append(f"| [{TITLES[cid]}]({browser(f'{cid}/collection.json')}) | {fmt(n)} | "
                    f"[README]({cid}/README.md) · [AGENTS.md]({cid}/AGENTS.md) |")
    closed = {c: lic for c, lic in others.items() if lic != upstream.LICENCE}
    opened = sorted(c for c, lic in others.items() if lic == upstream.LICENCE)
    excluded = "\n".join(f"| `{cid}` | `{lic}` |" for cid, lic in sorted(closed.items()))
    open_list = ", ".join(f"`{c}`" for c in opened)
    open_text = (f"""

{len(opened)} more collections give `CC-BY-4.0`: {open_list}. They are open, but outside the
scope of this mirror ([portolan-data#172](https://github.com/portolan-sdi/portolan-data/issues/172)),
which covers the two collections above; they are not included.""" if opened else "")
    return f"""# Earth Index Sentinel-2 mosaics and embeddings (Earth Genome)

{nav_md("catalog.json")}

A [Portolan](https://www.portolan-sdi.org/) catalog of the openly licensed part of
[Earth Index](https://earthindex.ai), the search engine for the Earth's surface that
[Earth Genome](https://earthgenome.org) builds from Sentinel-2. Earth Genome publishes the
files on [Source Cooperative](https://source.coop/earthgenome) and describes them in a
[STAC API]({upstream.STAC}/). This catalog links those files where they are and adds what the
API does not have: an index per period as stac-geoparquet you can query with DuckDB, file sizes
and (where the bucket has them) checksums, overviews, footprint maps and documentation. Read
[AGENTS.md](AGENTS.md) before you query.

| Collection | Upstream items indexed | Docs |
|---|---:|---|
{chr(10).join(rows)}

## What is not here, and why

The STAC API has {len(others) + len(COLLECTIONS)} collections. This catalog holds two of
them. These {len(closed)} are not openly licensed: their `license` field is not `CC-BY-4.0`, so
they are not mirrored.

| Upstream collection | `license` in the STAC API |
|---|---|
{excluded}{open_text}

Two of Earth Genome's Source Cooperative READMEs say CC BY 4.0 for imagery the API marks
otherwise: [`earthindeximagery`](https://data.source.coop/earthgenome/earthindeximagery/README.md),
which holds "calendar-year mosaics for 2022, 2023, 2024 and 2025", and
[`earthindeximagery-v7`](https://data.source.coop/earthgenome/earthindeximagery-v7/README.md),
whose README names the STAC collection `sentinel2-yearly-mosaics-v7` (`other` above). This
catalog follows the API until the publisher resolves it.

## Licence

Both collections are [CC BY 4.0]({LICENCE_URL}). Credit "{ATTRIBUTION}"

## How this mirror stays current

A [weekly workflow]({REPO}/blob/main/.github/workflows/sync.yml) crawls the STAC API, lists
Earth Genome's bucket, and rebuilds a period only when its items or files changed. It stops if
a collection's licence is no longer `CC-BY-4.0`. Contact: [{CONTACT}](mailto:{CONTACT}).
"""


def root_agents(states: dict) -> str:
    return f"""# AGENTS.md: Earth Index mirror

Every claim here is quoted from the publisher or measured from the files.

## What this catalog holds

Two collections, each indexed by compositing period:

- [{MOSAICS}]({MOSAICS}/AGENTS.md): per MGRS tile and period, 12 Sentinel-2 L2A bands and a
  true-colour image, COGs in EPSG:3857.
- [{EMBEDDINGS}]({EMBEDDINGS}/AGENTS.md): per MGRS tile, a GeoParquet file of 384-value
  embeddings at points, for 2024.

Root: `{PUBLIC}/catalog.json`.

## How to read it

The indexes are stac-geoparquet. Read one period over HTTPS, or every period with an `s3://`
glob and `hive_partitioning = true`:

```sql
SET s3_region = 'us-west-2';
SELECT period, count(*) AS rows
FROM read_parquet('{S3}/*/index/period=*/items.parquet', hive_partitioning = true, union_by_name = true)
GROUP BY period
ORDER BY period;
```

Each row's `assets` struct holds the hrefs of Earth Genome's files on `data.source.coop`. The
files are public and need no credentials.

## Join keys

`grid:code` (`MGRS-<tile>`) is the same MGRS tile in both collections. `id` is
`<tile>_<start>_<end>` in both, but the embeddings come from another upstream collection, so
the ids of the two do not match one to one.

## Quirks

- `datetime` is null everywhere; use `start_datetime` and `end_datetime`.
- `file:checksum` is present only for files uploaded in one part.
- The band files are in Web Mercator; the index geometries and the embedding points are
  longitude and latitude.
"""


# ----------------------------------------------------------------- build

def build() -> None:
    states = {cid: load_state(cid) for cid in COLLECTIONS}
    others = load_upstream_catalog().get("excluded", {})
    for cid, state in states.items():
        # In the order they must be rebuilt.
        for period, p in sorted(state["periods"].items()):
            if p.get("pending"):
                raise SystemExit(f"{cid} {period}: {p['pending']} pending; run "
                                 f"tools/make_overview.py {period}")
        if state.get("pending_footprints") or "footprints" not in state:
            raise SystemExit(f"{cid}: footprints are pending; run tools/build_footprints.py {cid}")
        if state.get("pending_thumbnail"):
            raise SystemExit(f"{cid}: the thumbnail is pending; run tools/make_thumbnail.py {cid}")
        if cid == EMBEDDINGS and len(state["periods"]) != 1:
            # The embeddings docs describe one period, one model and one file
            # format. A new period may be another model (V7 was): a person
            # reads it and extends the docs before it is published.
            raise SystemExit(f"{cid}: the state holds {len(state['periods'])} periods "
                             f"({', '.join(sorted(state['periods']))}); the embeddings docs "
                             "describe exactly one. Review the new period and extend "
                             "embeddings_readme and embeddings_agents before publishing.")
    # Every check passes before anything is written.
    for cid, state in states.items():
        cdir = CATALOG / cid
        # Styles first: the collection records their sizes and checksums.
        for key, _, style, _ in styles(cid, state):
            write_json(cdir / "styles" / f"{key}.json", style)
        write_json(cdir / "collection.json", collection(cid, state))
        for period, entry in sorted(state["periods"].items()):
            write_json(cdir / period / f"{period}.json", period_item(cid, period, entry))
        readme, agents = ((mosaics_readme, mosaics_agents) if cid == MOSAICS
                          else (embeddings_readme, embeddings_agents))
        write_text(cdir / "README.md", readme(state))
        write_text(cdir / "AGENTS.md", agents(state))
    write_json(CATALOG / "catalog.json", root(states))
    write_text(CATALOG / "README.md", root_readme(states, others))
    write_text(CATALOG / "AGENTS.md", root_agents(states))


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--from-published", action="store_true",
                    help="replace work/state/ with the published sync/ files first")
    args = ap.parse_args()
    if args.from_published:
        print("downloaded:", download_published())
    build()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
