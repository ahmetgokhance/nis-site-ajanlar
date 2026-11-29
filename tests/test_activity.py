"""Faaliyet kaydı: çalışmalar ve adımlar data/runs altına yazılmalı."""
import json

import pytest

from agents import activity, core, status


def test_run_records_steps_and_index(tmp_path, monkeypatch):
    monkeypatch.setattr(core, "DATA", tmp_path)
    with activity.run("daily", "Günlük yayın") as r:
        with activity.step("writer", "Yazı yazıldı", yazı="Bonsái") as s:
            core.log.warning("küçük sorun")
            s["kelime"] = 1300
        with activity.step("editor", "Kalite puanı verildi") as s:
            s["_status"] = "warning"
        activity.summary(yayınlanan=1)
    data = json.loads((tmp_path / "runs" / f"{r.data['id']}.json").read_text(encoding="utf-8"))
    assert data["status"] == "success"
    assert [s["agent"] for s in data["steps"]] == ["writer", "editor"]
    assert data["steps"][0]["details"] == {"yazı": "Bonsái", "kelime": 1300}
    assert data["steps"][1]["status"] == "warning"
    assert any(e["msg"] == "küçük sorun" and e["agent"] == "writer" and e["level"] == "warning" for e in data["events"])
    index = json.loads((tmp_path / "runs" / "index.json").read_text(encoding="utf-8"))
    assert index[0]["id"] == data["id"] and index[0]["summary"] == {"yayınlanan": 1}
    assert index[0]["agents"] == ["editor", "writer"]


def test_failed_step_marks_run_error(tmp_path, monkeypatch):
    monkeypatch.setattr(core, "DATA", tmp_path)
    with pytest.raises(ValueError):
        with activity.run("plan", "İçerik takvimi"):
            with activity.step("keyword_analyst", "Takvim"):
                raise ValueError("kota doldu")
    index = json.loads((tmp_path / "runs" / "index.json").read_text(encoding="utf-8"))
    assert index[0]["status"] == "error" and "kota doldu" in index[0]["error"]
    assert index[0]["failed_steps"] == 1


def test_step_without_run_is_noop():
    with activity.step("seo", "SEO") as s:
        s["x"] = 1
    assert activity.current() is None


def test_status_cli(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(core, "DATA", tmp_path)
    with activity.run("daily", "Günlük yayın") as r:
        with activity.step("publisher", "Yayınlandı", adres="https://ornek.com/a"):
            pass
    status.main([])
    assert "Günlük yayın" in capsys.readouterr().out
    status.main([r.data["id"]])
    out = capsys.readouterr().out
    assert "[Yayıncı] Yayınlandı" in out and "https://ornek.com/a" in out


def test_agent_messages_recorded(tmp_path, monkeypatch):
    monkeypatch.setattr(core, "DATA", tmp_path)
    with activity.run("daily", "Günlük yayın") as r:
        activity.message("editor", "writer", "Giriş paragrafını kısalt", yazı="Bonsái")
    assert r.data["messages"][0]["from"] == "editor" and r.data["messages"][0]["yazı"] == "Bonsái"
    assert any(e["agent"] == "editor" and "Yazar" in e["msg"] for e in r.data["events"])
    index = json.loads((tmp_path / "runs" / "index.json").read_text(encoding="utf-8"))
    assert index[0]["messages"] == 1


def test_redact_hides_keys(monkeypatch):
    monkeypatch.setenv("GEMINI_API_KEY", "AIzaSyFAKEFAKEFAKE123")
    msg = "503 for url: https://x/models/m:generateContent?key=AIzaSyFAKEFAKEFAKE123&alt=1 token=abc"
    out = activity.redact({"a": [msg]})["a"][0]
    assert "AIzaSy" not in out and "abc" not in out and "key=***" in out
