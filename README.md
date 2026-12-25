# Earth Index Sentinel-2 mosaics and embeddings: Portolan mirror

[Open in data browser](https://browser.portolan-sdi.org/#/external/data.source.coop/portolan-mirrors/earth-index/catalog.json) · [Published catalog](https://data.source.coop/portolan-mirrors/earth-index/catalog.json) · [Report a problem](https://github.com/portolan-mirrors/earth-index/issues) · [Hosting repository](https://source.coop/portolan-mirrors/earth-index)

A git-backed [Portolan](https://www.portolan-sdi.org/) catalog of two of the
openly licensed (CC BY 4.0) collections of [Earth Genome](https://earthgenome.org)'s
[Earth Index STAC API](https://stac.earthgenome.org/):

- `sentinel2-temporal-mosaics`: cloud-free Sentinel-2 L2A median composites
  per MGRS tile, 2018 to 2024 (near-global for 2022 and 2023), 12 bands and a
  true-colour image as COGs in Web Mercator;
- `sentinel2-yearly-embeddings`: 2024 embeddings, 384 float32 values per point
  from the SoftCon (DINOv2 ViT-S/14) model, one GeoParquet file per MGRS tile.

Earth Genome's files stay where they are on Source Cooperative. This mirror
adds a stac-geoparquet index per compositing period (with file sizes, and MD5
checksums where the bucket has them), true-colour overview COGs, footprint
tiles, styles, thumbnails and documentation, including the embedding format
and DuckDB recipes that read one point's vector. The other collections of
the API are listed in the [catalog README](catalog/README.md) with their
licences, and are not mirrored.

Tracking issue: [portolan-data#172](https://github.com/portolan-sdi/portolan-data/issues/172).

## How this mirror stays current

[`sync.yml`](.github/workflows/sync.yml) runs weekly on a GitHub-hosted
runner, with no agent and no repository secret:

1. It downloads the state the published catalog was built from (`sync/` in
   the bucket) and checks the `license` of every collection in the API. A
   mirrored collection whose licence is no longer `CC-BY-4.0` stops the run;
   a newly open collection is reported, never added.
2. It crawls every item of the two collections and lists their prefixes in
   Earth Genome's bucket, anonymously.
3. It fingerprints each compositing period from its items and its files'
   ETags, and rebuilds only the periods whose fingerprint moved: their
   partition, their overview (mosaics), and the collection's footprint tiles
   and thumbnail. A week with no change publishes nothing.
4. It gates the rebuilt tree with the same checks as CI, publishes it through
   the org's OIDC role (`arn:aws:iam::939788573396:role/source-coop-portolan-mirrors`),
   then advances the published state. A separate job commits the regenerated
   metadata to `main`.
5. Every run then compares the publication with `main` and runs the
   documented queries, and opens or closes a "Scheduled sync failed" issue.

[`publish.yml`](.github/workflows/publish.yml) republishes `main` after every
merge, and [`docs-check.yml`](.github/workflows/docs-check.yml) runs the
documented queries against the publication weekly.

## Layout

| Path | What it is |
|---|---|
| `catalog/` | The published tree. Tracked metadata; data files are git-ignored |
| `tools/` | Crawl, index, overview, footprints, thumbnails, generator, sync, publish |
| `tests/` | The gates: links, STAC schemas, rashid, generated tree, sync logic, documented queries |
| `catalog.publish.yaml` | Where it publishes |
| `AGENTS.md` | How to build, publish and maintain it |

Licence of this repository's code: Apache 2.0 ([LICENSE](LICENSE)). The data
are Earth Genome's, under CC BY 4.0.
