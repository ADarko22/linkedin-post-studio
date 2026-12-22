# LinkedIn Post Studio – Domain

This directory contains the core domain models and boundary contracts, ensuring the domain module remains independent of
external implementation details.

## Main Components

### 1. [post.py](post.py) & [post_helpers.py](post_helpers.py)

Defines the `Post` class, representing a LinkedIn post, alongside pure domain helper functions in `post_helpers.py`
(`create_post`, `sanitize_body`, `apply_post_body_edit`, `split_body_urls`, `markdown_to_unicode`,
`toggle_unicode_style`, `extract_hashtags`, `post_from_draft`).

| Attribute      | Description                                                                                           |
|----------------|-------------------------------------------------------------------------------------------------------|
| **body**       | The post's formatted textual content (preserving LinkedIn-native Unicode styling, emojis, and links). |
| **word_count** | Number of whitespace-delimited words in `body` (computed automatically if omitted).                   |
| **hashtags**   | The hashtags contained in the post.                                                                   |
| **Metadata**   | Additional information associated with the post, such as timestamps, origin, and status.              |

Defines the `PostEmbedding` class, presenting the embedding of a `Post`.

| Attribute           | Description                                                          |
|---------------------|----------------------------------------------------------------------|
| **post_id**         | The `id` of the post referenced.                                     |
| **embedding_model** | The name of the embedding model used for creating the embedding.     |
| **dimensions**      | Vector dimensionality (must match `len(vector)`).                    |
| **vector**          | The embedding vector, i.e. an array of float.                        |
| **Metadata**        | Additional information associated with the post, such as timestamps. |

**Timestamps:** All timestamps use UTC to ensure consistency across different time zones.

### 2. [drafting.py](drafting.py)

Defines the drafting models (`DraftContext`, `DraftRequest`, `Draft`, `VoiceSelection`, `VoiceTuning`,
`KnowledgeSelection`, `KnowledgeStance`), the `DraftGenerationError` exception—including
`DraftContext.trend_items: list[TrendItem]` for optional grounded trend context—and the `DraftWriter` protocol, which
abstracts transforming the user's idea into a LinkedIn post draft.

| Method                                  | Description                                           |
|-----------------------------------------|-------------------------------------------------------|
| `write(request: DraftRequest) -> Draft` | Generates a LinkedIn post draft from the user's idea. |

### 3. [query.py](query.py) & [insights.py](insights.py)

Defines standardized query filters, sorting primitives, and extensible topic clustering models:

- **`MatchMode` (`or` | `and`)** and **`MultiValueFilter[T]`**: Generic multi-value filter reusable across hashtags and
  future multi-value attributes.
- **`SortDirection` (`asc` | `desc`)**, **`PostSortField`**, **`ClusterSortField`**: Standardized sorting across storage
  and analytics queries.
- **`PostGetQuery`**, **`HashtagQuery`**, **`normalize_hashtag`**, **`normalize_hashtags`**: Paginated post retrieval
  (supporting `post_ids`, origins, statuses, hashtags, and date ranges) and hashtag prefix queries.
- **`ClusterMode` (`hashtag` | `semantic`)**, **`TopicCluster`** (including `post_ids: tuple[UUID, ...]`), and
  **`ClusterQuery`** (including `similarity_threshold` and `min_cluster_size`): Offline analytics models for grouping
  posts into navigable topic clusters.

### 4. [storage.py](storage.py)

Defines the `PostStorage` protocol for CRUD and analytics operations on `Post` objects.

| Method                       | Input                                                                                | Output               | Description                                                                      |
|------------------------------|--------------------------------------------------------------------------------------|----------------------|----------------------------------------------------------------------------------|
| `save(post)`                 | `Post`                                                                               | `None`               | Saves a post to storage.                                                         |
| `delete(post_id)`            | `UUID`                                                                               | `None`               | Deletes the post by ID.                                                          |
| `get(post_id)`               | `UUID`                                                                               | `Post \| None`       | Retrieves a post by ID, or returns `None` if it is not found.                    |
| `get_all(PostGetQuery)`      | `PostGetQuery`, specifying status, origin, hashtag/date filters, sorting, pagination | `list[Post]`         | Retrieves posts with optional filtering, sorting (`asc`/`desc`), and pagination. |
| `get_clusters(ClusterQuery)` | `ClusterQuery`, specifying mode, origin/status/date filters, sort, pagination        | `list[TopicCluster]` | Groups posts into paginated `TopicCluster` counts.                               |
| `get_hashtags(HashtagQuery)` | `HashtagQuery`, specifying prefix search and pagination                              | `list[str]`          | Lists distinct hashtags matching the query prefix.                               |

Defines the `PostEmbeddingStorage` protocol for CRUD operations on `PostEmbedding` objects.

| Method                                                       | Input                                  | Output                           | Description                                                                   |
|--------------------------------------------------------------|----------------------------------------|----------------------------------|-------------------------------------------------------------------------------|
| `save(post_embedding)`                                       | `PostEmbedding`                        | `None`                           | Saves a post embedding to storage.                                            |
| `delete(post_id)`                                            | `UUID`                                 | `None`                           | Deletes the post embedding by post ID.                                        |
| `get(post_id)`                                               | `UUID`                                 | `PostEmbedding \| None`          | Retrieves a post embedding by post ID, or returns `None`.                     |
| `get_posts_with_embeddings(query, *, embedding_model=None)`  | `ClusterQuery`, optional `str`         | `list[tuple[Post, list[float]]]` | Loads filtered `(Post, vector)` pairs for semantic clustering.                |
| `get_posts_needing_embedding(embedding_model)`               | `str`                                  | `list[Post]`                     | Returns posts missing an embedding or embedded under a different model.       |

### 5. [retrieval.py](retrieval.py)

Defines the `PostRetriever` protocol for advanced searches on `Post` objects, such as Full-Text searches and
semantic/vector searches.

| Method                                      | Input                                                                                          | Output             | Description                                                   |
|---------------------------------------------|------------------------------------------------------------------------------------------------|--------------------|---------------------------------------------------------------|
| `full_text_search(FullTextPostSearchQuery)` | `FullTextPostSearchQuery`, specifying search text, filters, sort direction, and max results    | `list[ScoredPost]` | Retrieves posts based on FTS5 and BM25 algorithms.            |
| `semantic_search(VectorPostSearchQuery)`    | `VectorPostSearchQuery`, specifying search embedding, filters, sort direction, and max results | `list[ScoredPost]` | Retrieves posts based on semantic `PostEmbedding` similarity. |

### 6. [embedding.py](embedding.py)

Defines the `EmbeddingGenerator` protocol for building embedding vectors from `Post` objects or raw text, to be used for
semantic search.

| Method                         | Input           | Output                | Description                                                      |
|--------------------------------|-----------------|-----------------------|------------------------------------------------------------------|
| `generate(Post)`               | `Post`          | `PostEmbedding`       | Generates a dense vector embedding for a `Post` object.          |
| `embed_text(str)`              | `str`           | `TextEmbedding`       | Generates a dense vector embedding for an arbitrary text.        |
| `embed_texts(Sequence[str])`   | `Sequence[str]` | `list[TextEmbedding]` | Batch-embeds multiple texts in a single forward pass.            |

### 7. [trends.py](trends.py)

Defines the domain models, error type, and boundary protocols for trend research:

- **`TrendSourceKind`**: `StrEnum` identifying supported source types (currently `WEB_DOMAIN = "web_domain"`).
- **`TrendSource`**: Configured publication/domain (`name`, `target`, optional `category`, `kind`, `enabled`).
- **`TrendEvidence`**: Individual backing article for a trend brief (`title`, `url`, `source_name`, optional
  `published_at`).
- **`TrendItem`**: Raw search hit or synthesized trend brief (`title`, `url`, `summary`, `source_name`, optional
  `published_at`, plus optional `category`, `details`, `key_takeaways`, `linkedin_angle`, and `evidence`).
- **`TrendResearchRequest`**: Shared input contract (`query`, `sources`, `max_results` `1–10`, `recency_days` `0–365`
  where `0` means any time).
- **`TrendResearchResult`**: Shared output contract (`query`, `items`, `warnings`).
- **`TrendResearchError`**: Domain `RuntimeError` carrying a user-facing `message` when trend research cannot complete.

Defines two protocols separating raw search execution from agentic research synthesis:

| Protocol          | Method                                                          | Description                                                                   |
|-------------------|-----------------------------------------------------------------|-------------------------------------------------------------------------------|
| `TrendSearchTool` | `search(request: TrendResearchRequest) -> TrendResearchResult`  | Fetches raw `TrendItem` results and any per-source warnings from sources.     |
| `TrendResearcher` | `research(request, *, cancel_event=None, partial_items=None) -> TrendResearchResult` | Researches a topic using configured sources (with optional cancellation & streaming partial hits) and proposes curated `TrendItem`s. |
