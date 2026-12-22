# Insights & Local Semantic Clustering

The `use_case/insights` package groups a user's LinkedIn post archive into topic clusters in two modes:

- **`ClusterMode.HASHTAG`**: delegates directly to `PostStorage.get_clusters(query)`.
- **`ClusterMode.SEMANTIC`**: groups posts **100% locally** using only `numpy` and the embeddings already stored in SQLite—no external LLM calls, no extra ML clustering dependencies, and fully deterministic output.

## Main Components

| Module | Responsibility |
|---|---|
| [`insights_service.py`](insights_service.py) | `InsightsService` dispatches `HASHTAG` vs. `SEMANTIC` queries, applies sorting (`COUNT`/`LABEL` × `ASC`/`DESC`) and pagination, and exposes `count_stale_embeddings()` to detect posts missing or mismatched with the active `embedding_model`. |
| [`semantic_clustering.py`](semantic_clustering.py) | Pure-`numpy` mean-centered **UPGMA** clustering (`cluster_posts_semantically`) and local **c-TF-IDF × centroid** topic labeling. |

---

## 1. Cosine Geometry & Isotropy Correction

### Step 1 — L2 Normalization

Each stored post embedding $\mathbf{v}_i \in \mathbb{R}^D$ is L2-normalized onto the unit hypersphere $\mathbb{S}^{D-1}$ (vectors with zero or non-finite norms are skipped):

$$\hat{\mathbf{v}}_i = \frac{\mathbf{v}_i}{\|\mathbf{v}_i\|_2}$$

Filtering embeddings by the active `embedding_model` guarantees all vectors share the same semantic space and dimensionality.

### Step 2 — Corpus Mean-Centering (Isotropy Correction)

Modern sentence embedding models (such as BGE) are **anisotropic**: vectors occupy a narrow cone on $\mathbb{S}^{D-1}$, so even unrelated posts by the same author often share a high baseline cosine similarity (~`0.55–0.65`), whereas models like MiniLM sit near `0.15–0.25`.

When $N \ge 3$, we subtract the corpus mean vector $\bar{\mathbf{v}} = \frac{1}{N} \sum_{i=1}^N \hat{\mathbf{v}}_i$ and re-normalize to obtain mean-centered unit vectors $\tilde{\mathbf{v}}_i$:

$$\mathbf{c}_i = \hat{\mathbf{v}}_i - \bar{\mathbf{v}}, \qquad \tilde{\mathbf{v}}_i = \begin{cases} \dfrac{\mathbf{c}_i}{\|\mathbf{c}_i\|_2} & \text{if } \|\mathbf{c}_i\|_2 > 10^{-12} \\ \mathbf{c}_i & \text{otherwise} \end{cases}$$

This removes the shared model/author direction so unrelated posts center near `0.0` across all embedding models.

**Edge-case fallbacks (`_prepare_clustering_vectors`):**
- **$N < 3$** (2 posts): mean-centering 2 distinct vectors always makes them exact opposites ($\tilde{\mathbf{v}}_1 = -\tilde{\mathbf{v}}_2$, cosine `-1.0`), so we fall back to raw unit vectors $\hat{\mathbf{v}}_i$ with an effective threshold floor of $\max(\tau, 0.58)$.
- **All identical embeddings** ($\|\mathbf{c}_i\|_2 \le 10^{-12}$ for all $i$): fall back to raw unit vectors $\hat{\mathbf{v}}_i$ with threshold $\tau$.

---

## 2. UPGMA (Average-Linkage Agglomerative Cosine Clustering)

We use **UPGMA** (*Unweighted Pair Group Method with Arithmetic Mean*), a deterministic bottom-up hierarchical clustering algorithm:

1. Start with each post as a singleton cluster $C_i = \{i\}$ of size $|C_i| = 1$, initialized with pairwise centered cosine similarity:
   $$s(\{i\}, \{j\}) = \tilde{\mathbf{v}}_i^\top \tilde{\mathbf{v}}_j$$
2. Repeatedly find the active pair $(A, B)$ with maximum similarity $s(A, B)$ (breaking ties deterministically by lowest index via row-major `np.argmax` on the symmetric matrix with $-\infty$ diagonal).
3. Stop when $\max s(A, B) < \tau$ (`DEFAULT_SIMILARITY_THRESHOLD = 0.20`, tunable in the Insights GUI and CLI).
4. Merge $A$ and $B$ into $A \cup B$ and update similarities to every other active cluster $C$ in $O(N)$ using the exact **Lance–Williams recurrence**:
   $$s(A \cup B, C) = \frac{|A|\,s(A, C) + |B|\,s(B, C)}{|A| + |B|}$$
5. Drop clusters smaller than `min_cluster_size` (`DEFAULT_MIN_CLUSTER_SIZE = 2`) so isolated one-off posts do not create noisy singleton topics.
6. Compute each surviving cluster's **cohesion score** (`TopicCluster.score`, rounded to 4 decimals, or `1.0` if $|C| < 2$) on the **raw** (uncentered) unit vectors $\hat{\mathbf{v}}_i$ so it stays on an intuitive `[0, 1]` scale:
   $$\text{cohesion}(C) = \frac{1}{|C|(|C|-1)} \sum_{\substack{i, j \in C \\ i \neq j}} \hat{\mathbf{v}}_i^\top \hat{\mathbf{v}}_j$$

### Why UPGMA Instead of K-Means or Single-Linkage?

- **No upfront $K$**: Personal archives span 10 to 2,000+ posts across an unknown number of topics; a similarity threshold $\tau$ adapts cluster count naturally.
- **Deterministic**: Unlike K-Means or UMAP+HDBSCAN, UPGMA has no random seed and always produces identical clusters for the same posts.
- **Resists chaining**: Single-linkage ($\max$) chains unrelated topics through bridge posts; average-linkage requires cohesive similarity across the whole cluster.
- **Fast & zero extra dependencies**: $O(N^2)$ memory and tens of milliseconds in pure `numpy` for typical archives.

---

## 3. Topic Labeling: Weighted c-TF-IDF + Centroid Reranking

Each cluster is labeled with up to **3 non-overlapping phrases** (e.g. `AI · Engineering · Silver Bullet`), falling back to `Topic {k}` if no valid terms remain.

### Step A — Candidate Extraction & Weighted c-TF-IDF

For every post in cluster $c$:
- Strip URLs (`https?://...`, `www....`), pure numeric tokens, English stopwords ([`stopwords_en.txt`](../../resources/lexicons/stopwords_en.txt)), and generic label fillers ([`label_fillers_en.txt`](../../resources/lexicons/label_fillers_en.txt)).
- Extract unigram and bigram content phrases from the cleaned body (`extract_phrases`).
- Recover original camelCase/snake_case/kebab-case hashtags from `post.body` (falling back to `post.hashtags`), humanize them into readable phrases (e.g. `#SoftwareEngineering` → `software engineering`), and give each hashtag occurrence a `1.5×` weight boost (`_HASHTAG_BOOST = 1.5`).

Let $\text{tf}_{t,c} = \text{count}_{\text{body}}(t, c) + 1.5 \cdot \text{count}_{\text{hashtag}}(t, c)$, total frequency across all clusters $f_t = \sum_{c'} \text{tf}_{t,c'}$, average weighted term count per cluster $\bar{A} = \frac{1}{K} \sum_{c'} \sum_t \text{tf}_{t,c'}$, and cluster document frequency $\text{df}_{t,c}$ (number of distinct posts in cluster $c$ containing $t$).

1. **Class-based TF-IDF (BERTopic formulation):**
   $$\text{c-TF-IDF}(t, c) = \text{tf}_{t,c} \cdot \log\!\left(1 + \frac{\bar{A}}{f_t}\right)$$
2. **Step A candidate score** (applying soft cluster coverage and a `1.3×` multi-word phrase bonus):
   $$\text{cand}(t, c) = \text{c-TF-IDF}(t, c) \cdot \frac{\text{df}_{t,c}}{|c|} \cdot \begin{cases} 1.3 & \text{if } t \text{ contains a space} \\ 1.0 & \text{otherwise} \end{cases}$$

### Step B — Centroid Embedding Reranking (with Pure Step A Fallback)

When the local embedding model is already cached (and not running `--offline`):

1. Take the top **20** Step A candidates per cluster.
2. Deduplicate and embed all unique candidates in a **single** batched `embed_texts(...)` call, producing L2-normalized candidate embeddings $\hat{\mathbf{e}}_t$.
3. Compute each cluster's normalized centroid in the **raw** (uncentered) embedding space:
   $$\hat{\boldsymbol{\mu}}_c = \frac{\sum_{i \in c} \hat{\mathbf{v}}_i}{\left\|\sum_{i \in c} \hat{\mathbf{v}}_i\right\|_2}$$
4. Rerank each cluster's candidates with an additive blend of normalized Step A score and non-negative cosine alignment with the centroid:
   $$\text{score}(t, c) = 0.40 \cdot \frac{\text{cand}(t, c)}{\max_{t'} \text{cand}(t', c)} + 0.60 \cdot \max\!\left(0,\; \hat{\mathbf{e}}_t^\top \hat{\boldsymbol{\mu}}_c\right)$$
5. Greedily select up to **3** non-overlapping phrases (`phrases_overlap`), format tokens using canonical acronyms from [`acronyms.txt`](../../resources/lexicons/acronyms.txt) (`AI`, `LLM`, `SaaS`), and join with ` · `.

If the embedding model is not cached or the app is running offline, Step B is skipped cleanly and the top 3 non-overlapping Step A candidates are used directly—so Semantic Insights never triggers an unexpected model download.

Maintainers can edit any lexicon `.txt` file under [`src/linkedin_post_studio/resources/lexicons/`](../../resources/lexicons/) without touching Python code.
