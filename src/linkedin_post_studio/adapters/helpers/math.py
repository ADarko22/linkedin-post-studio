import numpy as np
import numpy.typing as npt


def cosine_similarity(
    a: npt.NDArray[np.floating], b: npt.NDArray[np.floating]
) -> float:
    """Compute cosine similarity between two 1D vectors, bounded in [-1.0, 1.0].

    Formula:
        cos(a, b) = (a . b) / (||a||_2 * ||b||_2)

    Example:
        a = [1.0, 0.0], b = [1.0, 1.0]
        -> dot = 1.0, ||a||_2 = 1.0, ||b||_2 = sqrt(2) ~= 1.414
        -> cos(a, b) ~= 0.7071
    """
    return float(np.dot(a, b) / (np.linalg.norm(a) * np.linalg.norm(b)))


def matrix_vector_cosine_similarity(
    matrix: npt.NDArray[np.floating], query_vector: npt.NDArray[np.floating]
) -> npt.NDArray[np.floating]:
    """Compute batch cosine similarity between an [N, D] matrix and a [D] query vector.

    Uses a single matrix-vector product (M @ q) divided element-wise by
    (||row_i||_2 * ||q||_2), returning a [N] float32 array in [-1.0, 1.0].
    Zero-norm query or row vectors safely yield 0.0 instead of NaN.

    Example:
        matrix = [[1, 0], [0, 1]], query_vector = [1, 0]
        -> scores = [1.0, 0.0]
    """
    if matrix.size == 0 or query_vector.size == 0:
        return np.array([], dtype=np.float32)

    query_norm = np.linalg.norm(query_vector)
    if np.isclose(query_norm, 0.0, atol=1e-12):
        return np.zeros(matrix.shape[0], dtype=np.float32)

    row_norms = np.linalg.norm(matrix, axis=1)
    valid_mask = row_norms > 0.0

    scores = np.zeros(matrix.shape[0], dtype=np.float32)
    scores[valid_mask] = (matrix[valid_mask] @ query_vector) / (
        row_norms[valid_mask] * query_norm
    )
    return scores


def top_k_indices(scores: npt.NDArray[np.floating], k: int) -> npt.NDArray[np.integer]:
    """Return the indices of the top K highest scores in descending order.

    Example:
        scores = [0.2, 0.9, 0.5], k = 2  ->  array([1, 2])
    """
    if k <= 0 or len(scores) == 0:
        return np.array([], dtype=int)

    effective_k = min(k, len(scores))
    # argsort sorts ascending, [::-1] reverses to descending, [:effective_k] slices top K
    return np.argsort(scores)[::-1][:effective_k]
