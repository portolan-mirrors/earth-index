# Earth Index Sentinel-2 mosaics and embeddings (Earth Genome)

[Open in data browser](https://browser.portolan-sdi.org/#/external/data.source.coop/portolan-mirrors/earth-index/catalog.json) · [Source repository](https://github.com/portolan-mirrors/earth-index) · [Report a problem](https://github.com/portolan-mirrors/earth-index/issues) · [Hosting repository](https://source.coop/portolan-mirrors/earth-index)

A [Portolan](https://www.portolan-sdi.org/) catalog of the openly licensed part of
[Earth Index](https://earthindex.ai), the search engine for the Earth's surface that
[Earth Genome](https://earthgenome.org) builds from Sentinel-2. Earth Genome publishes the
files on [Source Cooperative](https://source.coop/earthgenome) and describes them in a
[STAC API](https://stac.earthgenome.org/). This catalog links those files where they are and adds what the
API does not have: an index per period as stac-geoparquet you can query with DuckDB, file sizes
and (where the bucket has them) checksums, overviews, footprint maps and documentation. Read
[AGENTS.md](AGENTS.md) before you query.

| Collection | Upstream items indexed | Docs |
|---|---:|---|
| [Earth Index Sentinel-2 L2A temporal mosaics, 2018 to 2024](https://browser.portolan-sdi.org/#/external/data.source.coop/portolan-mirrors/earth-index/sentinel2-temporal-mosaics/collection.json) | 44,312 | [README](sentinel2-temporal-mosaics/README.md) · [AGENTS.md](sentinel2-temporal-mosaics/AGENTS.md) |
| [Earth Index Sentinel-2 yearly embeddings, 2024 (SoftCon)](https://browser.portolan-sdi.org/#/external/data.source.coop/portolan-mirrors/earth-index/sentinel2-yearly-embeddings/collection.json) | 17,717 | [README](sentinel2-yearly-embeddings/README.md) · [AGENTS.md](sentinel2-yearly-embeddings/AGENTS.md) |

## What is not here, and why

The STAC API has 20 collections. This catalog holds two of
them. These 12 are not openly licensed: their `license` field is not `CC-BY-4.0`, so
they are not mirrored.

| Upstream collection | `license` in the STAC API |
|---|---|
| `africaminingwatch-sentinel2-yearly-mosaics` | `other` |
| `amw-sentinel2-quarterly-mosaics` | `other` |
| `amw-sentinel2-semiannual-mosaics` | `other` |
| `amw-sentinel2-yearly-mosaics` | `other` |
| `sentinel2-monthly-mosaics-v4` | `other` |
| `sentinel2-monthly-mosaics-v7` | `other` |
| `sentinel2-quarterly-mosaics-v4` | `other` |
| `sentinel2-yearly-mosaics` | `proprietary` |
| `sentinel2-yearly-mosaics-v3` | `other` |
| `sentinel2-yearly-mosaics-v4` | `other` |
| `sentinel2-yearly-mosaics-v6` | `other` |
| `sentinel2-yearly-mosaics-v7` | `other` |

6 more collections give `CC-BY-4.0`: `ssl4eo_monthly_embeddings`, `ssl4eo_monthly_embeddings_v7`, `ssl4eo_quarterly_embeddings`, `ssl4eo_quarterly_embeddings_v7`, `ssl4eo_yearly_embeddings`, `ssl4eo_yearly_embeddings_v7`. They are open, but outside the
scope of this mirror ([portolan-data#172](https://github.com/portolan-sdi/portolan-data/issues/172)),
which covers the two collections above; they are not included.

Two of Earth Genome's Source Cooperative READMEs say CC BY 4.0 for imagery the API marks
otherwise: [`earthindeximagery`](https://data.source.coop/earthgenome/earthindeximagery/README.md),
which holds "calendar-year mosaics for 2022, 2023, 2024 and 2025", and
[`earthindeximagery-v7`](https://data.source.coop/earthgenome/earthindeximagery-v7/README.md),
whose README names the STAC collection `sentinel2-yearly-mosaics-v7` (`other` above). This
catalog follows the API until the publisher resolves it.

## Licence

Both collections are [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/legalcode). Credit "Earth Index by Earth Genome, CC BY 4.0. Contains modified Copernicus Sentinel data."

## How this mirror stays current

A [weekly workflow](https://github.com/portolan-mirrors/earth-index/blob/main/.github/workflows/sync.yml) crawls the STAC API, lists
Earth Genome's bucket, and rebuilds a period only when its items or files changed. It stops if
a collection's licence is no longer `CC-BY-4.0`. Contact: [nissim@radiant.earth](mailto:nissim@radiant.earth).
