"""Turn one upstream snapshot into the period partitions and the sync state.

Input: the snapshot ``tools/upstream.py crawl`` cached (collection JSON,
every item, the bucket listing). Output, per collection:

- ``catalog/<cid>/index/period=<start>_<end>/items.parquet``: one
  stac-geoparquet partition per compositing period, one row per upstream
  item, sorted by id. Rows keep the publisher's fields, with four changes,
  each listed in the collection's AGENTS.md:
  1. an asset whose href is not a file in the public Source Cooperative
     listing is dropped (the 2024 mosaics name a private bucket, and 10
     embedding files are missing), and an item left with no asset is dropped;
  2. every kept asset gets ``file:size`` from the listing, and
     ``file:checksum`` (an MD5 multihash, ``d50110`` + hex) when the object
     was a single-part upload, whose ETag is its MD5. A multipart ETag is not
     a digest of the bytes, so those assets carry a size only;
  3. the constant ``z = 0`` is dropped from the footprint coordinates, and
     an item with no ``datetime`` key gets ``datetime: null`` (STAC requires
     the key; the interval is in ``start_datetime`` and ``end_datetime``);
  4. embedding rows get ``table:row_count``, the number of embeddings in the
     file, read from its Parquet footer.
- ``work/state/<cid>.json``: what the catalog is built from. Per period, a
  fingerprint of the inputs (every row and every asset's ETag), counts, the
  bbox, the partition's size and sha256, and what was dropped and why.

A period whose fingerprint did not change is not rewritten.

    python tools/build_index.py sentinel2-yearly-embeddings
"""
from __future__ import annotations

import argparse
import copy
import hashlib
import json
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))
import upstream  # noqa: E402

CATALOG = ROOT / "catalog"
STATE = ROOT / "work" / "state"
FILE_EXT = "https://stac-extensions.github.io/file/v2.1.0/schema.json"
TABLE_EXT = "https://stac-extensions.github.io/table/v1.2.0/schema.json"
EMBEDDINGS = "sentinel2-yearly-embeddings"
MOSAICS = "sentinel2-temporal-mosaics"
# The mosaic period the default style and the thumbnail show.
DEFAULT_PERIOD = "2023-01-01_2024-01-01"
# Every embedding file's footer must say this, or the documentation is wrong.
EMB_MODEL = "dinov2_vits14_softcon"
EMB_DIM = 384


def now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def write_json(path: Path, value) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(value, indent=1, sort_keys=True) + "\n")
    tmp.replace(path)


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


def period_of(item: dict, strict: bool = True) -> str:
    """``<start>_<end>`` from the item's interval.

    With ``strict``, the item id must end with it. One upstream item with no
    assets (34MBC_2023-01-01_2024-01-01, interval 2023-01-01 to 2023-06-01)
    breaks that rule; it is dropped anyway, so it is checked leniently.
    """
    props = item["properties"]
    label = f"{props['start_datetime'][:10]}_{props['end_datetime'][:10]}"
    if strict and not item["id"].endswith(f"_{label}"):
        raise SystemExit(f"{item['id']}: id does not end with its interval {label}")
    return label


def flat_coords(coords):
    """Drop a third coordinate that is exactly 0; refuse any other value."""
    if coords and isinstance(coords[0], (int, float)):
        if len(coords) == 3:
            if coords[2] != 0:
                raise SystemExit(f"footprint has a non-zero z: {coords}")
            return coords[:2]
        return coords
    return [flat_coords(c) for c in coords]


def md5_multihash(etag: str) -> str | None:
    """An MD5 multihash from a single-part ETag; None for a multipart ETag."""
    if "-" in etag or len(etag) != 32:
        return None
    return "d50110" + etag.lower()


def normalise(item: dict, files: dict[str, dict], prefix: str,
              unreadable: frozenset = frozenset()) -> tuple[dict | None, dict]:
    """The index row for one item, and why any asset was dropped.

    Returns (row, dropped) where ``dropped`` maps asset key to a reason.
    ``row`` is None when no asset is left.
    """
    row = copy.deepcopy(item)
    dropped, kept = {}, {}
    for key, asset in sorted(row.get("assets", {}).items()):
        href = asset.get("href", "")
        if not href.startswith(upstream.DATA + prefix):
            dropped[key] = "not on Source Cooperative"
            continue
        entry = files.get(href[len(upstream.DATA):])
        if entry is None:
            dropped[key] = "missing from the Source Cooperative listing"
            continue
        if href[len(upstream.DATA):] in unreadable:
            dropped[key] = "not a readable Parquet file"
            continue
        asset["file:size"] = entry["size"]
        checksum = md5_multihash(entry["etag"])
        if checksum:
            asset["file:checksum"] = checksum
        kept[key] = asset
    if not kept:
        return None, dropped or {"": "no assets upstream"}
    row["assets"] = kept
    row["geometry"] = dict(row["geometry"], coordinates=flat_coords(row["geometry"]["coordinates"]))
    row["properties"].setdefault("datetime", None)
    exts = list(row.get("stac_extensions", []))
    if FILE_EXT not in exts:
        exts.append(FILE_EXT)
    row["stac_extensions"] = exts
    return row, dropped


def asset_keys(row: dict) -> list[str]:
    return [a["href"][len(upstream.DATA):] for a in row["assets"].values()]


def fingerprint(rows: list[dict], files: dict[str, dict]) -> str:
    """sha256 over every row and the ETag of every object a row links."""
    digest = hashlib.sha256()
    for row in rows:
        etags = {k: files[k]["etag"] for k in asset_keys(row)}
        digest.update(json.dumps([row, etags], sort_keys=True, separators=(",", ":")).encode())
        digest.update(b"\n")
    return digest.hexdigest()


def footer(key: str) -> dict:
    """Row count, embedding model and dimension from one file's Parquet footer."""
    import pyarrow.fs as pafs
    import pyarrow.parquet as pq
    import pyarrow as pa
    fs = pafs.S3FileSystem(anonymous=True, region=upstream.REGION)
    for attempt in range(1, upstream.ATTEMPTS + 1):
        try:
            md = pq.read_metadata(fs.open_input_file(f"{upstream.BUCKET}/{key}"))
            break
        except pa.ArrowInvalid as exc:
            # Not a network error: the object has no Parquet footer (a
            # truncated upload). It is reported and left out of the index.
            return {"error": str(exc)}
        except OSError as exc:
            if attempt == upstream.ATTEMPTS:
                raise
            print(f"  retry {key}: {exc}", file=sys.stderr, flush=True)
            time.sleep(2 ** attempt)
    emb = json.loads((md.metadata or {}).get(b"emb", b"{}"))
    schema = md.schema.to_arrow_schema()
    return {"rows": md.num_rows,
            "model": (emb.get("model") or {}).get("id"),
            "dim": (emb.get("embedding") or {}).get("dim"),
            "quantization": (emb.get("embedding") or {}).get("quantization"),
            "embedding_type": str(schema.field("embedding").type) if "embedding" in schema.names else None}


def row_counts(keys: list[str], files: dict[str, dict], prior: dict) -> dict:
    """Footer facts per embedding file, reusing ``prior`` where the ETag is unchanged."""
    out, todo = {}, []
    for key in keys:
        old = prior.get(key)
        if old and old.get("etag") == files[key]["etag"]:
            out[key] = old
        else:
            todo.append(key)
    if todo:
        print(f"  reading {len(todo)} Parquet footers", flush=True)
        with ThreadPoolExecutor(upstream.WORKERS) as pool:
            for n, (key, facts) in enumerate(zip(todo, pool.map(footer, todo)), 1):
                out[key] = dict(facts, etag=files[key]["etag"])
                if n % 1000 == 0:
                    print(f"  {n}/{len(todo)} footers", flush=True)
    bad = {k: v for k, v in out.items()
           if "error" not in v and (v["model"], v["dim"]) != (EMB_MODEL, EMB_DIM)}
    if bad:
        raise SystemExit(f"{len(bad)} embedding files are not {EMB_MODEL} with {EMB_DIM} "
                         f"dimensions, e.g. {next(iter(bad.items()))}; update the docs")
    return out


def bbox_of(rows: list[dict]) -> list[float]:
    boxes = [r["bbox"] for r in rows]
    return [min(b[0] for b in boxes), min(b[1] for b in boxes),
            max(b[2] for b in boxes), max(b[3] for b in boxes)]


# Every mosaic partition has the same Parquet schema, whatever its items
# hold, so the partitions read together (rashid PTL-DAT-014). rustac infers
# the schema from the rows: a period where no file has an MD5 ETag, or no
# item a good_pxl_pct, would otherwise lack those fields.
MOSAIC_BANDS = ("B01", "B02", "B03", "B04", "B05", "B06", "B07", "B08", "B09", "B11",
                "B12", "B8A", "TCI")
MOSAIC_ORDER = ("type", "stac_version", "stac_extensions", "id", "proj:epsg", "mgrs:utm_zone",
                "links", "assets", "collection", "datetime", "start_datetime", "end_datetime",
                "generated_from", "good_pxl_pct", "grid:code", "last_updated", "bbox", "geometry")


def mosaic_types():
    import pyarrow as pa
    asset = pa.struct([("href", pa.string()), ("title", pa.string()),
                       ("description", pa.string()), ("type", pa.string()),
                       ("roles", pa.list_(pa.string())), ("file:size", pa.int64()),
                       ("file:checksum", pa.string())])
    when = pa.timestamp("ms", tz="UTC")
    return {
        "type": pa.string(), "stac_version": pa.string(), "stac_extensions": pa.list_(pa.string()),
        "id": pa.string(), "proj:epsg": pa.int64(), "mgrs:utm_zone": pa.string(),
        "links": pa.list_(pa.struct([("href", pa.string()), ("rel", pa.string()),
                                     ("type", pa.string())])),
        "assets": pa.struct([(band, asset) for band in MOSAIC_BANDS]),
        "collection": pa.string(), "datetime": when, "start_datetime": when, "end_datetime": when,
        "generated_from": pa.list_(pa.string()), "good_pxl_pct": pa.float64(),
        "grid:code": pa.string(), "last_updated": pa.string(),
        "bbox": pa.struct([(k, pa.float64()) for k in ("xmin", "ymin", "xmax", "ymax")]),
        "geometry": pa.binary(),
    }


def conform(array, typ):
    """`array` as type `typ`: struct fields reordered, missing ones null."""
    import pyarrow as pa
    if isinstance(array, pa.ChunkedArray):
        array = array.combine_chunks()
    if pa.types.is_struct(typ):
        have = {array.type.field(i).name for i in range(array.type.num_fields)}
        extra = have - {f.name for f in typ}
        if extra:
            raise SystemExit(f"unexpected field(s) {sorted(extra)} in {array.type}")
        children = [conform(array.field(f.name), f.type) if f.name in have
                    else pa.nulls(len(array), f.type) for f in typ]
        return pa.StructArray.from_arrays(children, fields=list(typ),
                                          mask=array.is_null() if array.null_count else None)
    return array.cast(typ)


def conform_mosaics(table):
    import pyarrow as pa
    names = set(table.column_names)
    if names - set(MOSAIC_ORDER):
        raise SystemExit(f"unexpected column(s) {sorted(names - set(MOSAIC_ORDER))} "
                         "in a mosaic partition; add them to MOSAIC_ORDER")
    for name in ("type", "stac_version", "id", "assets", "collection", "bbox", "geometry"):
        if name not in names:
            raise SystemExit(f"a mosaic partition has no {name!r} column")
    fixed = mosaic_types()
    fields, columns = [], []
    for name in MOSAIC_ORDER:
        typ = fixed[name]
        fields.append(pa.field(name, typ))
        columns.append(conform(table[name], typ) if name in names else pa.nulls(len(table), typ))
    return pa.Table.from_arrays(columns, schema=pa.schema(fields, metadata=table.schema.metadata))


def write_partition(path: Path, rows: list[dict], cid: str = "") -> None:
    import rustac
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp.parquet")
    rustac.write_sync(str(tmp), rows)
    if cid == MOSAICS:
        import pyarrow.parquet as pq
        meta = pq.read_metadata(tmp)
        # pyarrow does not carry a file's key-value metadata (the `geo` and
        # `stac-geoparquet` keys) into the table it reads: copy them over.
        keep = {k: v for k, v in (meta.metadata or {}).items() if k != b"ARROW:schema"}
        if b"geo" not in keep:
            raise SystemExit(f"{tmp}: rustac wrote no GeoParquet metadata")
        table = conform_mosaics(pq.read_table(tmp)).replace_schema_metadata(keep)
        compression = meta.row_group(0).column(0).compression if meta.num_row_groups else "zstd"
        pq.write_table(table, tmp, compression=compression.lower())
    tmp.replace(path)


def partition_path(cid: str, period: str) -> Path:
    return CATALOG / cid / "index" / f"period={period}" / "items.parquet"


def build(cid: str, snapshot: dict, state_path: Path, force: bool = False) -> dict:
    """Rebuild the partitions whose inputs changed. Returns the periods rebuilt."""
    prior = json.loads(state_path.read_text()) if state_path.exists() else {}
    prefix = upstream.COLLECTIONS[cid]
    files = snapshot["listing"]
    by_period: dict[str, list[dict]] = {}
    dropped_items: dict[str, dict] = {}
    dropped_assets: dict[str, dict[str, int]] = {}
    rows_cache = prior.get("embedding_files", {})
    unreadable: frozenset = frozenset()
    if cid == EMBEDDINGS:
        # Footers first: a file without one is dropped like a missing file.
        keys = sorted({a["href"][len(upstream.DATA):] for item in snapshot["items"]
                       for a in item.get("assets", {}).values()
                       if a.get("href", "").startswith(upstream.DATA + prefix)
                       and a["href"][len(upstream.DATA):] in files})
        rows_cache = row_counts(keys, files, rows_cache)
        unreadable = frozenset(k for k, v in rows_cache.items() if "error" in v)
    for item in snapshot["items"]:
        row, dropped = normalise(item, files, prefix, unreadable)
        period = period_of(item, strict=row is not None)
        counts = dropped_assets.setdefault(period, {})
        for reason in dropped.values():
            counts[reason] = counts.get(reason, 0) + 1
        if row is None:
            dropped_items.setdefault(period, {})[item["id"]] = sorted(set(dropped.values()))
            continue
        by_period.setdefault(period, []).append(row)


    periods = dict(prior.get("periods", {}))
    rebuilt = []
    restyled = []  # rebuilt periods whose partition bytes changed
    for period, rows in sorted(by_period.items()):
        fp = fingerprint(rows, files)
        old = periods.get(period, {})
        path = partition_path(cid, period)
        # Unchanged inputs: keep the published partition. A local copy that
        # differs from the state (a stale or hand-edited file) is rewritten;
        # no local copy (a CI runner) is fine, the bucket has it.
        if not force and old.get("fingerprint") == fp and (
                not path.exists() or sha256_file(path) == old.get("index", {}).get("sha256")):
            # The partition stays; what was left out of it, and whether the
            # publisher still lists the period, can change on their own.
            entry = dict(old, dropped_items=dropped_items.get(period, {}),
                         dropped_assets=dropped_assets.get(period, {}))
            entry.pop("removed_upstream", None)
            periods[period] = entry
            continue
        if cid == EMBEDDINGS:
            for r in rows:
                (key,) = asset_keys(r)
                r["properties"]["table:row_count"] = rows_cache[key]["rows"]
                if TABLE_EXT not in r["stac_extensions"]:
                    r["stac_extensions"].append(TABLE_EXT)
        write_partition(path, rows, cid)
        assets = [a for r in rows for a in r["assets"].values()]
        entry = {
            "fingerprint": fp,
            "items": len(rows),
            "assets": len(assets),
            "assets_with_md5": sum(1 for a in assets if "file:checksum" in a),
            "bytes": sum(a["file:size"] for a in assets),
            "bbox": bbox_of(rows),
            "start_datetime": rows[0]["properties"]["start_datetime"],
            "end_datetime": rows[0]["properties"]["end_datetime"],
            "source_updated": max(str(r["properties"].get("last_updated", "")) for r in rows),
            "dropped_items": dropped_items.get(period, {}),
            "dropped_assets": dropped_assets.get(period, {}),
            "index": {"size": path.stat().st_size, "sha256": sha256_file(path)},
            "synced": now(),
        }
        if cid == EMBEDDINGS:
            entry["embeddings"] = sum(r["properties"]["table:row_count"] for r in rows)
        if cid == MOSAICS:
            entry["items_with_tci"] = sum(1 for r in rows if "TCI" in r["assets"])
            # The overview is rebuilt from the new partition; until then it is stale.
            entry["pending"] = ["overview"] if entry["items_with_tci"] else []
            # The overview is a function of the rows and their files' ETags:
            # unchanged inputs (a forced rewrite) keep it.
            if "overview" in old and old.get("fingerprint") == fp:
                entry["overview"] = old["overview"]
                entry["pending"] = []
        if old.get("index", {}).get("sha256") != entry["index"]["sha256"]:
            restyled.append(period)
        periods[period] = entry
        rebuilt.append(period)
        print(f"{cid} {period}: {len(rows)} items, {len(assets)} assets", flush=True)

    gone = sorted(set(periods) - set(by_period))
    for period in gone:
        # A period the publisher removed stays at its last version.
        periods[period]["removed_upstream"] = True
    newly_gone = sorted(set(gone) - set(prior.get("removed_periods", [])))
    coll = snapshot["collection"]
    state = {
        "collection": cid,
        "upstream_collection": {k: coll.get(k) for k in ("title", "description", "license", "extent")},
        "items_upstream": len(snapshot["items"]),
        "objects_listed": len(files),
        "periods": periods,
        "removed_periods": gone,
        # Periods none of whose items has a public file: not in the catalog.
        "dropped_periods": {p: {"items": len(ids), "assets": dropped_assets.get(p, {})}
                            for p, ids in sorted(dropped_items.items()) if p not in by_period},
    }
    if cid == EMBEDDINGS:
        state["embedding_files"] = rows_cache
    for key in ("footprints", "pending_thumbnail"):
        if key in prior:
            state[key] = prior[key]
    # The footprint tiles cover every period, so any changed partition stales them.
    if restyled or prior.get("pending_footprints"):
        state["pending_footprints"] = True
    # The thumbnail draws the default period's overview (mosaics) or the
    # footprints (embeddings). It is marked stale in the same write that makes
    # it so, and only a successful render clears the mark.
    if cid == MOSAICS and "overview" in periods.get(DEFAULT_PERIOD, {}).get("pending", []) \
            or cid == EMBEDDINGS and state.get("pending_footprints"):
        state["pending_thumbnail"] = True
    write_json(state_path, state)
    # Anything in the state that moved (drop lists, counts, removals) changes
    # the published tree, even when no partition was rewritten.
    return {"collection": cid, "rebuilt": rebuilt, "removed": newly_gone,
            "state_changed": state != prior}


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("collections", nargs="*")
    ap.add_argument("--force", action="store_true", help="rewrite every partition")
    args = ap.parse_args()
    for cid in args.collections or upstream.COLLECTIONS:
        if cid not in upstream.COLLECTIONS:
            ap.error(f"not a mirrored collection: {cid}")
        summary = build(cid, upstream.load(cid), STATE / f"{cid}.json", force=args.force)
        print(json.dumps(summary))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
