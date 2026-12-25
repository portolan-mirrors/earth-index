# AGENTS.md: Earth Index mirror

Every claim here is quoted from the publisher or measured from the files.

## What this catalog holds

Two collections, each indexed by compositing period:

- [sentinel2-temporal-mosaics](sentinel2-temporal-mosaics/AGENTS.md): per MGRS tile and period, 12 Sentinel-2 L2A bands and a
  true-colour image, COGs in EPSG:3857.
- [sentinel2-yearly-embeddings](sentinel2-yearly-embeddings/AGENTS.md): per MGRS tile, a GeoParquet file of 384-value
  embeddings at points, for 2024.

Root: `https://data.source.coop/portolan-mirrors/earth-index/catalog.json`.

## How to read it

The indexes are stac-geoparquet. Read one period over HTTPS, or every period with an `s3://`
glob and `hive_partitioning = true`:

```sql
SET s3_region = 'us-west-2';
SELECT period, count(*) AS rows
FROM read_parquet('s3://us-west-2.opendata.source.coop/portolan-mirrors/earth-index/*/index/period=*/items.parquet', hive_partitioning = true, union_by_name = true)
GROUP BY period
ORDER BY period;
```

Each row's `assets` struct holds the hrefs of Earth Genome's files on `data.source.coop`. The
files are public and need no credentials.

## Join keys

`grid:code` (`MGRS-<tile>`) is the same MGRS tile in both collections. `id` is
`<tile>_<start>_<end>` in both, but the embeddings come from another upstream collection, so
the ids of the two do not match one to one.

## Quirks

- `datetime` is null everywhere; use `start_datetime` and `end_datetime`.
- `file:checksum` is present only for files uploaded in one part.
- The band files are in Web Mercator; the index geometries and the embedding points are
  longitude and latitude.
