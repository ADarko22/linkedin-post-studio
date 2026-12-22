# LinkedIn Post Studio – Drafting

This directory contains the orchestration logic for drafting a post from the user's idea, by preparing the context for
the AI workflow and managing the Post creation and storage.

The main classes are [DraftContextService](draft_context_service.py), which builds the retrieval-augmented
`DraftContext`, and [DraftService](draft_service.py), which orchestrates `DraftWriter` to generate a `Draft` from a
`DraftRequest`.

## DraftContext Creation Sequence Diagram

```mermaid
sequenceDiagram
    autonumber
    actor User
    participant Drafter as DraftContextService
    participant Retriever as PostRetriever
    participant Embedder as EmbeddingGenerator
    Note over User, Embedder: Create DraftContext Operation
    User ->> Drafter: create_context(idea_str, target_word_count)
    activate Drafter
    Drafter ->> Embedder: embed_text(idea_str)
    activate Embedder
    Note over Embedder: Generate Embedding
    Embedder ->> Drafter: TextEmbedding
    deactivate Embedder
    Note over Drafter, Retriever: Search Posts to use as Voice Examples
    Drafter ->> Retriever: full_text_search(idea_str)
    activate Retriever
    Retriever ->> Drafter: list[ScoredPost]
    deactivate Retriever
    Drafter ->> Retriever: semantic_search(idea_embedding)
    activate Retriever
    Retriever ->> Drafter: list[ScoredPost]
    deactivate Retriever
    Note over Drafter: Rerank ScoredPost with Reciprocal Rank Fusion
    Note over Drafter: Adjust ranking based on Word Count Proximity
    Note over Drafter, Retriever: Search Posts to use as Knowledge Examples
    Drafter ->> Retriever: full_text_search(idea_str)
    activate Retriever
    Retriever ->> Drafter: list[ScoredPost]
    deactivate Retriever
    Drafter ->> Retriever: semantic_search(idea_embedding)
    activate Retriever
    Retriever ->> Drafter: list[ScoredPost]
    deactivate Retriever
    Note over Drafter: Rerank ScoredPost with Reciprocal Rank Fusion
    Note over Drafter: Build DraftContext with top-ranked voice examples and knowledge examples
    Drafter ->> User: DraftContext
    deactivate Drafter
```

## Drafting Sequence Diagram

```mermaid
sequenceDiagram
    autonumber
    actor User
    participant Drafter as DraftService
    participant Writer as DraftWriter
    Note over User, Writer: Compose Draft Operation
    User ->> Drafter: compose(draft_request)
    activate Drafter
    Drafter ->> Writer: write(DraftRequest)
    activate Writer
    Note over Writer: Process DraftRequest into a Draft
    Writer ->> Drafter: Draft
    deactivate Writer
    Drafter ->> User: Draft
    deactivate Drafter
```

## Main Components

### The [DraftContextService](draft_context_service.py)

`DraftContextService` retrieves and ranks the most relevant `Post` objects for building a `DraftContext`. It accepts a
`DraftingSettingsProtocol`, `EmbeddingGenerator`, and `PostRetriever`, keeping the use case decoupled from `config.py`.
It short-circuits when both `voice_examples_count <= 0` and `knowledge_examples_count <= 0`, over-fetches `2×`
candidates per role, and restricts Voice examples to `PUBLISHED` + `HUMAN` posts (while Knowledge accepts any origin
with `PUBLISHED` status).

| Method                                                                    | Description                                                                                                                        |
|---------------------------------------------------------------------------|------------------------------------------------------------------------------------------------------------------------------------|
| `create_context(idea: str, target_word_count: int = 300) -> DraftContext` | Builds a `DraftContext` by retrieving appropriate `Post` objects via Full-Text Search, Semantic Search, and re-ranking algorithms. |

### The [DraftService](draft_service.py)

`DraftService` orchestrates generating a `Draft` from a `DraftRequest` via an injected `DraftWriter`.

| Method                                          | Description                                                                |
|-------------------------------------------------|----------------------------------------------------------------------------|
| `compose(draft_request: DraftRequest) -> Draft` | Delegates the `DraftRequest` to `DraftWriter.write` and returns a `Draft`. |

### [ranking.py](ranking.py)

Provides pure functions for re-ranking candidate posts based on fused relevance and length proximity:

| Function                                                                                                                                                      | Description                                                                                                                                                                   |
|---------------------------------------------------------------------------------------------------------------------------------------------------------------|-------------------------------------------------------------------------------------------------------------------------------------------------------------------------------|
| `reciprocal_rank_fusion(semantic_ranked_ids: list[UUID], fts_ranked_ids: list[UUID], ...) -> list[tuple[UUID, float]]`                                        | Implements [Reciprocal Rank Fusion (RRF)](https://hyper.ai/en/wiki/29130) to combine Full-Text and Semantic rankings with configurable `k` (default `60`), `semantic_weight` (default `1.0`), and `fts_weight` (default `0.7`). |
| `rerank_by_word_count_proximity(scored_ids: list[tuple[UUID, float]], word_count_by_id: dict[UUID, int], target_word_count: int) -> list[tuple[UUID, float]]` | Adjusts candidate scores based on proximity to `target_word_count` (non-positive `target_word_count` leaves scores unchanged).                                                |

### External Boundaries

1. [Post](../../domain/post.py) and [ScoredPost](../../domain/post.py) (from domain): core post entities and scored
   retrieval results used to populate `DraftContext`.
2. [PostRetriever](../../domain/retrieval.py) (from domain): the protocol for full-text and semantic retrieval of
   `ScoredPost` results.
3. [EmbeddingGenerator](../../domain/embedding.py) (from domain): the protocol used to embed an idea string prior to
   semantic retrieval.
4. [DraftWriter](../../domain/drafting.py) (from domain): the protocol that transforms a `DraftRequest` into a `Draft`
   (later converted into a `Post` by callers via `post_from_draft`).
    - [CrewaiDraftWriter](../../adapters/ai_workflow/crewai_draft_writer.py) (from `ai_workflow`): the agentic
      implementation of the `DraftWriter` contract.