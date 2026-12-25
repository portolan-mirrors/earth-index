# AGENTS.md: sentinel2-temporal-mosaics

Every claim here is quoted from the publisher or measured from the files. The collection's
`table:columns` describe each index column. This guide covers what they do not.

## Layout

- One item per compositing period, `<period>/<period>.json`. Its `index` asset is
  `index/period=<start>_<end>/items.parquet`: stac-geoparquet, one row per upstream item
  (an MGRS tile in that period), sorted by `id`.
- Every period at once: `s3://us-west-2.opendata.source.coop/portolan-mirrors/earth-index/sentinel2-temporal-mosaics/index/period=*/items.parquet` with
  `hive_partitioning = true`, which adds a `period` column. HTTPS URLs do not glob.
- Each mosaic period item also has an `overview` asset, `overviews/<period>.tif`.
- The band files stay in Earth Genome's bucket, `https://data.source.coop/earthgenome/sentinel2-temporal-mosaics/<id>/<band>.tif`.

## Join keys

- `id` is `<MGRS tile>_<start>_<end>`; `grid:code` is `MGRS-<tile>`. The same MGRS tile in
  another period has another `id` and the same `grid:code`.
- The embeddings collection uses the same MGRS tiles. Its `generated_from` points at
  `stac.earthgenome.org/collections/sentinel2-yearly-mosaics/items/<tile>_2024-01-01_2025-01-01`,
  an item of another collection, not this one: join on `grid:code` and treat the match as the
  same place, not the same pixels.

## CRS

- Band files and overviews: EPSG:3857 (Web Mercator), on the GoogleMapsCompatible grid
  (`gdalinfo` of a TCI file shows the tiling scheme `GoogleMapsCompatible` at zoom 14, about
  9.55 m a pixel in projected metres; a few files are coarser). Ground distance per pixel is
  smaller away from the equator.
- Index `geometry` and `bbox`: OGC:CRS84 longitude and latitude.

## Quirks

- `good_pxl_pct` runs from 0 to 1. Multiply by 100 for a percentage. Some periods' partitions
  have no such column (the publisher did not write it): read several periods with
  `union_by_name = true`, and the missing values come back as null.
- `datetime` is null; filter on `start_datetime` and `end_datetime`. `end_datetime` is the first
  day after the period.
- Not every file carries `file:checksum`: only single-part uploads have an MD5 ETag. Compare
  with `file:size`, or hash the file yourself.
- A few items have only some files. Count them with `assets.B01 IS NULL`.
- Neighbouring MGRS tiles overlap at their edges, so a point can fall in two rows of one period.
- `generated_from` lists the L2A scenes that were candidates for the median; how many pixels
  each contributed is not recorded.

## Recipes

Every period at once, from the partitions (DuckDB reads the public bucket anonymously):

```sql
SET s3_region = 'us-west-2';
SELECT period, count(*) AS items, round(avg(good_pxl_pct), 3) AS mean_good
FROM read_parquet('s3://us-west-2.opendata.source.coop/portolan-mirrors/earth-index/sentinel2-temporal-mosaics/index/period=*/items.parquet', hive_partitioning = true,
                  union_by_name = true)
GROUP BY period
ORDER BY period;
```

The history of one MGRS tile across periods:

```sql
SET s3_region = 'us-west-2';
SELECT period, id, good_pxl_pct, len(generated_from) AS scenes
FROM read_parquet('s3://us-west-2.opendata.source.coop/portolan-mirrors/earth-index/sentinel2-temporal-mosaics/index/period=*/items.parquet', hive_partitioning = true,
                  union_by_name = true)
WHERE "grid:code" = 'MGRS-20LKP'
ORDER BY period;
```

Read a 512 x 512 pixel window of red reflectance from a band file, with rasterio:

```python
import duckdb
import rasterio
from rasterio.windows import Window

con = duckdb.connect()
con.sql("INSTALL spatial; LOAD spatial;")
href = con.execute("""
    SELECT assets.B04.href
    FROM read_parquet('https://data.source.coop/portolan-mirrors/earth-index/sentinel2-temporal-mosaics/index/period=2023-01-01_2024-01-01/items.parquet')
    WHERE id = '31TDF_2023-01-01_2024-01-01'
""").fetchone()[0]
with rasterio.Env(GDAL_DISABLE_READDIR_ON_OPEN="EMPTY_DIR"):
    with rasterio.open(href) as src:
        red = src.read(1, window=Window(4096, 4096, 512, 512))
        print(src.crs, src.res, src.nodata, red.dtype, red.shape, int(red.max()))
```

Read the 2023 overview around a point:

```python
import rasterio
from rasterio.windows import from_bounds

url = "https://data.source.coop/portolan-mirrors/earth-index/sentinel2-temporal-mosaics/overviews/2023-01-01_2024-01-01.tif"
with rasterio.open(url) as src:
    window = from_bounds(200000, 4900000, 300000, 5150000, src.transform)
    rgba = src.read(window=window)
    print(src.crs, rgba.shape, int((rgba[3] == 255).sum()), "pixels with data")
```

## Related

[sentinel2-yearly-embeddings](../sentinel2-yearly-embeddings/AGENTS.md) holds Earth Genome's 2024 embeddings on the same MGRS
tiles.
