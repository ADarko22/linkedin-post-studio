from typing import Any, ClassVar, cast

from crewai import Agent, BaseLLM, Crew, Process, Task
from crewai.project import CrewBase, agent, crew, task

from linkedin_post_studio.adapters.ai_workflow.ephemeral_crew import EphemeralCrew


@CrewBase
class WriterCrew:
    """A crew designed to load agents and tasks from YAML files."""

    # Explicitly type class-level config paths / injected dictionaries for Mypy
    agents_config: ClassVar[str | dict[str, Any]] = "config/agents.yaml"
    tasks_config: ClassVar[str | dict[str, Any]] = "config/tasks.yaml"

    def __init__(self, llm: BaseLLM) -> None:
        self._llm = llm

    @agent
    def writer(self) -> Agent:
        config = cast(dict[str, Any], self.agents_config)
        return Agent(
            config=config["writer"],
            max_retry_limit=0,
            max_execution_time=90,
            verbose=True,
            llm=self._llm,
        )

    @task
    def write_post(self) -> Task:
        config = cast(dict[str, Any], self.tasks_config)
        # Bind agent in code rather than tasks.yaml because multiple crews share tasks.yaml
        # and @CrewBase eagerly resolves every task's YAML `agent:` entry on init.
        return Task(config=config["write_post"], agent=self.writer())  # type: ignore[call-arg]

    @crew
    def crew(self) -> Crew:
        return EphemeralCrew(
            agents=[self.writer()],  # type: ignore[call-arg]
            tasks=[self.write_post()],  # type: ignore[call-arg]
            process=Process.sequential,
            verbose=True,
        )
