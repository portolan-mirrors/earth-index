# Earth Index mirror: git-backed Portolan catalog

The tools and the tracked metadata of a Portolan catalog of Earth Genome's
Earth Index Sentinel-2 temporal mosaics and 2024 yearly embeddings, two of
the collections of <https://stac.earthgenome.org> whose licence is
`CC-BY-4.0` (its other open collections are out of scope).
It is published to Source Cooperative at `s3://portolan-mirrors/earth-index`
and served at <https://data.source.coop/portolan-mirrors/earth-index/catalog.json>.
Tracking issue: [portolan-data#172](https://github.com/portolan-sdi/portolan-data/issues/172).
Contact: nissim@radiant.earth.

Earth Genome's files (about 77 TB of COGs and 8.5 TB of GeoParquet, on
Source Cooperative under `earthgenome/`) are never copied. The index rows
link them in place. The period partitions, the overviews, the footprint
tiles and the metadata are the only bytes this repository publishes.

Use conventional commits.

### Never mirror another collection without review

Only `sentinel2-temporal-mosaics` and `sentinel2-yearly-embeddings` are in
scope. `tools/upstream.py` refuses to sync a collection whose `license` is no
longer `CC-BY-4.0`, and reports (never adds) a newly open collection.

### Edit the generator, not its output

`tools/build_catalog.py` writes every STAC object, `README.md`, `AGENTS.md`
and style under `catalog/`; `tools/make_thumbnail.py` renders the
thumbnails; `tools/icon.py` draws the root icon. Nothing under `catalog/` is
hand-written. The partitions (`index/period=*/items.parquet`), the overviews
(`overviews/*.tif`) and the footprint tiles (`footprints.pmtiles`) are
git-ignored: they are built and published, never committed.

### State

`work/state/<collection>.json` is what the tree is built from: per period, a
fingerprint of its rows and its files' ETags, counts, what was dropped, the
bbox, and the size and sha256 of the partition and overview; per collection,
the footprint tiles (with, for the embeddings, the processing months its
style colours) and the footer facts of every embedding file. `upstream.json`
holds the licences of the API's other collections. All of it is published at
`sync/` in the bucket, and `tools/build_catalog.py --from-published` rebuilds
the tracked tree from it. A period's `pending` list, or a collection's
`pending_footprints` or `pending_thumbnail`, names what a sync still has to
rebuild: rerunning `tools/sync.py` finishes it. Never hand-edit a state file.

### Building from scratch

```bash
python3 -m venv .venv && .venv/bin/pip install -r requirements.txt 'rashid>=0.5.2,<0.6.0'
.venv/bin/python tools/sync.py          # crawl, index, overviews, footprints, thumbnails, tree
.venv/bin/python tests/run_all.py
```

A first run reads every embedding file's Parquet footer (about 18,000) and
about 20,000 TCI overviews per global mosaic period; run it in us-west-2,
where the reads are free. It needs tippecanoe and the GDAL command line tools.

### Publishing

CI publishes: `.github/workflows/sync.yml` (weekly, after a change upstream)
and `.github/workflows/publish.yml` (on every push to main, while that commit
is still the tip), both with the org's OIDC role
(`arn:aws:iam::939788573396:role/source-coop-portolan-mirrors`). No
repository secret is involved. To publish by hand, through data.source.coop
with the `source-coop-proxy` AWS profile (`credential_process = source-coop
creds`); do not export `source-coop creds` into the shell:

```bash
.venv/bin/python tools/publish.py --via-proxy --confirm \
  && .venv/bin/python tools/publish_state.py --via-proxy --confirm
```

`tools/publish.py` runs `tools/preflight.py` first, uploads only changed
files and never deletes. `tools/publish_state.py` refuses a state with a
pending rebuild. This repository does not use `portolan push`.

### Validation

`python3 tests/run_all.py` after a build. `tests/test_doc_queries.py` runs the
documented queries and claim checks (published URLs, or `DOCS_BASE=catalog`
before a publish). Do not run `portolan check` or rashid with data checks on
the upstream files: they would read 85 TB.

### The conformance allow-list

`ACCEPTED` in `tests/test_conformance.py` is empty. Never add an entry
without a matching row in `docs/conformance.md`.
