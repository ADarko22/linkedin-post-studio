# LinkedIn Post Studio – AI Workflow

This directory contains the CrewAI workflow implementations responsible for generating LinkedIn post drafts from a
user's idea and researching recent industry trends across configured sources.

The main adapter classes are [`CrewaiDraftWriter`](crewai_draft_writer.py) (implementing `DraftWriter` via `WriterCrew`)
and [`CrewaiTrendResearcher`](crewai_trend_researcher.py) (implementing `TrendResearcher` via `ResearcherCrew` and
`CrewaiSearchTool`).

## AI Workflow Sequence Diagrams

### Writer Sequence Diagram

```mermaid
sequenceDiagram
    autonumber
    actor User
    participant Writer as DraftWriter
    participant Crew as WriterCrew
    Note over User, Crew: Write a Draft Operation
    User ->> Writer: write(DraftRequest)
    activate Writer
    Note over Writer: Prepare inputs
    Writer ->> Crew: crew().kickoff(inputs=inputs)
    activate Crew
    Note over Crew: Run Write Agent workflow
    Crew ->> Writer: CrewOutput
    deactivate Crew
    Note over Writer: Process CrewOutput to Draft
    deactivate Writer
    Writer ->> User: Draft

```

### Researcher Sequence Diagram

```mermaid
sequenceDiagram
    autonumber
    actor User
    participant Researcher as CrewaiTrendResearcher
    participant Crew as ResearcherCrew
    participant Bridge as CrewaiSearchTool
    participant Tool as TrendSearchTool
    Note over User, Tool: Research Trends Operation
    User ->> Researcher: research(TrendResearchRequest)
    activate Researcher
    alt offline=True
        Researcher -->> User: offline preview TrendResearchResult
    else online
        Note over Researcher: Wrap TrendSearchTool in CrewaiSearchTool & prepare inputs
        Researcher ->> Crew: crew().kickoff(inputs=inputs)
        activate Crew
        loop Up to max_calls (default 3)
            Crew ->> Bridge: search_trend_sources(search_query, source_names)
            activate Bridge
            Note over Bridge: Narrow to matching source names/areas
            Bridge ->> Tool: search(sub_request)
            activate Tool
            Tool -->> Bridge: TrendResearchResult
            deactivate Tool
            Note over Bridge: Record warnings & format hits
            Bridge -->> Crew: formatted search hits
            deactivate Bridge
        end
        Crew -->> Researcher: CrewOutput (TrendResearchOutput)
        deactivate Crew
        Note over Researcher: Slice items to max_results & attach warnings
        Researcher -->> User: TrendResearchResult
    end
    deactivate Researcher
```

## Main Components

### The [CrewaiDraftWriter](crewai_draft_writer.py)

The `CrewaiDraftWriter` class implements the `DraftWriter` contract using CrewAI to execute the writing workflow.

| Method                                  | Description                                                                                                                                             |
|-----------------------------------------|---------------------------------------------------------------------------------------------------------------------------------------------------------|
| `write(request: DraftRequest) -> Draft` | Formats voice examples, knowledge references, and external trends (`<trend_context>`), invokes `WriterCrew`, converts Markdown output via `markdown_to_unicode`, returns `Draft`. |

The writer receives an LLM instance through its constructor and passes it to the crew.

#### The [prompt_helpers.py](prompt_helpers.py)

Maps domain enums (`VoiceTuning`, `KnowledgeStance`) to LLM prompt instructions (`voice_tuning_instruction`,
`knowledge_stance_instruction`) and formats `<example>`, `<reference>`, and `<trend>` XML blocks
(`format_voice_examples`, `format_knowledge_examples`, `format_trend_context` — including trend area, summary, deeper
details, key takeaways, LinkedIn angle, and verified backing source URLs), keeping prompt copy out of the `domain`
package.

#### The [llm_factory.py](llm_factory.py)

The `build_llm` factory method builds a `BaseLLM` based on the `LlmSettings` from [config.py](../../config.py), taking an
optional `env_var_hint` (default `"WRITER_LLM__API_KEY"`, passed as `"RESEARCHER_LLM__API_KEY"` for the researcher) so
missing-key `ConfigurationError` hints point to the right variable. Local providers with `requires_api_key=False` (such
as `ollama/<model>`) omit the API key and pass `resolved_base_url` (defaulting to `http://localhost:11434`). It enforces
`DEFAULT_LLM_TIMEOUT_SEC = 60` and handles provider-specific CrewAI kwargs (translating `max_tokens` → `max_output_tokens`
and `timeout` → `client_params.http_options.timeout` in milliseconds for Gemini). A custom `PromptEchoLLM` class, which
extends `BaseLLM`, is provided as an 'offline' option for development and debugging.

#### The [llm_errors.py](llm_errors.py)

`format_llm_error(exc, *, model="", operation="Draft generation")` translates raw provider SDK exceptions (walking
`__cause__` / `__context__` chains and HTTP status codes `401`, `403`, `404`, `429`, `500`, `502`, `503`, `529`) into
concise, actionable user-facing messages. Connectivity and DNS failures (when no HTTP status code is present) are
separated from provider-side `5xx`/timeout outages and tailor guidance for local providers (e.g. Ollama) vs cloud
providers. For unrecognized errors, it strips raw JSON/dict payloads and redacts API key fragments (`Bearer`,
`x-api-key`, `sk-...`, `AIza...`, query-string keys) before returning a bounded message so secrets and raw SDK dumps
never reach CLI or GUI output.

#### The [ephemeral_crew.py](ephemeral_crew.py)

`EphemeralCrew` subclasses CrewAI's `Crew` with a no-op `_task_output_handler` so CrewAI never writes its internal
`latest_kickoff_task_outputs.db` SQLite cache into `APP_DIR` on crew initialization or kickoff. Both `WriterCrew` and
`ResearcherCrew` instantiate `EphemeralCrew`.

### The [CrewaiTrendResearcher](crewai_trend_researcher.py)

The `CrewaiTrendResearcher` class implements the `TrendResearcher` contract using CrewAI to run grounded web research.

| Method                                                                                     | Description                                                                                                                                    |
|--------------------------------------------------------------------------------------------|------------------------------------------------------------------------------------------------------------------------------------------------|
| `research(request, *, cancel_event=None, partial_items=None) -> TrendResearchResult`       | Returns an immediate preview in `offline=True` mode; otherwise runs `ResearcherCrew` to synthesize Trend Briefs (`title`, `category`, `summary`, `details`, `key_takeaways`, `linkedin_angle`, `evidence`), supports cooperative cancellation via `cancel_event` and streaming hits into `partial_items`, enforces exact tool-URL grounding and canonicalizes `source_name`/`category` against `CrewaiSearchTool.seen_hits`, caps output to `max_results`, and attaches tool warnings. |

Any crew/LLM failure is translated via `format_llm_error(..., operation="Trend research")` into a `TrendResearchError`.

### The [WriterCrew](writer_crew.py)

The `WriterCrew` class defines and orchestrates the CrewAI agent and task responsible for generating the post.

- **Agent:** Configures the `writer` agent with the injected LLM.
- **Task:** Defines the `write_post` task bound in code to `writer()`, injecting `<voice_examples>`,
  `<knowledge_context>`, and `<trend_context>` (treating trends as third-party sources and requiring exact raw URL
  citations whenever referencing a trend).
- **Process:** Executes the workflow sequentially.

### The [ResearcherCrew](researcher_crew.py) & `CrewaiSearchTool`

`ResearcherCrew` orchestrates the trend research workflow, paired with `CrewaiSearchTool` (`search_trend_sources`), a
CrewAI `BaseTool` bridge around the domain `TrendSearchTool` that caps tool invocations (`max_calls=3` by default),
supports optional per-call `source_names` filtering (matching configured source names or area labels shown in
`<sources>`, falling back to all configured sources when omitted or unmatched), short-circuits cleanly when
`cancel_event` is set, incrementally records returned raw hits into `seen_hits` (and optional `partial_items`) for
strict URL grounding and authoritative source/area canonicalization, formats search hits with explicit `Source` / `Area`
fields for the agent, and collects per-source warnings without duplicates.

- **Agent:** Configures the `trend_researcher` agent with `tools=[search_tool]`, `max_iter=4`, and the injected LLM.
- **Task:** Defines the `research_trends` task bound in code to `trend_researcher()` with
  `output_pydantic=TrendResearchOutput` so returned items match the domain `TrendItem` schema.
- **Process:** Executes the workflow sequentially.

The crew configurations are loaded from shared YAML files (each crew binds its task's `agent` in Python because
`@CrewBase` eagerly resolves YAML `agent:` entries across shared task files):

1. [agents.yaml](config/agents.yaml): defines the `writer` and `trend_researcher` agents (roles, goals, backstories).
2. [tasks.yaml](config/tasks.yaml): defines the `write_post` and `research_trends` tasks (descriptions and expected
   outputs).

### External Boundaries

1. [DraftWriter](../../domain/drafting.py), [DraftRequest](../../domain/drafting.py), and
   [Draft](../../domain/drafting.py) (from domain): contract and models defining the drafting workflow boundary.
2. [TrendResearcher](../../domain/trends.py), [TrendSearchTool](../../domain/trends.py),
   [TrendResearchRequest](../../domain/trends.py), [TrendResearchResult](../../domain/trends.py), and
   [TrendResearchError](../../domain/trends.py) (from domain): contracts and models defining the trend research boundary.
3. **CrewAI:** the framework used to define agents, tasks, tools, and their execution.
4. **LLM:** injected into `CrewaiDraftWriter` and `CrewaiTrendResearcher` to power each crew's agent.