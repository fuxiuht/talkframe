import json
from pathlib import Path

import pytest

from talkframe import cloud, media, plan, writing


def spec():
    return plan.load(Path(__file__).resolve().parents[1] / "examples/lesson.json")


@pytest.fixture
def job(tmp_path):
    return plan.create(spec(), tmp_path / "task")


def test_plan(job):
    assert plan.read(job) == spec()
    with pytest.raises(FileExistsError):
        plan.create(spec(), job)
    (job / "plan.json").write_text("{}")
    with pytest.raises(ValueError):
        plan.read(job)


@pytest.mark.parametrize(
    "edit", [{"starts": [1]}, {"seconds": 31}, {"lines": ["{}"]}, {"scene": "bad"}]
)
def test_bad_spec(edit):
    with pytest.raises(ValueError):
        plan.validate(spec() | edit)


def test_timing():
    s = spec()
    s["starts"] = list(range(len(s["lines"])))
    text = media.captions(plan.validate(s), False)
    assert "AI 数字人" in text and "4AA2D3" in text and "0:00:30.00" in text
    assert "AI 数字人" not in media.captions(s, True)


def test_no_payment(job, monkeypatch):
    monkeypatch.setattr(cloud, "request", lambda *x: pytest.fail("network"))
    with pytest.raises(ValueError):
        cloud.voice(job, None, True, False)
    with pytest.raises(ValueError):
        cloud.submit(job, None, None, None, False, True, 100)
    assert not list(job.glob("*.lock"))


def test_budget_and_retry(job, monkeypatch):
    p = job / "p.jpg"
    p.write_bytes(bytes([255, 216, 255]))
    monkeypatch.setattr(cloud, "wav", lambda f: 29)
    monkeypatch.setattr(cloud, "quote", lambda j: {"points": 100, "available": "101"})
    calls = []

    def req(url, body, *a):
        calls.append(url)
        if url.endswith("assets"):
            return {"asset_id": "a"}
        assert body["model"] == plan.MODEL and len(body["inputs"]) == 3
        return {"id": "task1"}

    monkeypatch.setattr(cloud, "request", req)
    with pytest.raises(ValueError):
        cloud.submit(job, p, p, p, True, True, 99)
    assert not calls
    cloud.submit(job, p, p, p, True, True, 100)
    with pytest.raises(ValueError):
        cloud.submit(job, p, p, p, True, True, 100)
    assert len(calls) == 4
    assert json.loads((job / "task.json").read_text())["id"] == "task1"


def test_one_shot(job):
    cloud.reserve(job, "voice")
    with pytest.raises(ValueError):
        cloud.reserve(job, "voice")


def test_model(tmp_path):
    with pytest.raises(ValueError):
        writing.draft("测试", "other", tmp_path / "result")
