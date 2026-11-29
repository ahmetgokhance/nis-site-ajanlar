import json

from agents import ad_placement, compliance, editor, niche_researcher, seo
from agents.core import Article, Queue, load_config, parse_json, slugify
from agents.publisher import render_html


def test_config_loads():
    cfg = load_config()
    assert cfg["site"]["language"] == "es"
    assert len(cfg["niche_research"]["candidates"]) >= 20


def test_slugify_spanish():
    assert slugify("¿Cómo regar un bonsái en invierno?") == "como-regar-un-bonsai-en-invierno"


def test_parse_json_fenced():
    assert parse_json('```json\n{"a": 1}\n```') == {"a": 1}
    assert parse_json('Sure: {"b": [1,2]}') == {"b": [1, 2]}


def test_content_gap():
    assert niche_researcher.content_gap(2000, 10000) == 0.8
    assert niche_researcher.content_gap(12000, 10000) == 0.0
    assert niche_researcher.content_gap(100, 0) == 0.0


def test_score_ranks_gap_and_demand():
    rows = [
        {"niche": "a", "breadth": 10, "pageviews_90d": 1000, "gap": 0.1},
        {"niche": "b", "breadth": 80, "pageviews_90d": 100000, "gap": 0.7},
        {"niche": "c", "breadth": 40, "pageviews_90d": 10000, "gap": 0.4},
    ]
    ranked = niche_researcher.score(rows)
    assert [r["niche"] for r in ranked] == ["b", "c", "a"]
    assert ranked[0]["score"] == round(100 * (0.35 + 0.30 + 0.35 * 0.7), 1)


def test_blocked_topics():
    cfg = load_config()
    assert niche_researcher.is_blocked("mejor seguro de coche", cfg["compliance"]["blocked_topics"])
    assert not niche_researcher.is_blocked("bonsái para principiantes", cfg["compliance"]["blocked_topics"])


def test_queue_roundtrip(tmp_path):
    q = Queue(tmp_path / "q.json")
    assert q.add(Article(slug="x", title="X", keyword="x"))
    assert not q.add(Article(slug="x", title="X2", keyword="x2"))
    q.save()
    q2 = Queue(tmp_path / "q.json")
    assert q2.items[0].title == "X"


def test_compliance_flags_ai_disclosure_and_ymyl():
    cfg = load_config()
    art = Article(slug="s", title="Mejor seguro para tu casa", keyword="k",
                  body_md="Como una IA, no puedo opinar.")
    problems = compliance.check(art, cfg)
    assert any("YMYL" in p for p in problems)
    assert any("yapay" in p for p in problems)


def test_compliance_flags_verbatim_copy():
    cfg = load_config()
    sentence = "the bonsai should be watered whenever the top layer of soil feels dry to the touch"
    art = Article(slug="s", title="Bonsái", keyword="k", facts=f"- {sentence}.",
                  body_md=f"Intro. {sentence}. Fin.")
    assert any("alıntı" in p for p in compliance.check(art, cfg))


def test_editor_rejects_short_without_llm():
    cfg = load_config()
    art = Article(slug="s", title="t", keyword="k", body_md="corto " * 50)
    score, notes = editor.review(art, cfg, llm=None)
    assert score < cfg["limits"]["min_quality_score"]


def test_faq_schema():
    md = "## Intro\ntexto\n## Preguntas frecuentes\n### ¿Cuándo?\nEn primavera.\n### ¿Dónde?\nAl sol.\n## Conclusión\nfin"
    out = seo.faq_schema(md)
    data = json.loads(out.split(">", 1)[1].rsplit("</", 1)[0])
    assert [q["name"] for q in data["mainEntity"]] == ["¿Cuándo?", "¿Dónde?"]


def test_internal_links(tmp_path):
    q = Queue(tmp_path / "q.json")
    q.add(Article(slug="riego", title="Riego", keyword="regar un bonsái", status="published", url="https://s/riego"))
    art = Article(slug="new", title="N", keyword="n", body_md="Aprende a regar un bonsái correctamente.")
    assert "[regar un bonsái](https://s/riego)" in seo.add_internal_links(art, q)


def test_ads_inserted_only_with_client():
    html = "<p>a</p><h2>Uno</h2><p>b</p><h2>Dos</h2><p>c</p><h2>Preguntas frecuentes</h2><p>d</p>"
    assert ad_placement.insert_ads(html, client="", slot="") == html
    out = ad_placement.insert_ads(html, client="ca-pub-123", slot="456", min_words=0)
    assert out.count('data-ad-slot="456"') == 2
    assert ad_placement.insert_ads(html, client="ca-pub-123", slot="456") == html  # 500 kelimeden kısa
    long = html.replace("<p>b</p>", "<p>" + "palabra " * 600 + "</p>")
    assert ad_placement.insert_ads(long, client="ca-pub-123", slot="456").count('data-ad-slot="456"') == 1
    assert out.index("adsbygoogle") < out.index("<h2>Dos</h2>")
    assert ad_placement.ads_txt_line("ca-pub-123") == "google.com, pub-123, DIRECT, f08c47fec0942fa0"


def test_render_html_removes_unplaced_markers(monkeypatch):
    monkeypatch.delenv("ADSENSE_CLIENT", raising=False)
    art = Article(slug="s", title="t", keyword="k", body_md="## A\ntexto\n\n[IMAGEN: un bonsái]\n\n| a | b |\n|---|---|\n| 1 | 2 |")
    html = render_html(art, {})
    assert "IMAGEN" not in html and "<table>" in html


def test_wiki_failure_does_not_crash(monkeypatch):
    def boom(*a, **k):
        raise RuntimeError("HTTP 429")
    monkeypatch.setattr(niche_researcher, "http_get", boom)
    assert niche_researcher.wiki_length("Bonsai", "en") == -1
    assert niche_researcher.content_gap(-1, 5000) == 0.0
    assert niche_researcher.wiki_pageviews("Bonsai", "es") == 0


def test_run_skips_failing_candidate(tmp_path, monkeypatch):
    cfg = load_config()
    cfg["niche_research"]["candidates"] = cfg["niche_research"]["candidates"][:2]
    calls = {"n": 0}

    def breadth(seed, lang, mods, pause=1.0):
        calls["n"] += 1
        if calls["n"] == 1:
            raise ValueError("bozuk yanıt")
        return 5, ["a", "b"]
    monkeypatch.setattr(niche_researcher, "demand_breadth", breadth)
    monkeypatch.setattr(niche_researcher, "wiki_length", lambda t, l: 1000)
    monkeypatch.setattr(niche_researcher, "wiki_pageviews", lambda t, l: 10)
    monkeypatch.setattr(niche_researcher, "DATA", tmp_path)
    monkeypatch.setattr(niche_researcher.time, "sleep", lambda s: None)
    rows = niche_researcher.run(cfg)
    assert len(rows) == 1 and (tmp_path / "niche_report.md").exists()


def test_pick_gemini_model():
    from agents.core import pick_gemini_model
    names = ["gemini-2.5-flash-lite", "gemini-3.0-flash", "gemini-3.1-flash-preview", "gemini-3.0-pro",
             "gemini-3.0-flash-image", "text-embedding-004"]
    assert pick_gemini_model(names, "gemini-2.5-flash") == "gemini-3.0-flash"
    assert pick_gemini_model(names + ["gemini-2.5-flash"], "gemini-2.5-flash") == "gemini-2.5-flash"
    assert pick_gemini_model(["gemini-3.1-flash-preview"], "x") == "gemini-3.1-flash-preview"


def test_workflows_are_valid_yaml():
    import pathlib
    import yaml
    for f in pathlib.Path(".github/workflows").glob("*.yml"):
        assert "jobs" in yaml.safe_load(f.read_text(encoding="utf-8")), f


def test_gemini_skips_404_models(monkeypatch):
    import os
    from agents import core

    class R:
        def __init__(self, code, data=None):
            self.status_code, self._d = code, data or {}

        def json(self):
            return self._d

        def raise_for_status(self):
            if self.status_code >= 400:
                raise RuntimeError(self.status_code)

    calls = []
    monkeypatch.setenv("GEMINI_API_KEY", "x")
    monkeypatch.setattr(core.requests, "get", lambda *a, **k: R(200, {"models": [
        {"name": "models/gemini-2.5-flash", "supportedGenerationMethods": ["generateContent"]},
        {"name": "models/gemini-3.0-flash", "supportedGenerationMethods": ["generateContent"]}]}))

    def post(url, **k):
        calls.append(url)
        return R(404) if "2.5" in url else R(200, {"candidates": [{"content": {"parts": [{"text": "ok"}]}}]})
    monkeypatch.setattr(core.requests, "post", post)
    llm = core.LLM(providers=[{"name": "gemini", "model": "gemini-2.5-flash", "env_key": "GEMINI_API_KEY"}], min_interval=0)
    assert llm.complete("hola") == "ok"
    assert llm.complete("hola") == "ok"
    assert sum("2.5" in c for c in calls) == 1  # kapalı model bir daha denenmez
