"""Read Earth Genome's STAC API and the Source Cooperative listing of its files.

Two collections of https://stac.earthgenome.org are mirrored, two of those
whose ``license`` field is ``CC-BY-4.0``, chosen as this mirror's scope. The
API's other collections (``other``, ``proprietary``, or open but out of
scope) are never read here beyond their ``license``.

For each mirrored collection this module:

- fetches the collection JSON and refuses to go on unless its ``license`` is
  still ``CC-BY-4.0`` (a licence change needs a person, not a sync);
- pages through every item of ``/collections/<id>/items``;
- lists the collection's prefix in the public Source Cooperative bucket
  (``s3://us-west-2.opendata.source.coop/earthgenome/...``, anonymous), which
  gives each asset's size and ETag without reading it.

Every call is anonymous. Reads of the bucket are free: it is a public bucket
in us-west-2.

    python tools/upstream.py crawl sentinel2-yearly-embeddings
"""
from __future__ import annotations

import argparse
import gzip
import json
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
WORK = ROOT / "work"
CACHE = WORK / "upstream"

STAC = "https://stac.earthgenome.org"
LICENCE = "CC-BY-4.0"
BUCKET = "us-west-2.opendata.source.coop"
REGION = "us-west-2"
DATA = "https://data.source.coop/"

# Collection id -> the bucket prefix that holds its files. The STAC hrefs
# name https://data.source.coop/<prefix>...; any other host is not public.
COLLECTIONS = {
    "sentinel2-temporal-mosaics": "earthgenome/sentinel2-temporal-mosaics/",
    "sentinel2-yearly-embeddings": "earthgenome/earthindexembeddings/",
}

# The API answers a 10,000 item page with a 502 or 504 for the mosaics, whose
# items carry long ``generated_from`` lists. 1,000 is reliable.
PAGE = 1000
ATTEMPTS = 6
WORKERS = 16


def get_json(url: str, timeout: int = 300) -> dict:
    """GET ``url`` as JSON, retrying gateway errors and dropped connections."""
    for attempt in range(1, ATTEMPTS + 1):
        try:
            req = urllib.request.Request(url, headers={"Accept": "application/json",
                                                       "User-Agent": "portolan-mirror-sync"})
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                return json.load(resp)
        except urllib.error.HTTPError as exc:
            if exc.code < 500 or attempt == ATTEMPTS:
                raise
            why = exc.code
        except (urllib.error.URLError, TimeoutError, ConnectionError) as exc:
            if attempt == ATTEMPTS:
                raise
            why = type(exc).__name__
        wait = min(60, 2 ** attempt)
        print(f"  retry {url} after {why} ({attempt}/{ATTEMPTS - 1}, {wait}s)",
              file=sys.stderr, flush=True)
        time.sleep(wait)
    raise AssertionError("unreachable")


def collection(cid: str) -> dict:
    """The collection JSON, after checking that its licence is still open."""
    coll = get_json(f"{STAC}/collections/{cid}")
    if coll.get("id") != cid:
        raise SystemExit(f"{cid}: the API returned collection {coll.get('id')!r}")
    if coll.get("license") != LICENCE:
        raise SystemExit(
            f"{cid}: the upstream license is now {coll.get('license')!r}, not {LICENCE}. "
            "Nothing was rebuilt. A person must review the new terms before this "
            "collection is mirrored again.")
    return coll


def items(cid: str) -> list[dict]:
    """Every item of the collection, sorted by id, with no duplicate ids."""
    url = f"{STAC}/collections/{cid}/items?limit={PAGE}"
    out: dict[str, dict] = {}
    pages = 0
    while url:
        page = get_json(url)
        for feature in page.get("features", []):
            if feature.get("collection") != cid:
                raise SystemExit(f"{cid}: item {feature.get('id')!r} names collection "
                                 f"{feature.get('collection')!r}")
            if feature["id"] in out and out[feature["id"]] != feature:
                raise SystemExit(f"{cid}: item {feature['id']} came back twice, changed; "
                                 "the API changed during the crawl, retry later")
            out[feature["id"]] = feature
        pages += 1
        url = next((link["href"] for link in page.get("links", [])
                    if link.get("rel") == "next"), None)
        if pages % 10 == 0:
            print(f"  {cid}: {len(out)} items", file=sys.stderr, flush=True)
    if not out:
        raise SystemExit(f"{cid}: the API returned no items; refusing to continue")
    return [out[k] for k in sorted(out)]


def s3():
    import boto3
    from botocore import UNSIGNED
    from botocore.config import Config
    return boto3.client("s3", region_name=REGION,
                        config=Config(signature_version=UNSIGNED,
                                      retries={"max_attempts": 10, "mode": "standard"}))


def listing(prefix: str, client=None) -> dict[str, dict]:
    """Map each key under ``prefix`` to its size and ETag (quotes stripped)."""
    client = client or s3()
    out = {}
    for page in client.get_paginator("list_objects_v2").paginate(Bucket=BUCKET, Prefix=prefix):
        for obj in page.get("Contents", []):
            out[obj["Key"]] = {"size": obj["Size"], "etag": obj["ETag"].strip('"')}
    if not out:
        raise SystemExit(f"s3://{BUCKET}/{prefix}: the listing is empty; refusing to continue")
    return out


def licences() -> dict[str, str]:
    """Every collection of the STAC API and its ``license`` field."""
    out, url = {}, f"{STAC}/collections"
    while url:
        page = get_json(url)
        for coll in page.get("collections", []):
            out[coll["id"]] = coll.get("license")
        url = next((link["href"] for link in page.get("links", [])
                    if link.get("rel") == "next"), None)
    missing = sorted(set(COLLECTIONS) - set(out))
    if missing:
        raise SystemExit(f"the STAC API no longer lists {', '.join(missing)}")
    return out


def catalog_summary() -> dict:
    """The collections this mirror leaves out, with their licences.

    ``open_unmirrored`` lists the left-out collections whose licence is
    ``CC-BY-4.0``. They are reported, never added: each needs a person's
    review before it is mirrored. ``newly_open`` compares two summaries.
    """
    found = licences()
    others = {cid: lic for cid, lic in found.items() if cid not in COLLECTIONS}
    return {"excluded": others,
            "open_unmirrored": sorted(cid for cid, lic in others.items() if lic == LICENCE)}


def newly_open(old: dict | None, new: dict) -> list[str]:
    """Collections open in ``new`` that were absent or not open in ``old``."""
    old = old or {}
    # "newly_open" was the key's name in the first published summaries.
    before = set(old.get("open_unmirrored", old.get("newly_open", [])))
    return sorted(set(new["open_unmirrored"]) - before)


def write_gz_json(path: Path, value) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    with gzip.open(tmp, "wt") as handle:
        json.dump(value, handle, separators=(",", ":"), sort_keys=True)
    tmp.replace(path)


def read_gz_json(path: Path):
    with gzip.open(path, "rt") as handle:
        return json.load(handle)


def crawl(cid: str, cache: Path = CACHE) -> dict:
    """Fetch the collection, its items and its listing, and cache all three.

    The listing is taken after the items, so an object an item names exists
    in the listing unless the publisher deleted it during the crawl.
    """
    coll = collection(cid)
    feats = items(cid)
    files = listing(COLLECTIONS[cid])
    snapshot = {"collection": coll, "items": feats, "listing": files}
    write_gz_json(cache / f"{cid}.json.gz", snapshot)
    print(f"{cid}: {len(feats)} items, {len(files)} objects", flush=True)
    return snapshot


def load(cid: str, cache: Path = CACHE) -> dict:
    return read_gz_json(cache / f"{cid}.json.gz")


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    c = sub.add_parser("crawl", help="fetch and cache one or every collection")
    c.add_argument("collections", nargs="*", help=f"default: all of {', '.join(COLLECTIONS)}")
    args = ap.parse_args()
    unknown = sorted(set(args.collections) - set(COLLECTIONS))
    if unknown:
        ap.error(f"not a mirrored collection: {', '.join(unknown)}")
    for cid in args.collections or COLLECTIONS:
        crawl(cid)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
