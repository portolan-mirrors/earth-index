# Earth Index Sentinel-2 L2A temporal mosaics, 2018 to 2024

[Open in data browser](https://browser.portolan-sdi.org/#/external/data.source.coop/portolan-mirrors/earth-index/sentinel2-temporal-mosaics/collection.json) · [Source repository](https://github.com/portolan-mirrors/earth-index) · [Report a problem](https://github.com/portolan-mirrors/earth-index/issues) · [Hosting repository](https://source.coop/portolan-mirrors/earth-index)

An index of Earth Genome's [cloud-free Sentinel-2 composites](https://source.coop/earthgenome/sentinel2-temporal-mosaics) for [Earth Index](https://earthindex.ai): one item per MGRS tile and period, each with 12 surface-reflectance bands and a true-colour image as COGs in Web Mercator. In the words of the [STAC collection](https://stac.earthgenome.org/collections/sentinel2-temporal-mosaics), Sentinel-2 L2A scenes are "masked using the SCL band, then aggregated over a 1 year period. The median non-masked pixel values are then selected". This mirror links 44,312 items (76.27 TB) in place and adds one stac-geoparquet index per period, true-colour overviews and footprint tiles. 2022 and 2023 are near-global; the other periods are regional. Read [AGENTS.md](AGENTS.md) before you query.

![True colour, 2023](thumbnail.png)

## What the data is

Earth Genome builds these composites for [Earth Index](https://earthindex.ai), its search
engine for the Earth's surface. Each item is one [MGRS](https://en.wikipedia.org/wiki/Military_Grid_Reference_System)
tile over one period. The [publisher's README](https://data.source.coop/earthgenome/sentinel2-temporal-mosaics/README.md) says the files are "COG
encoded GeoTiffs in Web Mercator (EPSG:3857)", that "All bands (except B10 as this was generated
from L2A) are available at their original native resolution", and that `generated_from` lists
"the Sentinel L2A assets which contributed". The scenes come from Element 84's
[Earth Search](https://earth-search.aws.element84.com/v1) catalogue of Sentinel-2 L2A.

An item has up to 13 files: the 12 L2A bands `B01` to `B12` and `B8A` (no `B10`), and `TCI`,
an 8-bit true-colour image. The STAC asset type of each is a cloud-optimized GeoTIFF.

| Period | Items | Files | Size | Files with an MD5 | Index |
|---|---:|---:|---:|---:|---|
| 2018 | 805 | 10,465 | 1.31 TB | 1,709 | [items.parquet](https://data.source.coop/portolan-mirrors/earth-index/sentinel2-temporal-mosaics/index/period=2018-01-01_2019-01-01/items.parquet) |
| 2019 | 805 | 10,465 | 1.33 TB | 1,615 | [items.parquet](https://data.source.coop/portolan-mirrors/earth-index/sentinel2-temporal-mosaics/index/period=2019-01-01_2020-01-01/items.parquet) |
| 2020 | 805 | 10,465 | 1.30 TB | 1,655 | [items.parquet](https://data.source.coop/portolan-mirrors/earth-index/sentinel2-temporal-mosaics/index/period=2020-01-01_2021-01-01/items.parquet) |
| 2021 | 805 | 10,465 | 1.31 TB | 1,687 | [items.parquet](https://data.source.coop/portolan-mirrors/earth-index/sentinel2-temporal-mosaics/index/period=2021-01-01_2022-01-01/items.parquet) |
| 2022 | 20,340 | 264,420 | 35.32 TB | 37,072 | [items.parquet](https://data.source.coop/portolan-mirrors/earth-index/sentinel2-temporal-mosaics/index/period=2022-01-01_2023-01-01/items.parquet) |
| 2023 | 20,637 | 268,281 | 35.51 TB | 38,326 | [items.parquet](https://data.source.coop/portolan-mirrors/earth-index/sentinel2-temporal-mosaics/index/period=2023-01-01_2024-01-01/items.parquet) |
| 2024-01-01 to 2024-07-01 | 79 | 1,027 | 126.2 GB | 444 | [items.parquet](https://data.source.coop/portolan-mirrors/earth-index/sentinel2-temporal-mosaics/index/period=2024-01-01_2024-07-01/items.parquet) |
| 2024-03-01 to 2024-06-25 | 10 | 130 | 17.6 GB | 20 | [items.parquet](https://data.source.coop/portolan-mirrors/earth-index/sentinel2-temporal-mosaics/index/period=2024-03-01_2024-06-25/items.parquet) |
| 2024-04-01 to 2024-08-01 | 26 | 338 | 42.2 GB | 52 | [items.parquet](https://data.source.coop/portolan-mirrors/earth-index/sentinel2-temporal-mosaics/index/period=2024-04-01_2024-08-01/items.parquet) |

2022 and 2023 cover most land between about 84 S and 84 N. 2018 to 2021 cover the same part of
northern South America each year, and the three short 2024 windows cover small areas. The
[footprint styles](#styles) show where.

## Quickstart

Find the 2023 tile over central Barcelona, and the URL of its true-colour file:

```sql
INSTALL spatial; LOAD spatial;
SELECT id, good_pxl_pct, assets.TCI.href AS tci, assets.B04."file:size" AS b04_bytes
FROM read_parquet('https://data.source.coop/portolan-mirrors/earth-index/sentinel2-temporal-mosaics/index/period=2023-01-01_2024-01-01/items.parquet')
WHERE ST_Intersects(geometry, ST_Point(2.17, 41.387))
ORDER BY id;
```

Near a tile edge the point can fall in two overlapping MGRS tiles, and the query then returns
both. [AGENTS.md](AGENTS.md) has more recipes: every period at once, reading pixels, and the overview.

## Styles

| Style | What it shows |
|---|---|
| True colour, 2023 (default) | The 2023 overview over a basemap |
| True colour, 2022 | The 2022 overview |
| Share of good pixels, 2023 | Each tile by `good_pxl_pct`, in percent |
| Regional and short periods | Where the periods other than 2022 and 2023 are |

## Licence and attribution

The STAC API gives the licence of this collection as `CC-BY-4.0` ([Creative Commons Attribution
4.0](https://creativecommons.org/licenses/by/4.0/legalcode)), and the publisher's README says it "only requires attribution". Credit
"Earth Index by Earth Genome, CC BY 4.0. Contains modified Copernicus Sentinel data." The mosaics are derived from Copernicus Sentinel-2 data.

## Known limitations

- Most band files were uploaded in parts, so their ETag is not a digest of the bytes. Those
  carry `file:size` only; the column "Files with an MD5" above counts the others.
- What this mirror leaves out, because the files are not public or not there:
  - The whole 2023-01-01 to 2023-06-01 period, 1 item: 1 item with no assets upstream.
  - The whole 2024 period, 1,018 items: 13,162 files not on Source Cooperative.
  - Item `14VPP_2023-01-01_2024-01-01` (2023): no assets upstream.
  - Item `37TFF_2023-01-01_2024-01-01` (2023): no assets upstream.
- `good_pxl_pct` is a share from 0 to 1, not a percentage, despite its name.
  <!-- claim check: SELECT id, good_pxl_pct FROM read_parquet('https://data.source.coop/portolan-mirrors/earth-index/sentinel2-temporal-mosaics/index/period=2023-01-01_2024-01-01/items.parquet') WHERE good_pxl_pct < 0 OR good_pxl_pct > 1 -->
- The publisher's newer imagery (V7, STAC collection `sentinel2-yearly-mosaics-v7`) gives
  `other` as its licence in the STAC API, so it is not included.
- The files are in Web Mercator, so a pixel's ground size shrinks with the cosine of the
  latitude. The tile's UTM zone is in `mgrs:utm_zone` if you need to reproject.
- The publisher's README mentions a [tile cache archive](https://data.source.coop/earthgenome/sentinel2-temporal-mosaics/cache.tar.gz)
  of zoom levels 0 to 8. It is not an asset of the STAC items, and this mirror does not
  index it.

## Provenance

Built by [`tools/`](https://github.com/portolan-mirrors/earth-index/tree/main/tools) from the STAC API
(`https://stac.earthgenome.org/collections/sentinel2-temporal-mosaics/items`) and an anonymous listing of
`s3://us-west-2.opendata.source.coop/earthgenome/sentinel2-temporal-mosaics/`, which gives each file's size and ETag.
A [weekly sync](https://github.com/portolan-mirrors/earth-index/blob/main/.github/workflows/sync.yml) repeats both and rebuilds a period
only when its items or files changed. `updated` on each item is the time of its last rebuild;
`earthindex:source_updated` is the newest `last_updated` the publisher wrote in it.
