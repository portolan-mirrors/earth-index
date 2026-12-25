#!/usr/bin/env python3
"""The generated tree is complete and matches its generator.

- Every collection has items, and every item (a compositing period) has an
  ``index`` asset: a stac-geoparquet partition at
  ``index/period=<period>/items.parquet`` with the columns stac-geoparquet
  needs. Where the partition is on disk (local runs, or a period CI rebuilt),
  its row count must equal the item's ``table:row_count`` and its ids must
  be unique. A collection without items would need a collection-level data
  asset instead (PORTO-CORE-017); this catalog has none, so that case fails.
- The item links of each collection, the item files and the periods of the
  sync state are the same set.
- Rebuilding from the state rewrites no tracked file: nothing under
  catalog/ was edited by hand.

Run after tools/build_catalog.py (CI builds the tree from the published
state first).
"""
import json
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
CATALOG = ROOT / "catalog"
STATE = ROOT / "work" / "state"
REQUIRED = {"type", "stac_version", "id", "assets", "bbox", "geometry", "collection"}

failures = []


def check(cond: bool, message: str) -> None:
    if not cond:
        failures.append(message)


root = json.loads((CATALOG / "catalog.json").read_text())
children = [link["href"] for link in root["links"] if link["rel"] == "child"]
check(bool(children), "the root catalog has no child collection")
for href in children:
    cpath = (CATALOG / href).resolve()
    cdir = cpath.parent
    coll = json.loads(cpath.read_text())
    cid = coll["id"]
    item_links = sorted((cdir / l["href"]).resolve() for l in coll["links"] if l["rel"] == "item")
    item_files = sorted(p.resolve() for p in cdir.glob("*/*.json") if p.stem == p.parent.name)
    check(bool(item_links), f"{cid}: no items, and no collection-level data asset")
    check(item_links == item_files, f"{cid}: item links {len(item_links)} and item files "
                                    f"{len(item_files)} differ")
    state_path = STATE / f"{cid}.json"
    if not state_path.exists():
        failures.append(f"{cid}: no sync state at {state_path}; build the tree first")
        continue
    periods = sorted(json.loads(state_path.read_text())["periods"])
    check([p.stem for p in item_files] == periods,
          f"{cid}: items {[p.stem for p in item_files]} are not the state's periods {periods}")
    total = 0
    for path in item_files:
        item = json.loads(path.read_text())
        index = item["assets"].get("index")
        if not index:
            failures.append(f"{cid}/{item['id']}: no index asset")
            continue
        expected = f"../index/period={item['id']}/items.parquet"
        check(index["href"] == expected, f"{cid}/{item['id']}: index href {index['href']}")
        check(index.get("type") == "application/vnd.apache.parquet",
              f"{cid}/{item['id']}: index type {index.get('type')}")
        total += index["table:row_count"]
        local = (path.parent / index["href"]).resolve()
        if not local.exists():
            continue  # CI: an unchanged partition is only in the bucket
        import pyarrow.parquet as pq
        table = pq.read_table(local, columns=["id"])
        names = set(pq.read_schema(local).names)
        check(REQUIRED <= names, f"{cid}/{item['id']}: partition lacks {sorted(REQUIRED - names)}")
        check(table.num_rows == index["table:row_count"],
              f"{cid}/{item['id']}: {table.num_rows} rows, the item says "
              f"{index['table:row_count']}")
        ids = table.column("id").to_pylist()
        check(len(set(ids)) == len(ids), f"{cid}/{item['id']}: duplicate ids")
        check(all(i.endswith("_" + item["id"]) for i in ids),
              f"{cid}/{item['id']}: an id is not of this period")
    check(total == coll["table:row_count"],
          f"{cid}: items sum to {total} rows, the collection says {coll['table:row_count']}")

# Idempotence: a rebuild from the same state writes the same tracked bytes.
with tempfile.TemporaryDirectory() as tmp:
    snap = Path(tmp) / "catalog"
    shutil.copytree(CATALOG, snap, ignore=shutil.ignore_patterns("*.parquet", "*.tif", "*.pmtiles"))
    subprocess.run([sys.executable, str(ROOT / "tools" / "build_catalog.py")], check=True)
    for path in sorted(snap.rglob("*")):
        if path.is_file():
            now = CATALOG / path.relative_to(snap)
            check(now.exists() and now.read_bytes() == path.read_bytes(),
                  f"{path.relative_to(snap)} differs from a rebuild; edit the generator")

for f in failures:
    print(f"FAIL {f}")
print("generated tree ok" if not failures else f"{len(failures)} failure(s)")
raise SystemExit(1 if failures else 0)
