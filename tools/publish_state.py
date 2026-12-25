#!/usr/bin/env python3
"""Upload the sync state the published catalog was built from.

Writes ``work/state/<collection>.json`` for each mirrored collection, then
``work/state/upstream.json`` (the licences of the API's other collections),
to ``<write_prefix>/sync/``. tools/sync.py compares the next crawl with them,
and tools/build_catalog.py --from-published rebuilds the tree from them.

Run it only after tools/publish.py --confirm succeeded: the state must never
get ahead of the published catalog, or the next sync would see no change and
skip a republish.

    python tools/publish_state.py [--via-proxy] --confirm
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import publish  # noqa: E402

STATE = Path(__file__).resolve().parent.parent / "work" / "state"
COLLECTIONS = ("sentinel2-temporal-mosaics", "sentinel2-yearly-embeddings")


def state_files(state_dir: Path = STATE) -> list[Path]:
    """The states to upload, in order. Raises SystemExit if one is unfit."""
    files = []
    for cid in COLLECTIONS:
        path = state_dir / f"{cid}.json"
        if not path.exists():
            sys.exit(f"missing {path}; run tools/sync.py first")
        state = json.loads(path.read_text())
        if state.get("collection") != cid:
            sys.exit(f"{path.name} describes {state.get('collection')!r}, not {cid!r}")
        if not state.get("periods"):
            sys.exit(f"{path.name} has no period")
        if state.get("pending_footprints") or state.get("pending_thumbnail") or any(
                p.get("pending") for p in state["periods"].values()):
            sys.exit(f"{path.name} still waits for a rebuild; finish tools/sync.py first")
        files.append(path)
    summary = state_dir / "upstream.json"
    if not summary.exists():
        sys.exit(f"missing {summary}; run tools/sync.py first")
    return files + [summary]


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--confirm", action="store_true", help="actually upload")
    parser.add_argument("--via-proxy", action="store_true",
                        help="write through data.source.coop (see publish.py)")
    args = parser.parse_args()
    config = publish.load_config()
    if args.via_proxy:
        config = publish.via_proxy(config)
    bucket, prefix = publish.split_s3_uri(config["write_prefix"])
    files = state_files()
    for path in files:
        print(f"  {'upload' if args.confirm else 'would upload'}  "
              f"s3://{bucket}/{prefix}/sync/{path.name}")
    if not args.confirm:
        print("dry run. re-run with --confirm to upload.")
        return 0
    client = publish.s3_client(publish.aws_session(config), config)
    for path in files:
        client.upload_file(str(path), bucket, f"{prefix}/sync/{path.name}",
                           ExtraArgs={"ContentType": "application/json"})
    print(f"uploaded {len(files)} state file(s)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
