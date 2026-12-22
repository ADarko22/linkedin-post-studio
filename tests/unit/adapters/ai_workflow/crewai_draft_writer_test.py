from __future__ import annotations

import logging
import socket
from types import SimpleNamespace
from typing import Any

import pytest

from linkedin_post_studio.adapters.ai_workflow import crewai_draft_writer as mod
from linkedin_post_studio.adapters.ai_workflow.crewai_draft_writer import (
    CrewaiDraftWriter,
)
from linkedin_post_studio.adapters.ai_workflow.llm_errors import format_llm_error
from linkedin_post_studio.domain.drafting import DraftGenerationError, DraftRequest
from linkedin_post_studio.domain.post_helpers import markdown_to_unicode


def test_format_llm_error_openai_401_redacts_key_fragment_and_json() -> None:
    exc = RuntimeError(
        "Error code: 401 - {'error': {'message': 'Incorrect API key provided: "
        "sk-proj-****9xYz. You can find your API key at https://platform.openai.com', "
        "'type': 'invalid_request_error', 'code': 'invalid_api_key'}}"
    )
    msg = format_llm_error(exc, model="openai/gpt-6.2-sol")
    assert (
        msg == "Invalid API key for OpenAI (openai/gpt-6.2-sol). "
        "Check your API key in your configuration and make sure it matches the selected provider."
    )
    assert "sk-proj" not in msg
    assert "9xYz" not in msg
    assert "{" not in msg


def test_format_llm_error_anthropic_401() -> None:
    exc = RuntimeError(
        "Error code: 401 - {'type': 'error', 'error': "
        "{'type': 'authentication_error', 'message': 'invalid x-api-key'}}"
    )
    msg = format_llm_error(exc, model="anthropic/claude-sonnet-5-5")
    assert (
        msg == "Invalid API key for Anthropic (anthropic/claude-sonnet-5-5). "
        "Check your API key in your configuration and make sure it matches the selected provider."
    )


def test_format_llm_error_gemini_429_resource_exhausted() -> None:
    exc = RuntimeError(
        "429 RESOURCE_EXHAUSTED. {'error': {'code': 429, "
        "'message': 'You exceeded your current quota', 'status': 'RESOURCE_EXHAUSTED'}}"
    )
    msg = format_llm_error(exc, model="gemini/gemini-3.5-flash-lite")
    assert (
        msg
        == "Rate limit or quota exceeded for Google Gemini (gemini/gemini-3.5-flash-lite). "
        "Wait a moment, try another model in your configuration, or check your provider plan/billing."
    )


def test_format_llm_error_access_denied_and_billing() -> None:
    exc = RuntimeError(
        "Error code: 400 - {'error': {'message': 'Your credit balance is too low'}}"
    )
    msg = format_llm_error(exc, model="anthropic/claude-opus-5-5")
    assert (
        msg == "Access denied for Anthropic (anthropic/claude-opus-5-5). "
        "Check your provider permissions, billing, or model access."
    )


def test_format_llm_error_404_model_not_found() -> None:
    exc = RuntimeError(
        "Error code: 404 - {'error': {'message': 'The model does not exist'}}"
    )
    msg = format_llm_error(exc, model="openai/gpt-nonexistent")
    assert (
        msg == "Model 'openai/gpt-nonexistent' is not available from OpenAI. "
        "Choose another model in your configuration."
    )


def test_format_llm_error_timeout_and_503() -> None:
    assert (
        format_llm_error(TimeoutError("read timed out"), model="gemini/gemini-4-neon")
        == "Google Gemini is temporarily unavailable or timed out. "
        "Please try again in a moment."
    )
    assert (
        format_llm_error(
            RuntimeError("503 Service Unavailable"), model="anthropic/claude-haiku-5-5"
        )
        == "Anthropic is temporarily unavailable or timed out. "
        "Please try again in a moment."
    )
    assert (
        format_llm_error(TimeoutError("timed out"), model="custom/llama3")
        == "The LLM provider is temporarily unavailable or timed out. "
        "Please try again in a moment."
    )
    assert (
        format_llm_error(
            RuntimeError("Server disconnected without sending a response."),
            model="gemini/gemini-3.5-flash-lite",
            operation="Trend research",
        )
        == "Google Gemini is temporarily unavailable or timed out. "
        "Please try again in a moment."
    )


def test_format_llm_error_unauthenticated_and_cause_status_code() -> None:
    msg = format_llm_error(
        RuntimeError("UNAUTHENTICATED: Request had invalid authentication credentials"),
        model="gemini/gemini-3.5-flash-lite",
    )
    assert msg.startswith("Invalid API key for Google Gemini")

    expired_msg = format_llm_error(
        RuntimeError("400 INVALID_ARGUMENT: API_KEY_EXPIRED"),
        model="gemini/gemini-3.5-flash-lite",
    )
    assert expired_msg.startswith("Invalid API key for Google Gemini")

    class _StatusError(Exception):
        def __init__(self, status_code: int) -> None:
            super().__init__("opaque failure")
            self.status_code = status_code

    wrapper = RuntimeError("crew failed")
    wrapper.__cause__ = _StatusError(429)
    assert format_llm_error(wrapper, model="openai/gpt-5.4").startswith(
        "Rate limit or quota exceeded for OpenAI"
    )


def test_format_llm_error_400_numbers_not_misclassified() -> None:
    class _Http400(Exception):
        status_code = 400

    msg_with_attr = format_llm_error(
        _Http400(
            "Error code: 400 - max_tokens: 500 exceeds limit; input has 401 tokens"
        ),
        model="openai/gpt-5.4",
    )
    assert msg_with_attr.startswith("Draft generation failed:")
    assert "Invalid API key" not in msg_with_attr
    assert "temporarily unavailable" not in msg_with_attr

    msg_plain = format_llm_error(
        RuntimeError("400 Bad Request: max_tokens: 500, input has 401 tokens"),
        model="openai/gpt-5.4",
    )
    assert msg_plain.startswith("Draft generation failed:")
    assert "Invalid API key" not in msg_plain
    assert "temporarily unavailable" not in msg_plain


def test_format_llm_error_fallback_redacts_secrets_and_query_keys() -> None:
    gemini_400 = RuntimeError(
        "400 Bad Request for url "
        "'https://generativelanguage.googleapis.com/v1beta/models/gemini:generateContent"
        "?key=AIzaSyDummySecret123456&alt=json' "
        "Authorization: Bearer tok_secret_999 x-api-key: sk-proj-abcd123456"
    )
    msg = format_llm_error(gemini_400, model="gemini/gemini-3.5-flash-lite")
    assert msg.startswith("Draft generation failed:")
    assert "AIzaSyDummySecret123456" not in msg
    assert "tok_secret_999" not in msg
    assert "sk-proj-abcd123456" not in msg
    assert "[REDACTED]" in msg


def test_format_llm_error_fallback_strips_json_and_caps_length() -> None:
    raw_json_only = RuntimeError("{'error': {'nested': {'detail': 'raw wall'}}}")
    assert (
        format_llm_error(raw_json_only, model="custom/my-model")
        == "Draft generation failed for the LLM provider (custom/my-model). "
        "Please try again."
    )

    long_exc = RuntimeError(
        "Unexpected parser failure - {'raw': {'a': 1}} " + ("x" * 260)
    )
    msg = format_llm_error(long_exc, model="openai/gpt-5.4")
    assert "{" not in msg
    assert "\n" not in msg
    assert len(msg) <= 180
    assert msg.endswith("...")


def test_crewai_draft_writer_logs_raw_exception_and_raises_friendly_error(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    class _FailingCrew:
        def __init__(self, _llm: Any) -> None:
            pass

        def crew(self) -> Any:
            return self

        def kickoff(self, *, inputs: dict[str, Any]) -> Any:
            raise RuntimeError("401 invalid_api_key sk-secret-fragment")

    monkeypatch.setattr(mod, "WriterCrew", _FailingCrew)
    writer = CrewaiDraftWriter(SimpleNamespace(model="openai/gpt-6.2-sol"))

    with (
        caplog.at_level(logging.WARNING, logger=mod.__name__),
        pytest.raises(DraftGenerationError) as exc_info,
    ):
        writer.write(DraftRequest(idea="Test idea"))

    assert "Invalid API key for OpenAI (openai/gpt-6.2-sol)" in str(exc_info.value)
    assert "sk-secret-fragment" not in str(exc_info.value)
    assert any(
        "Draft generation failed for model openai/gpt-6.2-sol" in rec.getMessage()
        and rec.exc_info is not None
        for rec in caplog.records
    )


def test_format_llm_error_without_model_and_exception_chain() -> None:
    assert (
        format_llm_error(RuntimeError("404 not found"), model="")
        == "The selected model is not available from the LLM provider. "
        "Choose another model in your configuration."
    )
    assert (
        format_llm_error(RuntimeError("{'raw': 1}"), model="")
        == "Draft generation failed for the LLM provider. Please try again."
    )

    class _CodeError(Exception):
        def __init__(self, code: int) -> None:
            super().__init__("opaque google api error")
            self.code = code

    wrapped_code = RuntimeError("outer failure")
    wrapped_code.__context__ = _CodeError(429)
    assert format_llm_error(
        wrapped_code, model="gemini/gemini-3.5-flash-lite"
    ).startswith("Rate limit or quota exceeded for Google Gemini")

    cause_timeout = RuntimeError("crew wrapper")
    cause_timeout.__cause__ = TimeoutError("socket read timed out")
    assert (
        format_llm_error(cause_timeout, model="openai/gpt-6.2-sol")
        == "OpenAI is temporarily unavailable or timed out. "
        "Please try again in a moment."
    )

    ctx_conn = RuntimeError("crew wrapper")
    ctx_conn.__context__ = ConnectionError("connection reset")
    assert (
        format_llm_error(ctx_conn, model="anthropic/claude-sonnet-5-5")
        == "Could not reach Anthropic. Check your internet connection and try again."
    )


def test_format_llm_error_connectivity_and_dns_failures() -> None:
    dns_err = RuntimeError("request failed")
    dns_err.__cause__ = socket.gaierror(8, "nodename nor servname provided")
    assert (
        format_llm_error(dns_err, model="gemini/gemini-4-neon")
        == "Could not reach Google Gemini. Check your internet connection and try again."
    )

    connect_msg = RuntimeError("ConnectError: Failed to resolve 'api.openai.com'")
    assert (
        format_llm_error(connect_msg, model="openai/gpt-6.2-sol")
        == "Could not reach OpenAI. Check your internet connection and try again."
    )

    ollama_conn = ConnectionRefusedError("Connection refused")
    assert (
        format_llm_error(ollama_conn, model="ollama/llama3.2")
        == "Could not reach Ollama. Make sure Ollama is running locally and try again."
    )

    # An HTTP 503 confirms network reachability, so it stays a provider outage message.
    class _StatusError(RuntimeError):
        status_code = 503

    assert (
        format_llm_error(
            _StatusError("upstream connection error"), model="openai/gpt-6.2-sol"
        )
        == "OpenAI is temporarily unavailable or timed out. Please try again in a moment."
    )


def test_crewai_draft_writer_write_happy_path_and_empty_response(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    captured_inputs: dict[str, Any] = {}

    class _FakeCrew:
        def __init__(self, raw: str) -> None:
            self._raw = raw

        def crew(self) -> Any:
            return self

        def kickoff(self, *, inputs: dict[str, Any]) -> Any:
            captured_inputs.update(inputs)
            return SimpleNamespace(raw=self._raw)

    monkeypatch.setattr(mod, "WriterCrew", lambda _llm: _FakeCrew("  **Bold** idea!  "))
    writer = CrewaiDraftWriter(SimpleNamespace(model="gemini/gemini-3.5-flash-lite"))

    draft = writer.write(DraftRequest(idea="Ship smaller PRs"))
    assert draft.idea == "Ship smaller PRs"
    assert draft.generated_content == markdown_to_unicode("**Bold** idea!")
    assert captured_inputs["idea"] == "Ship smaller PRs"

    monkeypatch.setattr(mod, "WriterCrew", lambda _llm: _FakeCrew("   "))
    with pytest.raises(
        DraftGenerationError,
        match="The model returned an empty draft. Please try again.",
    ):
        writer.write(DraftRequest(idea="Empty case"))


def test_writer_crew_uses_ephemeral_crew_without_sqlite_storage(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from crewai.memory.storage.kickoff_task_outputs_storage import (
        KickoffTaskOutputsSQLiteStorage,
    )

    from linkedin_post_studio.adapters.ai_workflow.ephemeral_crew import EphemeralCrew
    from linkedin_post_studio.adapters.ai_workflow.llm_factory import PromptEchoLLM
    from linkedin_post_studio.adapters.ai_workflow.writer_crew import WriterCrew

    def _forbid_sqlite_init(*_args: Any, **_kwargs: Any) -> None:
        raise AssertionError("CrewAI SQLite task-output storage should not be created")

    monkeypatch.setattr(
        KickoffTaskOutputsSQLiteStorage, "__init__", _forbid_sqlite_init
    )
    crew = WriterCrew(PromptEchoLLM()).crew()
    assert isinstance(crew, EphemeralCrew)
    assert crew._task_output_handler.load() == []
