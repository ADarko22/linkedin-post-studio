import pytest
from crewai import BaseLLM
from pydantic import SecretStr

from linkedin_post_studio.adapters.ai_workflow.llm_factory import (
    DEFAULT_LLM_TIMEOUT_SEC,
    PromptEchoLLM,
    build_llm,
)
from linkedin_post_studio.config import ConfigurationError, LlmSettings


@pytest.fixture
def sample_llm_settings() -> LlmSettings:
    return LlmSettings(
        model="gpt-4o-mini",
        api_key=SecretStr("sk_test_secret-123"),
        temperature=0.7,
        max_tokens=1024,
    )


def test_build_llm_offline_without_settings_returns_prompt_echo_llm():
    llm = build_llm(llm_settings=None, offline=True)
    assert isinstance(llm, PromptEchoLLM)


def test_build_llm_offline_ignores_provided_settings(sample_llm_settings: LlmSettings):
    llm = build_llm(llm_settings=sample_llm_settings, offline=True)
    assert isinstance(llm, PromptEchoLLM)


def test_build_llm_online_without_settings_raises_configuration_error():
    with pytest.raises(
        ConfigurationError, match="LlmSettings not configured in 'online' mode."
    ):
        build_llm(llm_settings=None, offline=False)


def test_build_llm_online_without_api_key_raises_configuration_error():
    default_llm_settings = LlmSettings()
    with pytest.raises(ConfigurationError, match="LLM API key is missing.") as exc_info:
        build_llm(llm_settings=default_llm_settings, offline=False)
    assert exc_info.value.hint is not None
    assert "WRITER_LLM__API_KEY" in exc_info.value.hint

    with pytest.raises(
        ConfigurationError, match="LLM API key is missing."
    ) as custom_exc_info:
        build_llm(
            llm_settings=default_llm_settings,
            offline=False,
            env_var_hint="RESEARCHER_LLM__API_KEY",
        )
    assert custom_exc_info.value.hint is not None
    assert "RESEARCHER_LLM__API_KEY" in custom_exc_info.value.hint


@pytest.mark.parametrize(
    ("model", "expected_provider", "expected_model_id"),
    [
        ("gemini/gemini-3.5-flash-lite", "gemini", "gemini-3.5-flash-lite"),
        ("google/gemini-3.5-flash-lite", "gemini", "gemini-3.5-flash-lite"),
        ("gemini-3.5-flash-lite", "gemini", "gemini-3.5-flash-lite"),
        ("openai/gpt-6.2-sol", "openai", "gpt-6.2-sol"),
        ("anthropic/claude-fable-5-2", "anthropic", "claude-fable-5-2"),
    ],
)
def test_build_llm_online_constructs_supported_providers(
    model: str, expected_provider: str, expected_model_id: str
) -> None:
    settings = LlmSettings(
        model=model,
        api_key=SecretStr("sk-test-secret-123"),
        temperature=0.7,
        max_tokens=1024,
    )

    llm = build_llm(llm_settings=settings, offline=False)

    assert isinstance(llm, BaseLLM)
    assert llm.provider == expected_provider
    assert expected_model_id in llm.model
    assert llm.api_key == "sk-test-secret-123"
    assert llm.temperature == 0.7
    if expected_provider == "gemini":
        assert getattr(llm, "max_output_tokens", None) == 1024
        assert getattr(llm, "client_params", None) == {
            "http_options": {
                "timeout": DEFAULT_LLM_TIMEOUT_SEC * 1000,
                "retry_options": {
                    "attempts": 2,
                    "initial_delay": 1.0,
                    "max_delay": 4.0,
                },
            }
        }
    else:
        assert getattr(llm, "max_tokens", None) == 1024
        assert getattr(llm, "timeout", None) == DEFAULT_LLM_TIMEOUT_SEC


def test_build_llm_ollama_works_without_api_key_and_uses_base_url() -> None:
    default_ollama = build_llm(
        llm_settings=LlmSettings(model="ollama/llama3.2", temperature=0.6),
        offline=False,
    )
    assert isinstance(default_ollama, BaseLLM)
    assert "llama3.2" in default_ollama.model
    assert "11434" in str(getattr(default_ollama, "base_url", ""))

    custom_ollama = build_llm(
        llm_settings=LlmSettings(
            model="ollama/qwen2.5:7b",
            api_key=SecretStr("sk-old-cloud-secret"),
            base_url="http://127.0.0.1:11435",
        ),
        offline=False,
    )
    assert isinstance(custom_ollama, BaseLLM)
    assert "11435" in str(getattr(custom_ollama, "base_url", ""))
    assert getattr(custom_ollama, "api_key", None) != "sk-old-cloud-secret"


@pytest.mark.parametrize(
    "exc",
    [
        ImportError("No module named 'some_provider'"),
        ValueError("Unknown provider route"),
    ],
)
def test_build_llm_translates_provider_init_errors(
    monkeypatch: pytest.MonkeyPatch, exc: Exception
) -> None:
    def _raise_error(*_args: object, **_kwargs: object) -> BaseLLM:
        raise exc

    monkeypatch.setattr(
        "linkedin_post_studio.adapters.ai_workflow.llm_factory.LLM",
        _raise_error,
    )
    settings = LlmSettings(
        model="some-provider/custom-model",
        api_key=SecretStr("sk-test-secret-123"),
    )

    with pytest.raises(
        ConfigurationError,
        match="Unable to initialize LLM for model 'some-provider/custom-model'",
    ) as exc_info:
        build_llm(llm_settings=settings, offline=False)

    assert exc_info.value.hint is not None
    assert exc_info.value.__cause__ is exc
