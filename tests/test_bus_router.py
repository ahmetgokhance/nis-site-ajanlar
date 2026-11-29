import json

from agents import bus, core, native_editor, router
from agents.core import load_config


class PlanLLM:
    def __init__(self, plan):
        self.plan = plan

    def complete_json(self, prompt, system=""):
        self.prompt = prompt
        return self.plan


def _isolate(tmp_path, monkeypatch):
    monkeypatch.setattr(core, "DATA", tmp_path)
    cfg_path = tmp_path / "site.yaml"
    cfg_path.write_text((core.CONFIG_PATH).read_text(encoding="utf-8"), encoding="utf-8")
    monkeypatch.setattr(router, "load_config", lambda: load_config(cfg_path))
    monkeypatch.setattr(router, "save_config", lambda cfg: core.save_config(cfg, cfg_path))
    monkeypatch.setattr(router, "Queue", lambda: core.Queue(tmp_path / "queue.json"))
    return cfg_path


def test_bus_send_reply_inbox(tmp_path, monkeypatch):
    monkeypatch.setattr(core, "DATA", tmp_path)
    m = bus.send("editor", "writer", "kısalt")
    assert bus.inbox("writer")[0]["id"] == m["id"]
    bus.reply(m, "writer", "tamam")
    assert bus.inbox("writer") == []
    msgs = json.loads((tmp_path / "messages.json").read_text(encoding="utf-8"))
    assert msgs[1]["reply_to"] == m["id"] and set(msgs[0]) == {"id", "t", "from", "to", "body", "reply_to", "status", "run_id"}


def test_router_routes_to_multiple_agents(tmp_path, monkeypatch):
    cfg_path = _isolate(tmp_path, monkeypatch)
    llm = PlanLLM({"summary_tr": "Daha kısa yazılar ve günde 3 yazı", "actions": [
        {"agent": "writer", "action": "standing_note", "args": {"note": "Usa frases cortas."}, "message_tr": "kısa cümle"},
        {"agent": "publisher", "action": "set_config", "args": {"path": "limits.posts_per_day", "value": 3}},
        {"agent": "compliance", "action": "block_topic", "args": {"topic": "política"}},
        {"agent": "keyword_analyst", "action": "add_topics", "args": {"titles": ["Cómo podar un bonsái"]}},
        {"agent": "publisher", "action": "set_config", "args": {"path": "llm.providers", "value": "x"}},
    ]})
    out = router.handle("Talimat: kısa yaz", "kime: writer\n\nYazılar kısa olsun, günde 3 yazı", llm)
    cfg = load_config(cfg_path)
    assert cfg["limits"]["posts_per_day"] == 3
    assert "política" in cfg["compliance"]["blocked_topics"]
    assert "Usa frases cortas." in bus.notes_for("writer")
    assert core.Queue(tmp_path / "queue.json").items[0].slug == "como-podar-un-bonsai"
    assert "değiştirilemez" in out
    assert "'writer' ajanına yazdı" in llm.prompt
    msgs = bus._load()
    assert msgs[0]["from"] == "owner" and msgs[0]["to"] == "writer"
    assert all(m["status"] == "done" for m in msgs)


def test_parse_target():
    assert router.parse_target("kime: seo\n\nmeta kısa") == ("seo", "meta kısa")
    assert router.parse_target("kime: otomatik\n\nx")[0] == "otomatik"
    assert router.parse_target("kime: hacker\nx")[0] == "otomatik"
    assert router.parse_target("düz metin") == ("otomatik", "düz metin")


def test_posts_per_day_capped():
    cfg = load_config()
    router.set_config(cfg, "limits.posts_per_day", 50)
    assert cfg["limits"]["posts_per_day"] == cfg["limits"]["max_posts_per_day"]


def test_find_cliches_and_calques():
    style = native_editor.load_style()
    hits = native_editor.find_cliches("En el mundo actual, esto hace sentido. Sumérgete.", style)
    assert "en el mundo actual" in hits and "sumérgete" in hits
    assert any(h.startswith("hace sentido") for h in hits)
    assert native_editor.find_cliches("El bonsái necesita luz.", style) == []
