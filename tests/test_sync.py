#!/usr/bin/env python3
"""Offline tests of the sync's decisions: what is dropped, what is checksummed,
when a period counts as changed, and when the run must stop.

No network: the STAC API and the bucket listing are replaced by fixtures.

Run: python3 tests/test_sync.py
"""
import json
import sys
import tempfile
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))
import build_index  # noqa: E402
import preflight  # noqa: E402
import upstream  # noqa: E402

errors: list[str] = []


def check(cond: bool, message: str) -> None:
    if not cond:
        errors.append(message)


PREFIX = upstream.COLLECTIONS[build_index.MOSAICS]


def item(tile: str, period: str, bands: dict, **props) -> dict:
    start, end = period.split("_")
    return {
        "type": "Feature", "stac_version": "1.0.0", "id": f"{tile}_{period}",
        "collection": build_index.MOSAICS,
        "bbox": [0, 0, 1, 1],
        "geometry": {"type": "Polygon",
                     "coordinates": [[[0, 0, 0], [1, 0, 0], [1, 1, 0], [0, 0, 0]]]},
        "properties": {"start_datetime": f"{start}T00:00:00Z", "end_datetime": f"{end}T00:00:00Z",
                       "last_updated": "2024-07-01", **props},
        "assets": {k: {"href": h, "type": "image/tiff"} for k, h in bands.items()},
        "links": [],
    }


P = "2023-01-01_2024-01-01"
HREF = upstream.DATA + PREFIX + "31TDF_" + P + "/{}.tif"
files = {
    PREFIX + f"31TDF_{P}/B01.tif": {"size": 10, "etag": "0123456789abcdef0123456789abcdef"},
    PREFIX + f"31TDF_{P}/B04.tif": {"size": 20, "etag": "0123456789abcdef0123456789abcdef-3"},
}

# --- normalise: checksums, drops, z, datetime -----------------------------
row, dropped = build_index.normalise(item("31TDF", P, {
    "B01": HREF.format("B01"), "B04": HREF.format("B04"), "B05": HREF.format("B05"),
    "TCI": "https://ei-imagery.s3.us-east-2.amazonaws.com/x/TCI.tif"}), files, PREFIX)
check(row is not None, "an item with public files was dropped")
check(row["assets"]["B01"]["file:checksum"] == "d50110" + "0123456789abcdef0123456789abcdef",
      "a single-part ETag did not become an MD5 multihash")
check("file:checksum" not in row["assets"]["B04"], "a multipart ETag became a checksum")
check(row["assets"]["B04"]["file:size"] == 20, "file:size is not the listed size")
check(dropped == {"B05": "missing from the Source Cooperative listing",
                  "TCI": "not on Source Cooperative"}, f"wrong drop reasons: {dropped}")
check(row["geometry"]["coordinates"][0][0] == [0, 0], "z = 0 was not dropped")
check(row["properties"]["datetime"] is None, "a missing datetime was not set to null")
check(build_index.FILE_EXT in row["stac_extensions"], "the file extension is not declared")

none, why = build_index.normalise(item("31TDF", P, {"TCI": "https://elsewhere/x.tif"}), files, PREFIX)
check(none is None and why == {"TCI": "not on Source Cooperative"}, "an all-private item was kept")

unreadable = frozenset({PREFIX + f"31TDF_{P}/B01.tif"})
row2, dropped2 = build_index.normalise(item("31TDF", P, {"B01": HREF.format("B01")}), files,
                                       PREFIX, unreadable)
check(row2 is None and dropped2 == {"B01": "not a readable Parquet file"},
      "an unreadable file was kept")

try:
    build_index.flat_coords([[0, 0, 5]])
    errors.append("a non-zero z was accepted")
except SystemExit:
    pass

check(build_index.md5_multihash("ABCDEF0123456789ABCDEF0123456789") ==
      "d50110abcdef0123456789abcdef0123456789", "the multihash is not lower-case hex")
check(build_index.md5_multihash("abc-2") is None, "a multipart ETag made a multihash")

# --- period ids -------------------------------------------------------------
bad = item("34MBC", "2023-01-01_2024-01-01", {})
bad["properties"]["end_datetime"] = "2023-06-01T00:00:00Z"
try:
    build_index.period_of(bad)
    errors.append("an id that disagrees with its interval was accepted")
except SystemExit:
    pass
check(build_index.period_of(bad, strict=False) == "2023-01-01_2023-06-01", "lenient period")

# --- fingerprints move with the ETag, not with order ------------------------
r = build_index.normalise(item("31TDF", P, {"B01": HREF.format("B01")}), files, PREFIX)[0]
fp = build_index.fingerprint([r], files)
moved = dict(files)
moved[PREFIX + f"31TDF_{P}/B01.tif"] = {"size": 10, "etag": "f" * 32}
check(build_index.fingerprint([r], moved) != fp, "a changed ETag kept the fingerprint")
check(build_index.fingerprint([r], dict(reversed(list(files.items())))) == fp,
      "listing order changed the fingerprint")

# --- build: unchanged inputs rebuild nothing, changed ones do ---------------
with tempfile.TemporaryDirectory() as tmp:
    tmp = Path(tmp)
    snap = {"collection": {"id": build_index.MOSAICS, "license": "CC-BY-4.0"},
            "items": [item("31TDF", P, {"B01": HREF.format("B01")}, good_pxl_pct=0.9)],
            "listing": files}
    with mock.patch.object(build_index, "CATALOG", tmp / "catalog"):
        state = tmp / "state.json"
        first = build_index.build(build_index.MOSAICS, snap, state)
        check(first["rebuilt"] == [P], f"the first build rebuilt {first['rebuilt']}")
        s = json.loads(state.read_text())
        check(s["periods"][P]["pending"] == [], "an overview is pending for a period without TCI")
        check(s["periods"][P]["assets_with_md5"] == 1, "md5 count")
        again = build_index.build(build_index.MOSAICS, snap, state)
        check(again["rebuilt"] == [], f"an unchanged snapshot rebuilt {again['rebuilt']}")
        # A runner without the partition (CI) must not rebuild it either.
        build_index.partition_path(build_index.MOSAICS, P).unlink()
        ci = build_index.build(build_index.MOSAICS, snap, state)
        check(ci["rebuilt"] == [], "a missing local partition with unchanged inputs was rebuilt")
        snap["listing"] = moved
        third = build_index.build(build_index.MOSAICS, snap, state)
        check(third["rebuilt"] == [P], "a changed ETag did not rebuild its period")
        quiet = build_index.build(build_index.MOSAICS, snap, state)
        check(not quiet["state_changed"], "an unchanged build reported a changed state")
        # An item with no public file changes only the drop list: the
        # partition stays, the state (and so the docs) move.
        hidden = item("44XYZ", P, {"B01": "https://elsewhere/x.tif"})
        snap["items"] = snap["items"] + [hidden]
        drop = build_index.build(build_index.MOSAICS, snap, state)
        s = json.loads(state.read_text())
        check(drop["rebuilt"] == [] and drop["state_changed"],
              "a new dropped item did not change the state")
        check(f"44XYZ_{P}" in s["periods"][P]["dropped_items"], "the drop list was not refreshed")
        # A forced rewrite with unchanged inputs keeps the overview.
        s["periods"][P]["overview"] = {"size": 1}
        build_index.write_json(state, s)
        forced = build_index.build(build_index.MOSAICS, snap, state, force=True)
        s = json.loads(state.read_text())
        check(forced["rebuilt"] == [P] and s["periods"][P].get("overview") == {"size": 1}
              and s["periods"][P]["pending"] == [], "a forced rewrite dropped the overview")
        snap["items"] = []
        gone = build_index.build(build_index.MOSAICS, snap, state)
        s = json.loads(state.read_text())
        check(s["removed_periods"] == [P] and s["periods"][P].get("removed_upstream"),
              "a period the publisher removed was not kept and marked")
        check(gone["removed"] == [P], "a new removal was not reported")
        still = build_index.build(build_index.MOSAICS, snap, state)
        check(still["removed"] == [] and not still["state_changed"],
              "a removal already published was reported again")
        snap["items"] = [item("31TDF", P, {"B01": HREF.format("B01")}, good_pxl_pct=0.9)]
        back = build_index.build(build_index.MOSAICS, snap, state)
        s = json.loads(state.read_text())
        check(back["rebuilt"] == [] and back["state_changed"]
              and "removed_upstream" not in s["periods"][P] and s["removed_periods"] == [],
              "a period that came back stayed marked as removed")
        # The footprint info, with the processing months, survives a build.
        s["footprints"] = {"size": 1, "processing_months": ["2025-03"]}
        build_index.write_json(state, s)
        build_index.build(build_index.MOSAICS, snap, state)
        s = json.loads(state.read_text())
        check(s["footprints"].get("processing_months") == ["2025-03"],
              "a build dropped the footprint info")

# --- a stale default overview marks the thumbnail stale in the same write ----
with tempfile.TemporaryDirectory() as tmp:
    tmp = Path(tmp)
    D = build_index.DEFAULT_PERIOD
    tci = upstream.DATA + PREFIX + f"31TDF_{D}/TCI.tif"
    listing = {PREFIX + f"31TDF_{D}/TCI.tif": {"size": 7, "etag": "b" * 32}}
    snap = {"collection": {"id": build_index.MOSAICS, "license": "CC-BY-4.0"},
            "items": [item("31TDF", D, {"TCI": tci})], "listing": listing}
    with mock.patch.object(build_index, "CATALOG", tmp / "catalog"):
        state = tmp / "state.json"
        build_index.build(build_index.MOSAICS, snap, state)
        s = json.loads(state.read_text())
        check(s["periods"][D]["pending"] == ["overview"] and s.get("pending_thumbnail"),
              "a pending default overview did not mark the thumbnail")
        # A render while the overview is pending would draw the old one.
        import make_thumbnail  # noqa: E402
        with mock.patch.object(build_index, "STATE", tmp):
            (tmp / f"{build_index.MOSAICS}.json").write_text(state.read_text())
            try:
                make_thumbnail.render(build_index.MOSAICS)
                errors.append("a thumbnail was rendered over a pending overview")
            except SystemExit as exc:
                check("make_overview" in str(exc), f"unclear refusal: {exc}")
            check(json.loads((tmp / f"{build_index.MOSAICS}.json").read_text())
                  .get("pending_thumbnail"), "a refused render cleared the mark")
        s.pop("pending_thumbnail")
        s["periods"][D]["overview"] = {"size": 1}
        s["periods"][D]["pending"] = []
        build_index.write_json(state, s)
        build_index.build(build_index.MOSAICS, snap, state, force=True)
        s = json.loads(state.read_text())
        check(not s.get("pending_thumbnail"), "a forced rewrite with a kept overview marked it")

# --- every mosaic partition has one Parquet schema ---------------------------
with tempfile.TemporaryDirectory() as tmp:
    import pyarrow.parquet as pq
    tmp = Path(tmp)
    with_md5 = dict(files)
    snap = {"collection": {"id": build_index.MOSAICS, "license": "CC-BY-4.0"},
            "items": [item("31TDF", P, {"B01": HREF.format("B01")}, good_pxl_pct=0.9),
                      item("31TDG", "2019-01-01_2020-01-01",
                           {"B04": HREF.replace(P, "2019-01-01_2020-01-01").format("B04")
                            .replace("31TDF", "31TDG")})],
            "listing": with_md5}
    with_md5[PREFIX + "31TDG_2019-01-01_2020-01-01/B04.tif"] = {"size": 5, "etag": "a-2"}
    with mock.patch.object(build_index, "CATALOG", tmp / "catalog"):
        build_index.build(build_index.MOSAICS, snap, tmp / "state.json")
        paths = sorted((tmp / "catalog").rglob("items.parquet"))
        schemas = {str(pq.read_schema(p).remove_metadata()) for p in paths}
        check(len(paths) == 2 and len(schemas) == 1, "mosaic partitions differ in schema")
        check(all(b"geo" in pq.read_metadata(p).metadata for p in paths),
              "a mosaic partition lost its GeoParquet metadata")

# --- the licence guard -------------------------------------------------------
with mock.patch.object(upstream, "get_json", return_value={"id": "x", "license": "proprietary"}):
    try:
        upstream.collection("x")
        errors.append("a proprietary collection was accepted")
    except SystemExit as exc:
        check("license" in str(exc), "the refusal does not name the licence")
with mock.patch.object(upstream, "get_json", return_value={
        "collections": [{"id": c, "license": "CC-BY-4.0"} for c in upstream.COLLECTIONS]
        + [{"id": "other-one", "license": "other"}, {"id": "new-open", "license": "CC-BY-4.0"}],
        "links": []}):
    summary = upstream.catalog_summary()
    check(summary["excluded"] == {"other-one": "other", "new-open": "CC-BY-4.0"}, "excluded")
    check(summary["open_unmirrored"] == ["new-open"], "an open collection was not listed")
    check(upstream.newly_open(None, summary) == ["new-open"], "first run: open not reported")
    check(upstream.newly_open(summary, summary) == [], "a known open collection was reported")
    check(upstream.newly_open({"open_unmirrored": []}, summary) == ["new-open"],
          "a collection that became open was not reported")

# --- a second embeddings period stops the generator for review ---------------
import build_catalog  # noqa: E402

two = {"collection": build_index.EMBEDDINGS, "footprints": {"size": 1},
       "periods": {"2024-01-01_2025-01-01": {}, "2025-01-01_2026-01-01": {}}}
with mock.patch.object(build_catalog, "load_state",
                       side_effect=lambda cid: two if cid == build_index.EMBEDDINGS
                       else {"collection": cid, "footprints": {"size": 1}, "periods": {}}), \
        mock.patch.object(build_catalog, "load_upstream_catalog", return_value={}), \
        mock.patch.object(build_catalog, "write_json") as wrote:
    try:
        build_catalog.build()
        errors.append("two embeddings periods were accepted")
    except SystemExit as exc:
        check("exactly one" in str(exc), f"unclear refusal: {exc}")
    check(not any(build_index.EMBEDDINGS in str(c.args[0]) for c in wrote.call_args_list),
          "the generator wrote embeddings files before refusing")

# --- preflight ---------------------------------------------------------------
with tempfile.TemporaryDirectory() as tmp:
    base = Path(tmp) / "catalog"
    (base / "c").mkdir(parents=True)
    (base / "catalog.json").write_text(json.dumps({"type": "Catalog", "id": "earth-index",
                                                   "links": []}))
    (base / "c" / "a.parquet").write_bytes(b"abc")
    (base / "c" / "stray.tif").write_bytes(b"x")
    (base / "c" / "collection.json").write_text(json.dumps({
        "type": "Collection", "id": "c", "assets": {
            "a": {"href": "./a.parquet", "file:size": 3,
                  "file:checksum": preflight.sha256_multihash(base / "c" / "a.parquet")},
            "b": {"href": "./b.parquet", "file:size": 7},
            "bad": {"href": "./a.parquet", "file:size": 4}}}))
    with mock.patch.object(preflight, "published_size", return_value=7):
        found = preflight.problems(base, public_base="https://example.invalid")
    check(any("stray.tif" in p for p in found), "a stray data file was not refused")
    check(any("declares 4" in p for p in found), "a size mismatch was not refused")
    check(not any("b.parquet" in p for p in found), "a published, absent file was refused")
    with mock.patch.object(preflight, "published_size", return_value=None):
        found = preflight.problems(base, public_base="https://example.invalid")
    check(any("neither on disk nor published" in p for p in found),
          "an absent, unpublished file was accepted")

for e in errors:
    print(f"FAIL {e}")
print("sync tests ok" if not errors else f"{len(errors)} failure(s)")
raise SystemExit(1 if errors else 0)
