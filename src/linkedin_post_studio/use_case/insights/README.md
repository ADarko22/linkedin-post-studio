# Local Semantic Insights Clustering

`use_case/insights` groups a user's LinkedIn post archive into topical clusters **100% locally** using only `numpy` and the embeddings already persisted in SQLite—no external LLM calls, no extra ML clustering dependencies, and fully deterministic output.

---

## 1. Cosine Geometry on Normalized Embeddings

Each stored post embedding $\mathbf{v}_i \in \mathbb{R}^D$ is L2-normalized onto the unit hypersphere $\mathbb{S}^{D-1}$:

$$\hat{\mathbf{v}}_i = \frac{\mathbf{v}_i}{\|\mathbf{v}_i\|_2}$$

On $\mathbb{S}^{D-1}$, pairwise cosine similarity reduces to a single matrix product:

$$S_{ij} = \hat{\mathbf{v}}_i^\top \hat{\mathbf{v}}_j \in [-1, 1]$$

Posts with zero or non-finite norms are skipped. Filtering embeddings by the active `embedding_model` guarantees all vectors live in the same semantic space.

### Isotropy Correction (Corpus Mean-Centering)

Sentence embedding models such as BGE are **anisotropic**: vectors occupy a narrow cone on $\mathbb{S}^{D-1}$, so even unrelated posts by the same author often share a high baseline cosine similarity (~`0.55–0.65`), whereas models like MiniLM sit near `0.15–0.25`. Before clustering ($N \ge 3$), we subtract the corpus mean vector $\bar{\mathbf{v}} = \frac{1}{N} \sum_{i=1}^N \hat{\mathbf{v}}_i$ and re-normalize:

$$\tilde{\mathbf{v}}_i = \frac{\hat{\mathbf{v}}_i - \bar{\mathbf{v}}}{\|\hat{\mathbf{v}}_i - \bar{\mathbf{v}}\|_2}$$

This removes the shared model/author direction so unrelated posts center near `0.0` across all embedding models. For tiny archives ($N < 3$) or archives with identical vectors (where centering degenerates), we fall back cleanly to raw unit vectors (threshold `0.58` for $N = 2$).

---

## 2. UPGMA (Average-Linkage Agglomerative Cosine Clustering)

We use **UPGMA** (*Unweighted Pair Group Method with Arithmetic Mean*), a deterministic bottom-up hierarchical clustering algorithm:

1. Start with each post as its own singleton cluster $C_i = \{i\}$ of size $n_i = 1$.
2. Repeatedly find the active pair $(A, B)$ with maximum centered similarity $s(A, B)$ (breaking ties deterministically by lowest index).
3. Stop when $\max s(A, B) < \tau$ (`DEFAULT_SIMILARITY_THRESHOLD = 0.20`, tunable in the Insights GUI and CLI).
4. Merge $A$ and $B$ into $A \cup B$ and update similarities to every other active cluster $C$ in $O(N)$ using the exact **Lance–Williams recurrence**:

$$s(A \cup B, C) = \frac{|A|\,s(A, C) + |B|\,s(B, C)}{|A| + |B|}$$

5. Drop clusters smaller than `min_cluster_size` (default `2`) so isolated one-off posts do not create noisy singleton topics.
6. Compute each surviving cluster's **cohesion score** as its exact mean intra-cluster pairwise cosine similarity:

$$\text{cohesion}(C) = \frac{1}{|C|(|C|-1)} \sum_{\substack{i, j \in C \\ i \neq j}} \hat{\mathbf{v}}_i^\top \hat{\mathbf{v}}_j$$

### Why UPGMA instead of K-Means or Single-Linkage?

- **No upfront $K$**: Personal post archives range from 10 to 2,000+ posts across an unknown number of topics. A cosine threshold $\tau$ naturally adapts cluster count to the archive.
- **Deterministic**: Unlike K-Means or UMAP+HDBSCAN, UPGMA has no random initialization and always yields the same clusters for the same posts.
- **Resists chaining**: Single-linkage ($\max$) chains unrelated topics together through bridge posts; average-linkage requires cohesive similarity across the whole cluster.
- **Fast & zero extra dependencies**: Updating one row/column per merge runs in $O(N^2)$ memory and takes tens of milliseconds in pure `numpy` for typical archives.

---

## 3. Topic Labeling: c-TF-IDF × Centroid Embedding Reranking

Each cluster needs a concise human-readable label (1–2 non-overlapping phrases such as `AI Agents · Context Engineering`).

### Step A — Class-based TF-IDF (c-TF-IDF)

Following the BERTopic formulation, we treat all posts in cluster $c$ as one combined document:
- Strip URLs (`https://...`, `www....`), pure numeric tokens, English stopwords (`resources/lexicons/stopwords_en.txt`), and generic label fillers (`resources/lexicons/label_fillers_en.txt`).
- Extract unigram/bigram phrases and humanized camelCase/snake_case author hashtags (e.g. `#SoftwareEngineering` → `software engineering`, boosted `1.5×`).
- Prefer phrases shared across `>= 2` posts in the cluster, weighted by cluster coverage ($\text{df}_{t,c} / |c|$) and a `1.3×` bigram bonus, and score with c-TF-IDF:

$$\text{c-TF-IDF}(t, c) = \text{tf}_{t, c} \cdot \log\!\left(1 + \frac{\bar{A}}{f_t}\right)$$

where:
- $\text{tf}_{t, c}$ is the weighted frequency of phrase $t$ inside cluster $c$,
- $f_t = \sum_{c'} \text{tf}_{t, c'}$ is the total weighted frequency of $t$ across all clusters,
- $\bar{A}$ is the average weighted term count per cluster.

Acronyms listed in `resources/lexicons/acronyms.txt` preserve canonical casing (`AI`, `LLM`, `SaaS`). Maintainers can edit any lexicon `.txt` file under `src/linkedin_post_studio/resources/lexicons/` without touching code.

### Step B — Centroid Embedding Reranking (with Pure c-TF-IDF Fallback)

Pure term frequency can occasionally rank an off-topic recurring phrase above the true theme. When the local embedding model is already cached (and not in `--offline` mode):

1. Take the top 15 c-TF-IDF candidates per cluster.
2. Deduplicate and embed all unique candidates in a **single** batched `embed_texts(...)` call.
3. Compute each cluster's normalized centroid $\hat{\boldsymbol{\mu}}_c = \frac{\sum_{i \in c} \hat{\mathbf{v}}_i}{\|\sum_{i \in c} \hat{\mathbf{v}}_i\|_2}$.
4. Rerank each cluster's candidates by normalized c-TF-IDF weighted by non-negative cosine alignment with the centroid:

$$\text{score}(t, c) = \frac{\text{c-TF-IDF}(t, c)}{\max_{t'} \text{c-TF-IDF}(t', c)} \cdot \max\!\left(0,\; \hat{\mathbf{e}}_t^\top \hat{\boldsymbol{\mu}}_c\right)$$

5. Greedily select up to 2 non-overlapping phrases (`phrases_overlap`) and join them with ` · `.

If the embedding model is not cached or the app is running offline, Step B is skipped cleanly and the top non-overlapping c-TF-IDF phrases are used directly—so Semantic Insights never triggers an unexpected model download.
