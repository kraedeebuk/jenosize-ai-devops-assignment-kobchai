from app.database.models import SearchHit
from app.services.answer_provider import (
    MOCK_LABEL,
    NO_SOURCE_MESSAGE,
    PROVIDERS,
    Answer,
    MockAnswerProvider,
    UnknownProviderError,
    build_provider,
)


def test_no_context_says_no_source():
    ans = MockAnswerProvider().answer("q", [])
    assert ans.text == NO_SOURCE_MESSAGE and ans.provider == "mock"


def test_answer_is_labeled_deterministic_and_cites_title():
    hit = SearchHit(
        title="Password Reset Guide", path="p.md", content="Use the reset link.", score=0.9
    )
    p = MockAnswerProvider()
    a1, a2 = p.answer("q", [hit]), p.answer("q", [hit])
    assert a1 == a2
    assert a1.text.startswith(MOCK_LABEL) and "Password Reset Guide" in a1.text


# --- provider switch (LLM_PROVIDER) -------------------------------------------------------


def test_default_provider_is_mock():
    from app.config import Settings

    s = Settings(database_url="postgresql://x", _env_file=None)
    assert s.llm_provider == "mock"
    assert build_provider(s.llm_provider).name == "mock"


def test_unknown_provider_is_rejected_at_settings_load():
    import pytest
    from app.config import Settings
    from pydantic import ValidationError

    with pytest.raises(ValidationError) as e:
        Settings(database_url="postgresql://x", llm_provider="gpt-9000", _env_file=None)
    assert "unknown LLM_PROVIDER" in str(e.value) and "mock" in str(e.value)


def test_unknown_provider_from_env_fails_startup(monkeypatch):
    import pytest
    from app.config import Settings
    from pydantic import ValidationError

    monkeypatch.setenv("DATABASE_URL", "postgresql://x")
    monkeypatch.setenv("LLM_PROVIDER", "openai")
    with pytest.raises(ValidationError):
        Settings(_env_file=None)


def test_build_provider_unknown_lists_choices():
    import pytest

    with pytest.raises(UnknownProviderError, match="supported values: mock"):
        build_provider("nope")


def test_switch_selects_a_registered_provider(monkeypatch):
    """The mechanism works: a registered provider is selected by name (test-only stand-in)."""
    from app.config import Settings

    class EchoProvider:
        name = "echo-test"

        def answer(self, question, context):
            return Answer(f"echo: {question}", self.name)

    monkeypatch.setitem(PROVIDERS, "echo-test", EchoProvider)
    s = Settings(database_url="postgresql://x", llm_provider="Echo-Test", _env_file=None)
    assert s.llm_provider == "echo-test"
    provider = build_provider(s.llm_provider)
    assert provider.answer("hi", []).text == "echo: hi"
    assert provider.answer("hi", []).provider == "echo-test"


def test_ask_endpoint_uses_the_selected_provider(settings, db, monkeypatch):
    """End to end (needs the test database): /ask reports the provider chosen by LLM_PROVIDER."""
    from app.main import create_app
    from conftest import FakeEmbedder
    from fastapi.testclient import TestClient

    class EchoProvider:
        name = "echo-test"

        def answer(self, question, context):
            return Answer(f"echo: {question}", self.name)

    monkeypatch.setitem(PROVIDERS, "echo-test", EchoProvider)
    s = settings.model_copy(update={"llm_provider": "echo-test"})
    with TestClient(create_app(settings=s, embedder=FakeEmbedder(), db=db)) as c:
        body = c.post("/ask", json={"query": "reset password"}).json()
    assert body["provider"] == "echo-test" and body["answer"] == "echo: reset password"
