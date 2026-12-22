# LinkedIn Post Studio - LinkedIn Ingestion

This directory contains the LinkedIn-specific components and logic for importing LinkedIn posts into the application.

The main class is [CsvImporter](csv_importer.py) which imports the LinkedIn's `Shares.csv` file into the app's storage.

## Import Sequence Diagram

```mermaid
sequenceDiagram
    autonumber
    actor User
    participant Importer as CsvImporter
    participant Parser as CsvParser
    participant Store as PostStoreManagementService
    Note over User, Store: 1. Prepare Import Operation
    User ->> Importer: prepare("path/to/Shares.csv")
    activate Importer
    Importer ->> Parser: parse_raw_posts(file_path)
    activate Parser
    Parser -->> Importer: CsvParserResult
    deactivate Parser
    Note over Importer: Map RawPost rows to validated Post objects
    Importer -->> User: CsvImporterPrepareResult
    deactivate Importer
    Note over User, Store: 2. Commit Import Operation
    User ->> Importer: commit(CsvImporterPrepareResult)
    activate Importer
    loop For each valid Post
        Importer ->> Store: save_post(post)
        activate Store
        Note over Store: Compute Embedding and Store
        deactivate Store
    end
    Importer -->> User: CsvImporterCommitResult
    deactivate Importer
```

## Main Components

### The [Data Model](model.py)

The data models used throughout CSV parsing and importing process.

| Model                      | Description                                                                                                                                                                                                   |
|----------------------------|---------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------|
| `RawPost`                  | Represents a raw post extracted from LinkedIn's `Shares.csv` file, downloaded from [LinkedIn's data export page](https://www.linkedin.com/mypreferences/d/download-my-data).                                  |
| `CsvParserResult`          | Represents the CSV parsing result, containing a list of `RawPost` objects and a list of `CsvParsingError` objects (structured parsing errors propagated to the user).                                         |
| `CsvImporterPrepareResult` | Preview result returned by `prepare` / `prepare_text`, containing validated `Post` objects alongside any `CsvParsingError` and `CsvMappingError` entries.                                                      |
| `CsvImporterCommitResult`  | Commit result returned by `commit` / `commit_posts`, reporting `committed_count`.                                                                                                                              |

### The [CsvImporter](csv_importer.py)

The `CsvImporter` class, responsible for importing LinkedIn posts into the application's storage, as `Post` objects.

| Method                                                                        | Description                                                                                                                             |
|-------------------------------------------------------------------------------|-----------------------------------------------------------------------------------------------------------------------------------------|
| `prepare(file_path: Path \| str) -> CsvImporterPrepareResult`                 | Parses the CSV file with `CsvParser` and maps `RawPost` objects to `Post` objects via `mapper.py`, collecting parsing and mapping errors. |
| `prepare_text(raw_csv: str) -> CsvImporterPrepareResult`                      | Parses raw CSV text in memory (used by GUI file uploads) and returns a `CsvImporterPrepareResult`.                                      |
| `commit(prepare_result: CsvImporterPrepareResult) -> CsvImporterCommitResult` | Persists valid `Post` objects via `PostStoreManagementService.save_post`, ignoring any parsing/mapping errors collected during prepare. |
| `commit_posts(posts: Sequence[Post]) -> CsvImporterCommitResult`              | Persists an explicit subset of prepared `Post` objects via `PostStoreManagementService.save_post`.                                      |

#### The [CsvParser](csv_parser.py) & [mapper.py](mapper.py)

- `CsvParser` reads and parses `Shares.csv` into `RawPost` objects (`parse_raw_posts(file_path: Path | str) -> CsvParserResult` and `parse_raw_posts_from_text(raw_csv: str) -> CsvParserResult`).
- `mapper.py` converts each `RawPost` into a domain `Post` (`raw_post_to_post`), generating a deterministic UUIDv5 from the LinkedIn URN, unwrapping CSV quote artifacts while preserving Unicode formatting, parsing UTC timestamps, and extracting hashtags.

### External Boundaries

1. [Post](../../domain/post.py) (from domain): the core entity across the application, created by the import process and
   stored via the persistence layer.
2. [PostStoreManagementService](../post_management/post_post_management_service.py) (from use case): the service for
   atomically writing `Post` objects with their auto-generated `PostEmbedding` to storage.
