"""Refuse to publish a catalog tree that is not complete and self-consistent.

tools/publish.py calls ``problems()`` before any upload, dry run included:

* the root is this catalog, not the template placeholder, and no
  ``TODO(setup)`` survives anywhere under catalog/;
* no sync state still waits for a rebuild (a pending overview or footprint
  tiles);
* every asset with a relative href names a file, and a local file matches
  the ``file:size`` and ``file:checksum`` its asset declares;
* an asset whose file is not on disk (a CI runner holds only what it rebuilt)
  must already be published at that size: a HEAD request checks it;
* every data file on disk (Parquet, GeoTIFF, PMTiles) is named by an asset,
  so a stale or stray file is never uploaded.

    python tools/preflight.py      # prints the problems, exits 1 if any
"""
from __future__ import annotations

import hashlib
import json
import urllib.error
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
PLACEHOLDER_IDS = {"example-catalog"}
DATA_SUFFIXES = (".parquet", ".tif", ".tiff", ".pmtiles")
STAC_TYPES = {"Catalog", "Collection", "Feature"}


def sha256_multihash(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1 << 20), b""):
            digest.update(chunk)
    return "1220" + digest.hexdigest()


def published_size(url: str) -> int | None:
    """Content-Length of the published object, or None when it is not there."""
    req = urllib.request.Request(url, method="HEAD")
    try:
        with urllib.request.urlopen(req, timeout=60) as resp:
            return int(resp.headers.get("Content-Length", -1))
    except urllib.error.HTTPError as exc:
        if exc.code in (403, 404):
            return None
        raise


def stac_documents(base: Path) -> list[tuple[Path, dict]]:
    out = []
    for path in sorted(base.rglob("*.json")):
        if "styles" in path.relative_to(base).parts:
            continue
        doc = json.loads(path.read_text())
        if isinstance(doc, dict) and doc.get("type") in STAC_TYPES:
            out.append((path, doc))
    return out


def problems(base: Path, state_dir: Path | None = None, public_base: str | None = None,
             check_published: bool = True) -> list[str]:
    out = []
    root_path = base / "catalog.json"
    if not root_path.exists():
        return [f"{root_path} is missing; run tools/build_catalog.py"]
    root = json.loads(root_path.read_text())
    if root.get("id") in PLACEHOLDER_IDS:
        out.append(f"the root catalog is the template placeholder {root['id']!r}")
    for path in sorted(base.rglob("*")):
        if path.is_file() and path.suffix in (".json", ".md") and "TODO(setup)" in path.read_text():
            out.append(f"{path.relative_to(base)} still holds TODO(setup)")
    if state_dir is not None:
        for path in sorted(state_dir.glob("*.json")):
            state = json.loads(path.read_text())
            if state.get("pending_footprints"):
                out.append(f"{path.name}: footprint tiles pending; finish tools/sync.py")
            if state.get("pending_thumbnail"):
                out.append(f"{path.name}: thumbnail pending; finish tools/sync.py")
            for period, entry in sorted(state.get("periods", {}).items()):
                if entry.get("pending"):
                    out.append(f"{path.name} {period}: {entry['pending']} pending; "
                               "finish tools/sync.py")
    named: set[Path] = set()
    for path, doc in stac_documents(base):
        rel_doc = path.relative_to(base)
        for key, asset in (doc.get("assets") or {}).items():
            href = asset.get("href") if isinstance(asset, dict) else None
            if not isinstance(href, str) or not href.strip():
                out.append(f"{rel_doc}: asset {key} has no usable href")
                continue
            if "://" in href:
                continue
            local = (path.parent / href).resolve()
            try:
                rel = local.relative_to(base.resolve())
            except ValueError:
                out.append(f"{rel_doc}: asset {key} points outside the catalog: {href}")
                continue
            named.add(local)
            if local.exists() and not local.is_file():
                out.append(f"{rel_doc}: asset {key} points at a folder: {href}")
                continue
            size = asset.get("file:size")
            if not local.exists():
                if not local.name.endswith(DATA_SUFFIXES):
                    out.append(f"{rel_doc}: asset {key} names {href}, which is missing")
                elif check_published and public_base:
                    got = published_size(f"{public_base}/{rel.as_posix()}")
                    if got is None:
                        out.append(f"{rel_doc}: {href} is neither on disk nor published")
                    elif size is not None and got != size:
                        out.append(f"{rel_doc}: the published {href} is {got} bytes, the "
                                   f"asset declares {size}")
                continue
            if size is not None and local.stat().st_size != size:
                out.append(f"{rel_doc}: {href} is {local.stat().st_size} bytes, the asset "
                           f"declares {size}")
            elif asset.get("file:checksum") and asset["file:checksum"] != sha256_multihash(local):
                out.append(f"{rel_doc}: {href} does not match its file:checksum (stale?)")
    for path in sorted(base.rglob("*")):
        if path.is_file() and path.name.endswith(DATA_SUFFIXES) and path.resolve() not in named:
            out.append(f"{path.relative_to(base)} is on disk but no asset names it; "
                       "delete it or rebuild the tree")
    return out


def main() -> int:
    import sys
    sys.path.insert(0, str(ROOT / "tools"))
    from publish import load_config
    config = load_config()
    found = problems(ROOT / config["publish_dir"], ROOT / "work" / "state",
                     public_base=config["public_base"])
    for p in found:
        print(f"FAIL {p}")
    if not found:
        print("preflight ok")
    return 1 if found else 0


if __name__ == "__main__":
    raise SystemExit(main())
