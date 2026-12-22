# LinkedIn Post Studio – Helpers

A common module to the adapters, providing helper pure functions.

## Main Components

### 1. [math.py](math.py)

Provides NumPy vector math utilities shared by adapters:

- `cosine_similarity(a, b)`: computes [cosine similarity](https://en.wikipedia.org/wiki/Cosine_similarity) between two vectors via `np.dot` and `np.linalg.norm`.
- `matrix_vector_cosine_similarity(matrix, vector)`: computes batch cosine similarity for an `N × D` matrix against a query vector, using `np.isclose` as a zero-norm guard on the query vector and masking zero-norm rows to `0.0`.
- `top_k_indices(scores, k)`: returns the indices of the top-`k` highest scores in descending order.