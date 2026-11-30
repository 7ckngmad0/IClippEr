import pytest
from google.genai import errors

from app.services import llm


class _Resp:
    def __init__(self, text):
        self.text, self.candidates = text, []


class _FakeModels:
    """Scripted generate_content: each model name maps to a list of outcomes (exception or JSON text)."""

    def __init__(self, script):
        self.script, self.calls = script, []

    def generate_content(self, model, contents, config):
        self.calls.append(model)
        outcome = self.script[model].pop(0) if len(self.script[model]) > 1 else self.script[model][0]
        if isinstance(outcome, Exception):
            raise outcome
        return _Resp(outcome)


def _provider(script):
    p = llm.GeminiProvider.__new__(llm.GeminiProvider)
    p.models = ["main", "lite"]
    p.client = type("C", (), {"models": _FakeModels(script)})()
    return p


def _quota(quota_id, delay=None):
    details = [{"quotaId": quota_id}] + ([{"retryDelay": f"{delay}s"}] if delay else [])
    return errors.ClientError(429, {"error": {"code": 429, "message": "You exceeded your current quota", "status": "RESOURCE_EXHAUSTED", "details": details}})


SCHEMA = {"type": "object"}


@pytest.fixture(autouse=True)
def no_sleep(monkeypatch):
    waits = []
    monkeypatch.setattr(llm, "_backoff", lambda attempt, hint=None: waits.append(hint))
    llm._SIDELINED.clear()
    yield waits
    llm._SIDELINED.clear()


def test_zero_or_daily_quota_switches_immediately_and_stays_switched(no_sleep):
    p = _provider({"main": [_quota("GenerateRequestsPerDayPerProjectPerModel-FreeTier")], "lite": ['{"ok": 1}']})
    assert p.complete_json("s", "u", SCHEMA) == {"ok": 1}
    assert p.client.models.calls == ["main", "lite"] and no_sleep == []
    # Later calls skip the exhausted model entirely.
    assert p.complete_json("s", "u", SCHEMA) == {"ok": 1}
    assert p.client.models.calls == ["main", "lite", "lite"]


def test_per_minute_limit_waits_once_using_retry_delay(no_sleep):
    p = _provider({"main": [_quota("GenerateRequestsPerMinutePerProjectPerModel-FreeTier", 23), '{"ok": 2}'], "lite": ['{"no": 0}']})
    assert p.complete_json("s", "u", SCHEMA) == {"ok": 2}
    assert p.client.models.calls == ["main", "main"] and no_sleep == [24.0]


def test_overloaded_model_falls_back_after_two_retries(no_sleep):
    overloaded = errors.ServerError(503, {"error": {"code": 503, "message": "overloaded", "status": "UNAVAILABLE"}})
    p = _provider({"main": [overloaded], "lite": ['{"ok": 3}']})
    assert p.complete_json("s", "u", SCHEMA) == {"ok": 3}
    assert p.client.models.calls == ["main", "main", "main", "lite"]


def test_bad_key_fails_fast_with_clear_message():
    p = _provider({"main": [errors.ClientError(403, {"error": {"code": 403, "message": "denied", "status": "PERMISSION_DENIED"}})], "lite": ['{}']})
    with pytest.raises(llm.LLMError, match="GEMINI_API_KEY"):
        p.complete_json("s", "u", SCHEMA)


def test_all_models_exhausted_raises_retryable():
    p = _provider({"main": [_quota("PerDay")], "lite": [_quota("PerDay")]})
    with pytest.raises(llm.LLMError) as e:
        p.complete_json("s", "u", SCHEMA)
    assert e.value.retryable
