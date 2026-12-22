from __future__ import annotations

from miniagent.config import Config, safe_user


def test_dotenv_fills_missing_without_overriding_env(tmp_path, monkeypatch):
    monkeypatch.delenv("LLM_API_KEY", raising=False)
    monkeypatch.delenv("STREAM", raising=False)
    monkeypatch.delenv("MAX_STEPS", raising=False)
    monkeypatch.setenv("LLM_MODEL", "env-model")
    env_file = tmp_path / ".env"
    env_file.write_text(
        '# comment\nLLM_API_KEY="sk-from-file"\nLLM_MODEL=file-model\nSTREAM=false\nMAX_STEPS=999\nBAD_LINE\n',
        encoding="utf-8",
    )
    cfg = Config.from_env(env_file)
    assert cfg.api_key == "sk-from-file"
    assert cfg.model == "env-model"
    assert cfg.stream is False
    assert cfg.max_steps == 30


def test_invalid_env_values_fall_back_and_clamp(monkeypatch):
    monkeypatch.setenv("STREAM", "maybe")
    monkeypatch.setenv("MAX_STEPS", "abc")
    monkeypatch.setenv("CONTEXT_BUDGET", "100")
    monkeypatch.setenv("LLM_MODE", "weird")
    monkeypatch.setenv("LLM_PROVIDER", "weird")
    cfg = Config.from_env(".env.not-exist")
    assert cfg.stream is True
    assert cfg.max_steps == 8
    assert cfg.context_budget == 500
    assert cfg.mode == "auto"
    assert cfg.llm_provider == "openai"


def test_masked_key():
    assert Config(api_key="").masked_key() == "(未设置)"
    assert Config(api_key="short").masked_key() == "****"
    assert Config(api_key="sk-1234567890abcd").masked_key() == "sk-****abcd"


def test_safe_user_strips_path_characters():
    assert safe_user("../../evil") == "evil"
    assert safe_user("..\\..\\evil") == "evil"
    assert safe_user("小明") == "小明"
    assert safe_user("") == "default"
    assert len(safe_user("a" * 100)) == 40
