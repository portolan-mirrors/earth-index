"""Detect upstream changes and rebuild what changed.

One run:

1. Load the state the published catalog was built from: the bucket's
   ``sync/`` folder with ``--from-published`` (CI), or ``work/state/``.
2. Read the licence of every collection of the STAC API. A mirrored
   collection whose licence is no longer ``CC-BY-4.0`` stops the run before
   anything is rebuilt. A newly open collection is reported, never added.
3. Per mirrored collection: crawl every item (about 45,000 and 18,000, in
   pages of 1,000) and list its prefix in Earth Genome's bucket (about
   580,000 and 18,000 objects). Both are anonymous and cheap.
4. Fingerprint each period from its rows and its files' ETags, and rewrite
   only the partitions whose fingerprint moved (tools/build_index.py).
   Embedding footers are read only for files whose ETag changed.
5. For each rebuilt mosaic period, rebuild its overview. For a collection
   with a rebuilt period, rebuild its footprint tiles and its thumbnail.
6. When anything changed, regenerate the catalog tree.

It writes ``changed=true|false`` to ``$GITHUB_OUTPUT`` and a summary to
``work/sync/summary.json``. It never uploads: tools/publish.py and then
tools/publish_state.py do that.

    python tools/sync.py                    # local state
    python tools/sync.py --from-published   # CI
    python tools/sync.py --force            # rewrite every partition
"""
from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))
import build_catalog  # noqa: E402
import build_footprints  # noqa: E402
import build_index  # noqa: E402
import make_overview  # noqa: E402
import make_thumbnail  # noqa: E402
import upstream  # noqa: E402

STATE = build_index.STATE
SUMMARY = ROOT / "work" / "sync" / "summary.json"


def mark_thumbnail(cid: str, pending: bool) -> None:
    path = STATE / f"{cid}.json"
    state = json.loads(path.read_text())
    if pending:
        state["pending_thumbnail"] = True
    else:
        state.pop("pending_thumbnail", None)
    build_index.write_json(path, state)


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--from-published", action="store_true")
    ap.add_argument("--force", action="store_true", help="rewrite every partition")
    args = ap.parse_args()

    if args.from_published:
        got = build_catalog.download_published(missing_ok=True)
        print(f"published baseline: {got or 'none, every period is new'}", flush=True)

    summary_path = STATE / "upstream.json"
    old_summary = json.loads(summary_path.read_text()) if summary_path.exists() else None
    new_summary = upstream.catalog_summary()
    catalog_changed = new_summary != old_summary
    opened = upstream.newly_open(old_summary, new_summary)
    if opened:
        print(f"newly open upstream collections (not mirrored): {', '.join(opened)}", flush=True)
    if catalog_changed:
        build_index.write_json(summary_path, new_summary)

    results = []
    for cid in build_catalog.COLLECTIONS:
        snapshot = upstream.crawl(cid)
        result = build_index.build(cid, snapshot, STATE / f"{cid}.json", force=args.force)
        state = build_catalog.load_state(cid)
        overviews = []
        if cid == build_index.MOSAICS:
            for period, entry in sorted(state["periods"].items()):
                if "overview" in entry.get("pending", []):
                    info = make_overview.build(period)
                    make_overview.update_state(period, info)
                    overviews.append(period)
        result["overviews"] = overviews
        state = build_catalog.load_state(cid)
        footprints = bool(state.get("pending_footprints") or "footprints" not in state)
        if footprints:
            build_footprints.build(cid)
        result["footprints"] = footprints
        # The thumbnail draws the default period's overview (mosaics) or the
        # footprints (embeddings). Its need is recorded in the state before it
        # is rendered, so a failed render is retried by the next run.
        if (cid == build_index.MOSAICS and build_catalog.DEFAULT_PERIOD in overviews
                or cid == build_index.EMBEDDINGS and footprints):
            mark_thumbnail(cid, True)
        if build_catalog.load_state(cid).get("pending_thumbnail"):
            make_thumbnail.render(cid)
            mark_thumbnail(cid, False)
            result["thumbnail"] = True
        results.append(result)
        print(json.dumps(result), flush=True)

    changed = catalog_changed or any(
        r["rebuilt"] or r["removed"] or r["state_changed"] or r["overviews"] or r["footprints"]
        or r.get("thumbnail") for r in results)
    if changed:
        build_catalog.build()
    SUMMARY.parent.mkdir(parents=True, exist_ok=True)
    SUMMARY.write_text(json.dumps({
        "changed": changed,
        "rebuilt": {r["collection"]: r["rebuilt"] for r in results},
        "removed_periods": {r["collection"]: r["removed"] for r in results},
        "licences_changed": catalog_changed,
        "newly_open_collections": opened,
    }, indent=1) + "\n")
    if os.environ.get("GITHUB_OUTPUT"):
        with open(os.environ["GITHUB_OUTPUT"], "a") as out:
            out.write(f"changed={'true' if changed else 'false'}\n")
            out.write(f"newly_open={' '.join(opened)}\n")
    print(f"changed={changed}", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
