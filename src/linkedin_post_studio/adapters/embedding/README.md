# LinkedIn Post Studio – Embedding

## Main Components

### 1. [embedding_generator.py](embedding_generator.py)

The `PyTorchEmbeddingGenerator` implements `EmbeddingGenerator` using
the [sentence-transformers](https://github.com/UKPLab/sentence-transformers) framework backed by PyTorch.

#### Fixed-Size Vector Embedding

Uses the [SentenceTransformer](https://sbert.net/docs/quickstart.html#sentence-transformer) `.encode()` function, which
tokenizes input text, passes the token IDs through the transformer model's attention layers, and applies pooling to
collapse variable-length text into a single fixed-size dense vector.

- **Methods:** `generate(post)` embeds `sanitize_body(post.body)` (NFKD normalization so LinkedIn Unicode styling does
  not degrade embeddings); `embed_text(text)` and batched `embed_texts(texts)` embed raw strings.
- **Lazy, thread-safe loading & caching:** The model is loaded lazily under a threading lock (`_load_lock`), cached
  locally at `embedding.local_model_path` (`is_embedding_model_cached()`), and cleaned up on interrupted downloads
  (`_cleanup_partial_model_dir()`).
- **Device selection:** `resolve_torch_device("auto")` picks `cuda` → `mps` → `cpu` automatically (or uses an explicit
  device override).

##### Embedding Models

- **Default:** Configured in [config.py](../../config.py)
  using [BAAI/bge-base-en-v1.5](https://huggingface.co/BAAI/bge-base-en-v1.5) (~440 MB, **768-d**).
  [BAAI/bge-large-en-v1.5](https://huggingface.co/BAAI/bge-large-en-v1.5) (~1.3 GB, 1024-d),
  `BAAI/bge-small-en-v1.5`, and `all-MiniLM-L6-v2` are also available under **Config → Advanced Settings**.
- **Switching models (automatic re-embedding):** Semantic retrieval and clustering match embeddings for the active
  `model_name`. Changing the model in **Config → Advanced Settings** (or opening **Insights → Semantic** / running
  `lips insights --mode semantic` on a stale archive) automatically runs
  `PostStoreManagementService.reembed_stale_posts(model_name)` to re-embed missing or mismatched posts.
- **Testing:** Configured in [conftest.py](../../../../tests/conftest.py)
  using `all-MiniLM-L6-v2` on `cpu` (**384-d**) for fast, lightweight integration testing.

_In order to generate embeddings for larger posts or using smaller models, chunking the input text and collecting
multiple embeddings can be done by adding the **[chonkie](https://github.com/feyninc/chonkie) library** (to explore in
case of scaling need)._
