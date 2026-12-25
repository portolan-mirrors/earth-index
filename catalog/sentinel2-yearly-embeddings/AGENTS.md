# AGENTS.md: sentinel2-yearly-embeddings

Every claim here is quoted from the publisher or measured from the files. The collection's
`table:columns` describe the index; the README describes the embedding files.

## Layout

- One item, `2024-01-01_2025-01-01/2024-01-01_2025-01-01.json`, whose `index` asset is
  `index/period=2024-01-01_2025-01-01/items.parquet`: stac-geoparquet, one row per embedding file.
- The embedding files stay in Earth Genome's bucket:
  `https://data.source.coop/earthgenome/earthindexembeddings/2024/<MGRS tile>_2024-01-01_2025-01-01.parquet`.
  The file name without `.parquet` is the item `id`.

## Join keys

- Index to files: `assets.embeddings.href`. One file per row.
- To the mosaics: `grid:code`, for example `MGRS-31TDF`, is the same MGRS tile in
  [sentinel2-temporal-mosaics](../sentinel2-temporal-mosaics/AGENTS.md). The embeddings were computed from another collection
  (see `generated_from`), so a mosaic pixel and an embedding describe the same place, not
  necessarily the same composite.
- Inside a file, `id` is unique per point; the publisher does not say how it is built, so do
  not decode it.

## CRS

The points are WGS 84 longitude and latitude (the files' GeoParquet `geo` metadata).
`ST_Distance` on them is in degrees; use `ST_Distance_Sphere` for metres.

## Quirks

- `embedding` is `FLOAT[]`, not `FLOAT[384]`. Cast it before `array_cosine_similarity` or
  `array_inner_product`.
- The vectors are not normalised. Use cosine similarity, or normalise first.
- A file holds a few hundred thousand rows and about 480 MB. Select the columns you need:
  DuckDB then reads only those.
- Vectors from Earth Genome's V7 product (another model) are not comparable with these.
- `proj:epsg` is the string `"4326"` in the index, not an integer.

## Recipes

Footer metadata of one file, including the model and the dimension:

```sql
SELECT decode(value) AS emb
FROM parquet_kv_metadata('https://data.source.coop/earthgenome/earthindexembeddings/2024/31TDF_2024-01-01_2025-01-01.parquet')
WHERE decode(key) = 'emb';
```

Similarity search inside one tile: the five points most like the one nearest central
Barcelona.

```sql
INSTALL spatial; LOAD spatial;
SET enable_progress_bar = false;  -- the scan takes seconds, so keep stdout clean for scripts
WITH tile AS (
    SELECT id, geometry, embedding::FLOAT[384] AS v
    FROM read_parquet('https://data.source.coop/earthgenome/earthindexembeddings/2024/31TDF_2024-01-01_2025-01-01.parquet')
),
query AS (
    SELECT v FROM tile
    ORDER BY ST_Distance(geometry, ST_Point(2.17, 41.387))
    LIMIT 1
)
SELECT tile.id, ST_AsText(tile.geometry) AS point,
       round(array_cosine_similarity(tile.v, query.v), 4) AS similarity
FROM tile, query
ORDER BY similarity DESC
LIMIT 5;
```

From a point anywhere to its vector, in Python: the index finds the file, then the file is read.

```python
import duckdb

lon, lat = 2.3522, 48.8566  # Paris
con = duckdb.connect()
con.sql("INSTALL spatial; LOAD spatial;")
href = con.execute(f"""
    SELECT assets.embeddings.href
    FROM read_parquet('https://data.source.coop/portolan-mirrors/earth-index/sentinel2-yearly-embeddings/index/period=2024-01-01_2025-01-01/items.parquet')
    WHERE ST_Intersects(geometry, ST_Point({lon}, {lat}))
    ORDER BY id LIMIT 1
""").fetchone()[0]
row = con.execute(f"""
    SELECT id, embedding FROM read_parquet('{href}')
    ORDER BY ST_Distance(geometry, ST_Point({lon}, {lat})) LIMIT 1
""").fetchone()
print(href.rsplit("/", 1)[-1], row[0], len(row[1]))
```

Embeddings per UTM zone, from the index alone:

```sql
SELECT "mgrs:utm_zone" AS zone, count(*) AS files, sum("table:row_count") AS embeddings
FROM read_parquet('https://data.source.coop/portolan-mirrors/earth-index/sentinel2-yearly-embeddings/index/period=2024-01-01_2025-01-01/items.parquet')
GROUP BY zone
ORDER BY embeddings DESC
LIMIT 5;
```
