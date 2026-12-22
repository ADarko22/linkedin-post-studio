from typing import Any

from crewai import LLM, BaseLLM, Task
from crewai.agents.agent_builder.base_agent import BaseAgent
from crewai.tools import BaseTool
from crewai.utilities.types import LLMMessage
from pydantic import BaseModel

from linkedin_post_studio.config import (
    ConfigurationError,
    LlmSettings,
    resolve_llm_provider,
)

DEFAULT_LLM_TIMEOUT_SEC = 45
_GEMINI_RETRY_OPTIONS: dict[str, int | float] = {
    "attempts": 2,
    "initial_delay": 1.0,
    "max_delay": 4.0,
}


def build_llm(
    llm_settings: LlmSettings | None,
    offline: bool = False,
    *,
    env_var_hint: str = "WRITER_LLM__API_KEY",
) -> BaseLLM:
    if offline:
        return PromptEchoLLM()

    if llm_settings is None:
        raise ConfigurationError(
            "LlmSettings not configured in 'online' mode.",
            hint="Add the appropriate section to config.toml.",
        )

    api_key = llm_settings.api_key.get_secret_value().strip()
    if llm_settings.requires_api_key and not api_key:
        raise ConfigurationError(
            "LLM API key is missing.",
            hint=f"Configure your API key in your configuration or set {env_var_hint}.",
        )

    provider = resolve_llm_provider(llm_settings.model)
    # CrewAI's native Gemini provider uses `max_output_tokens` and ignores `timeout`,
    # requiring `client_params.http_options` to bound both request timeout and SDK retries.
    provider_kwargs: dict[str, Any] = (
        {
            "max_output_tokens": llm_settings.max_tokens,
            "client_params": {
                "http_options": {
                    "timeout": DEFAULT_LLM_TIMEOUT_SEC * 1000,
                    "retry_options": dict(_GEMINI_RETRY_OPTIONS),
                }
            },
        }
        if provider is not None and provider.id == "gemini"
        else {
            "max_tokens": llm_settings.max_tokens,
            "timeout": DEFAULT_LLM_TIMEOUT_SEC,
        }
    )
    if base_url := llm_settings.resolved_base_url:
        provider_kwargs["base_url"] = base_url
    try:
        # CrewAI raises ImportError on missing extras and ValueError on unknown routes.
        # Never forward a previously saved cloud API key from secrets.toml to local providers (e.g. Ollama).
        return LLM(
            model=llm_settings.model,
            api_key=(api_key or None) if llm_settings.requires_api_key else None,
            temperature=llm_settings.temperature,
            **provider_kwargs,
        )
    except (ImportError, ValueError) as exc:
        raise ConfigurationError(
            f"Unable to initialize LLM for model '{llm_settings.model}': {exc}",
            hint=(
                "Verify the <provider>/<model> ID or install the required "
                "CrewAI provider extra."
            ),
        ) from exc


class PromptEchoLLM(BaseLLM):
    def __init__(self, model: str = "fake-model"):
        super().__init__(model=model, temperature=0)

    def call(
        self,
        messages: str | list[LLMMessage],
        tools: list[dict[str, BaseTool]] | None = None,
        callbacks: list[Any] | None = None,
        available_functions: dict[str, Any] | None = None,
        from_task: Task | None = None,
        from_agent: BaseAgent | None = None,
        response_model: type[BaseModel] | None = None,
    ) -> str | Any:

        if isinstance(messages, str):
            captured_call = [f"Prompt #1 - role: user\n{messages}"]
        else:
            captured_call = [
                f"Prompt #{idx + 1} - role: {msg.get('role')}\n{msg.get('content')}"
                for idx, msg in enumerate(messages)
            ]

        echo_response = "\n\n".join(captured_call)

        return echo_response

    def get_context_window_size(self) -> int:
        return 8192
