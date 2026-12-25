# Earth Index Sentinel-2 yearly embeddings, 2024 (SoftCon)

[Open in data browser](https://browser.portolan-sdi.org/#/external/data.source.coop/portolan-mirrors/earth-index/sentinel2-yearly-embeddings/collection.json) · [Source repository](https://github.com/portolan-mirrors/earth-index) · [Report a problem](https://github.com/portolan-mirrors/earth-index/issues) · [Hosting repository](https://source.coop/portolan-mirrors/earth-index)

An index of Earth Genome's [Earth Index embeddings](https://source.coop/earthgenome/earthindexembeddings) for 2024: one GeoParquet file per MGRS tile, 4,147,690,763 embeddings in all, each a 384-dimension float32 vector from the [SoftCon](https://github.com/zhu-xlab/softcon) DINOv2 ViT-S/14 model at a point. This mirror links 17,717 files (8.46 TB) in place and adds a stac-geoparquet index, with the row count of every file, and footprint tiles. The publisher has since released a [V7 generation](https://source.coop/earthgenome/earthindex-embeddings-v7) with another model, whose vectors are not comparable. Read [AGENTS.md](AGENTS.md) before you query.

![Embeddings per tile](thumbnail.png)

## What the data is

An embedding is a vector that a neural network computes for a small patch of an image. Patches
that look alike get vectors that are close together, so the vectors support "find more places
like this one" searches and small classifiers without running a model. Earth Genome computed
these for [Earth Index](https://earthindex.ai) from yearly Sentinel-2 composites, one file per
MGRS tile, named "according to their original UTM grid number, concatenated with the start
and end dates" ([publisher's README](https://data.source.coop/earthgenome/earthindexembeddings/README.md)).

| Period | Files | Embeddings | Size | Index |
|---|---:|---:|---:|---|
| 2024 | 17,717 | 4,147,690,763 | 8.46 TB | [items.parquet](https://data.source.coop/portolan-mirrors/earth-index/sentinel2-yearly-embeddings/index/period=2024-01-01_2025-01-01/items.parquet) |

## The embedding format

Each file is GeoParquet with three columns (from the publisher's README and the files' own
schema):

| Column | Parquet type | Meaning |
|---|---|---|
| `id` | uint64 | An identifier of the point. The publisher does not say how it is built. |
| `embedding` | list of float32 | The vector, 384 values |
| `geometry` | WKB point, WGS 84 | The point the vector describes |

Every file's footer carries the publisher's `emb` metadata, and this mirror read all of them
(the files it could not read are listed under [Known limitations](#known-limitations)):
<!-- claim check: SELECT id FROM read_parquet('https://data.source.coop/portolan-mirrors/earth-index/sentinel2-yearly-embeddings/index/period=2024-01-01_2025-01-01/items.parquet') WHERE "table:row_count" IS NULL OR "table:row_count" < 1 -->

- **Model**: `dinov2_vits14_softcon`, "SoftCon", family DinoV2, "Multi-label Guided Soft
  Contrastive Learning for Efficient Earth Observation Pretraining" ([source](https://github.com/zhu-xlab/softcon)).
  The footer adds: "The class token is extracted from the last layer of the transformer model."
- **Dimensions**: 384 (`"dim": 384`).
- **Data type**: float32. The Arrow schema in every footer is `fixed_size_list<float>[384]`,
  which pyarrow reads as is; DuckDB reads the Parquet list as `FLOAT[]`, so cast it to
  `FLOAT[384]` for its array functions.
- **Quantization**: none (`"quantization": "None"`). Values are raw model outputs, not unit
  vectors: normalise before a dot product, or use cosine similarity.
- **Source imagery**: the footer names "Sentinel2 Temporal Mosaics"; each STAC item's
  `generated_from` names an item of the `sentinel2-yearly-mosaics` collection (see
  [Known limitations](#known-limitations)).

The publisher does not document the patch size, the stride, the band order or the scaling fed
to the model for this product.

## Read the vector for one point

The embedding nearest central Barcelona, from tile `31TDF`:

```sql
INSTALL spatial; LOAD spatial;
SELECT id, ST_AsText(geometry) AS point, len(embedding) AS dims, embedding[1:4] AS first_values
FROM read_parquet('https://data.source.coop/earthgenome/earthindexembeddings/2024/31TDF_2024-01-01_2025-01-01.parquet')
ORDER BY ST_Distance(geometry, ST_Point(2.17, 41.387))
LIMIT 1;
```

DuckDB reads only the columns it needs, so this takes seconds on a file of
477 MB on average. To find the
file for any other point, query the index:

```sql
INSTALL spatial; LOAD spatial;
SELECT id, assets.embeddings.href AS file, "table:row_count" AS embeddings
FROM read_parquet('https://data.source.coop/portolan-mirrors/earth-index/sentinel2-yearly-embeddings/index/period=2024-01-01_2025-01-01/items.parquet')
WHERE ST_Intersects(geometry, ST_Point(-122.42, 37.77));
```

[AGENTS.md](AGENTS.md) shows a similarity search and how to read the footer metadata.

## Styles

| Style | What it shows |
|---|---|
| Embeddings per tile (default) | Each tile by its number of embeddings |
| Month of processing | Each tile by the month of the publisher's `last_updated` |

## Licence and attribution

The STAC API gives the licence of this collection as `CC-BY-4.0` ([Creative Commons Attribution
4.0](https://creativecommons.org/licenses/by/4.0/legalcode)), and so does every file's footer (`"license": "CC-BY-4.0"`). Credit
"Earth Index by Earth Genome, CC BY 4.0. Contains modified Copernicus Sentinel data."

## Known limitations

- The publisher marks this product deprecated: "This product is no longer updated. The latest
  generation is Earth Index Embeddings V7". It also warns that V7 "uses a different model ...
  so vectors from the two products are not comparable and must not be mixed in one index or
  similarity search". The STAC API's `ssl4eo_yearly_embeddings_v7` (also `CC-BY-4.0`) names
  the model the V7 README gives, "SSL4EO-S12 DINO ViT-S/16", not this product's SoftCon, and
  keeps its files in another bucket (`s3://ei-ssl4eo-embeddings`). It is outside the scope of
  this mirror and not included.
- What this mirror leaves out, because the files are not public, not there or not readable:
  - Item `01KGT_2024-01-01_2025-01-01` (2024): missing from the Source Cooperative listing.
  - Item `05VMK_2024-01-01_2025-01-01` (2024): missing from the Source Cooperative listing.
  - Item `17RMH_2024-01-01_2025-01-01` (2024): missing from the Source Cooperative listing.
  - Item `19KES_2024-01-01_2025-01-01` (2024): not a readable Parquet file.
  - Item `19TFK_2024-01-01_2025-01-01` (2024): missing from the Source Cooperative listing.
  - Item `34TET_2024-01-01_2025-01-01` (2024): not a readable Parquet file.
  - Item `35MPQ_2024-01-01_2025-01-01` (2024): not a readable Parquet file.
  - Item `36KTF_2024-01-01_2025-01-01` (2024): missing from the Source Cooperative listing.
  - Item `38VNN_2024-01-01_2025-01-01` (2024): not a readable Parquet file.
  - Item `43TEL_2024-01-01_2025-01-01` (2024): missing from the Source Cooperative listing.
  - Item `44UQE_2024-01-01_2025-01-01` (2024): missing from the Source Cooperative listing.
  - Item `48TYM_2024-01-01_2025-01-01` (2024): missing from the Source Cooperative listing.
  - Item `49MHP_2024-01-01_2025-01-01` (2024): not a readable Parquet file.
  - Item `50VPR_2024-01-01_2025-01-01` (2024): missing from the Source Cooperative listing.
  - Item `51PTL_2024-01-01_2025-01-01` (2024): missing from the Source Cooperative listing.
  - In 2024, files left out: 10 missing from the Source Cooperative listing, 5 not a readable Parquet file.
- Every file was uploaded in parts, so no file has an MD5 checksum; compare `file:size`.
- The publisher's README says the files are "in EPSG:4626 projection"; the files' GeoParquet
  metadata says WGS 84, EPSG:4326, which is what `proj:code` says too.
- `generated_from` on each item names the `sentinel2-yearly-mosaics` collection, whose STAC
  licence is `proprietary`; the imagery itself is not mirrored here. The 2024 period of the
  [temporal mosaics](../sentinel2-temporal-mosaics/README.md) is not public either.
- The number of points per file is in `table:row_count`. The files far below their
  neighbours (the red tiles of the default style) are listed by:

```sql
SELECT id, "table:row_count" AS embeddings
FROM read_parquet('https://data.source.coop/portolan-mirrors/earth-index/sentinel2-yearly-embeddings/index/period=2024-01-01_2025-01-01/items.parquet')
WHERE "table:row_count" < 200000
ORDER BY embeddings;
```

  The publisher does not say why these files are smaller.

## Provenance

Built by [`tools/`](https://github.com/portolan-mirrors/earth-index/tree/main/tools) from the STAC API
(`https://stac.earthgenome.org/collections/sentinel2-yearly-embeddings/items`), an anonymous listing of
`s3://us-west-2.opendata.source.coop/earthgenome/earthindexembeddings/` and a read of every file's Parquet
footer (row count, model and dimension). A [weekly sync](https://github.com/portolan-mirrors/earth-index/blob/main/.github/workflows/sync.yml)
repeats them and rereads only files whose ETag changed.
