"""Uçtan uca hat testi: ağ ve LLM sahte, WordPress yok."""
import json

from agents import bus, core, native_editor, pipeline, source_researcher


class FakeLLM:
    def available(self):
        return [1]

    def complete(self, prompt, system="", json_mode=False, temperature=0.7):
        if json_mode:
            if '"facts"' in prompt:
                return json.dumps({"facts": ["Los bonsáis necesitan luz indirecta"], "gaps": []})
            if '"score"' in prompt:
                return json.dumps({"score": 8.5, "issues": []})
            if "meta_title" in prompt:
                return json.dumps({"meta_title": "Bonsái: guía", "meta_description": "Todo sobre el riego."})
        if prompt.startswith(("Revisa este artículo", "Un corrector", "Reescribe solo")):
            return self.body
        if "Escribe un artículo" in prompt:
            self.body = "## Riego\n" + "palabra " * 1300 + "\n[IMAGEN: un bonsái]\n## Preguntas frecuentes\n### ¿Cuándo?\nYa."
            return self.body
        return "bonsai watering"

    def complete_json(self, prompt, system=""):
        return json.loads(self.complete(prompt, system, json_mode=True))


def test_daily_pipeline_without_wordpress(tmp_path, monkeypatch):
    monkeypatch.setattr(core, "DATA", tmp_path)
    monkeypatch.setattr(pipeline, "LLM", type("L", (), {"from_config": staticmethod(lambda cfg: FakeLLM())}))
    monkeypatch.setattr(native_editor, "languagetool", lambda text, lang="es", pause=0: [])
    monkeypatch.setattr(source_researcher, "wiki_search", lambda q, lang, n=3: [{"title": "Bonsai"}])
    monkeypatch.setattr(source_researcher, "wiki_extract", lambda t, lang, chars=6000: "Bonsai text")
    for k in ("WP_URL", "WP_USER", "WP_APP_PASSWORD"):
        monkeypatch.delenv(k, raising=False)
    qpath = tmp_path / "queue.json"
    monkeypatch.setattr(pipeline, "Queue", lambda: core.Queue(qpath))
    q = core.Queue(qpath)
    q.add(core.Article(slug="regar-bonsai", title="Cómo regar un bonsái", keyword="regar bonsái"))
    q.save()

    stats = pipeline.run_daily()

    art = core.Queue(qpath).items[0]
    assert stats["produced"] == 1
    assert art.status == "approved"
    assert art.sources and art.sources[0]["license"] == "CC BY-SA 4.0"
    assert art.images[0]["role"] == "cover" and "pollinations" in art.images[0]["source_url"]
    assert art.meta_title == "Bonsái: guía"
    msgs = bus._load()
    assert {(m["from"], m["to"]) for m in msgs} >= {("writer", "native_editor"), ("seo", "publisher")}


def test_daily_pipeline_records_agent_steps(tmp_path, monkeypatch):
    from agents import activity
    test_daily_pipeline_without_wordpress(tmp_path, monkeypatch)  # kayıtsız çalışma da sorunsuz
    q = core.Queue(tmp_path / "queue.json")
    q.add(core.Article(slug="podar-bonsai", title="Cómo podar un bonsái", keyword="podar bonsái"))
    q.save()
    with activity.run("daily", "Günlük yayın") as r:
        pipeline.run_daily()
    agents = [s["agent"] for s in r.data["steps"]]
    # önce bekleyen onaylı yazı (WordPress yok, atlandı), sonra yeni yazı uçtan uca
    assert agents == ["publisher", "source_researcher", "writer", "native_editor", "editor", "compliance", "image_designer", "seo", "publisher"]
    assert r.data["steps"][4]["details"]["puan"] == 8.5
    assert r.data["steps"][-1]["status"] == "skipped"
    assert r.data["summary"]["üretilen"] == 1


def test_queries_for_multilang():
    class Fake:
        def complete_json(self, prompt, system=""):
            return {"en": "excel pivot table", "de": "excel pivot tabelle", "ja": ""}
    q = source_researcher.queries_for("tabla dinámica excel", ["en", "de", "ja", "es"], "es", Fake())
    assert q == {"es": "tabla dinámica excel", "en": "excel pivot table", "de": "excel pivot tabelle"}
