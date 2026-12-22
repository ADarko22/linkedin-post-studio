# LinkedIn Post Studio – Persistence

This directory contains the application's persistence layer, responsible for storing and retrieving LinkedIn posts.

## Main Components

### [database.py](database.py)

Creates and closes SQLite connections (`create_sqlite_connection`, `close_sqlite_connection`), enables
`PRAGMA foreign_keys = ON`, initializes the schema (`posts`, `post_embeddings`, `post_hashtags`, `posts_fts`), and
installs synchronization triggers.

### [SqlitePostStorage](sqlite_post_storage.py)

The `SqlitePostStorage` implements `PostStorage` (`get`, `save`, `delete`, `get_all`, `get_clusters`, and
`get_hashtags`) using SQLite.

Each post is stored as a complete JSON document in the `posts` table (keyed by post `id`), alongside a `sanitized_body`
column populated via `sanitize_body` and indexed by FTS5 triggers.

#### Normalized Hashtag Index (`post_hashtags` & `idx_hashtag_post`)

To support fast multi-hashtag `AND`/`OR` filtering and topic count aggregations without scanning JSON documents on every read:

* **Index Table:** `post_hashtags (post_id TEXT, hashtag TEXT)` with composite primary key `(post_id, hashtag)`, foreign key `ON DELETE CASCADE` to `posts(id)`, and covering index `idx_hashtag_post` on `(hashtag, post_id)`.
* **Trigger Synchronization:** `AFTER INSERT`, `AFTER UPDATE`, and `AFTER DELETE` triggers on `posts` extract and normalize `$.hashtags` via `json_each` so `post_hashtags` stays automatically synchronized.

### [SQLitePostEmbeddingStorage](sqlite_post_embedding_storage.py)

The `SQLitePostEmbeddingStorage` implements `PostEmbeddingStorage` using SQLite to perform CRUD operations (`save`,
`delete`, `get`) and semantic analytics queries (`get_posts_with_embeddings`, `get_posts_needing_embedding`) on
`PostEmbedding` objects.

Each embedding is stored with its model metadata (`model_name`, `dimensions`, `float32` vector BLOB), keyed by the
referenced post ID, in the `post_embeddings` table.

### [SqlitePostRetriever](sqlite_post_retrieval.py)

The `SqlitePostRetriever` implements `PostRetriever` using SQLite to retrieve `Post` objects via Full-Text Search
(`FullTextPostSearchQuery`) and Semantic Search (`VectorPostSearchQuery`).

#### FTS5 - Full-Text Search

[SQLite FTS5](https://sqlite.org/fts5.html) provides lexical full-text search via an inverted index over `Post`
properties (`body`, `hashtags`), ranked by the [BM25](https://sqlite.org/fts5.html#the_bm25_function) algorithm
(term frequency, inverse document frequency, and field-length normalization).

The implementation chosen uses [contentless tables](https://sqlite.org/fts5.html#contentless_tables) for the Full-Text
indexes, because `posts` stores the `Post` objects as a JSON document. Full-Text indexes reference only the `rowid` in
`posts` and are kept in sync with Database Triggers.

* **Source of Truth:**
    * The `posts` table stores full JSON documents keyed by `id` and SQLite's internal `rowid`.


* **Contentless Index:**
    * The `posts_fts` virtual table is created with **_content=''_** and **_content_rowid='rowid'_**
      (see [Contentless Tables](https://sqlite.org/fts5.html#contentless_tables)).
    * Doesn't contain the content from `posts`, but references the hidden `rowid` field of `posts`.
    * Stores only the inverted word index and document token lengths (i.e. `posts_fts_data`, `posts_fts_idx`,
      `posts_fts_docsize` tables).
    * Consequently, executing `SELECT * FROM posts_fts` returns `NULL` values.


* **Trigger Synchronization:**
    * `AFTER INSERT`, `AFTER UPDATE`, and `AFTER DELETE` triggers on `posts` are used to keep
      `posts_fts` in sync.
    * Updates and deletes use the `'delete'` command with the `OLD` field values so FTS5 can remove stale tokens from
      the inverted index.


* **Query & Hydration:**
    * `prepare_fts_expression` tokenizes the query, strips English stopwords loaded from
      [`resources/lexicons/stopwords_en.txt`](../../resources/lexicons/stopwords_en.txt), and joins terms with `OR`.
    * `MATCH` evaluates the expression against `posts_fts` (which indexes `sanitized_body` and `hashtags`;
      see [FTS5 Query Syntax](https://sqlite.org/fts5.html#full_text_query_syntax)).
    * Orders by `bm25(posts_fts)` (more negative means stronger match;
      see [bm25() Auxiliary Function](https://sqlite.org/fts5.html#the_bm25_function)).
    * Joins back to `posts` on `rowid` to filter metadata (`status`, `origin`, and `hashtags` via `post_hashtags`) and
      deserialize `doc`.

_Use [Shadow Tables &`fts5vocab`](https://sqlite.org/fts5.html#the_fts5vocab_virtual_table_module) to inspect the
underlying inverted index vocabulary and term frequencies._

#### Cosine Similarity Score on Embeddings for Semantic Search

Using [cosine similarity](https://en.wikipedia.org/wiki/Cosine_similarity) on all the vector embeddings, for the posts
matching the search criteria, for computing the similarity score with the search embedding and returning the top scored
posts.

The **cosine similarity** is computed using a Matrix to Vector product with [numpy](https://github.com/numpy):

- Each of the N post embedding vectors is converted to a numpy.ndarray of D `float32`.
- These arrays are stacked to form a 2D array of `NxD`.
- Cosine Similarity is computed as: `M * V / (|M| * |V|)`, where `M` is `N × D`, `V` is `D × 1`, and the denominator
  is the product of the respective [Euclidean Norms](https://en.wikipedia.org/wiki/Norm_(mathematics)).
    - Zero-norm rows in `M` are masked (`valid_mask = row_norms > 0.0`) and assigned score `0.0` (preserving row index
      alignment); if `|V|` is close to `0.0`, all scores are returned as `0.0`.
    - The resulting `N × 1` array contains the scores of each post embedding w.r.t. the search embedding.
- These scores are sorted in descending order and their sorted indexes are used to identify the best matching posts.

### [sql_builders.py](sql_builders.py)

Pure functions for building parameterized SQL queries (`build_full_text_search_sql`, `build_embedding_search_sql`,
`build_get_all_posts_sql`, `build_hashtags_sql`, `build_hashtag_clusters_sql`, `build_posts_with_embeddings_sql`, and
`build_posts_needing_embedding_sql`), loading English FTS stopwords from
[`resources/lexicons/stopwords_en.txt`](../../resources/lexicons/stopwords_en.txt).

### [sqllite_unit_of_work.py](sqllite_unit_of_work.py)

The `SqliteUnitOfWork` implements the `UnitOfWork` use case protocol to provide a way to perform atomic database changes
on multiple tables.

Implements the [Unit Of Work](https://martinfowler.com/eaaCatalog/unitOfWork.html) design pattern.

## Design considerations

`SqlitePostStorage` provides a simple initial storage solution. Its implementation can be abstracted later to support
alternative storage backends and more advanced data access patterns.

