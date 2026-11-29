from agents import core, market_research as mr


def test_market_config_valid():
    m = mr.load_market()
    assert len(m["niches"]) >= 35 and {"es", "de", "ja"} <= set(m["languages"])
    assert all(0 < v["rpm_index"] <= 1 for v in m["languages"].values())
    assert len({n["key"] for n in m["niches"]}) == len(m["niches"])


def test_probes():
    w = {"prefix": ["wie"], "suffix": ["anleitung"]}
    q = mr.probes("excel", "de", w)
    assert q[:3] == ["excel", "wie excel", "excel anleitung"] and "excel a" in q
    assert all(" a" not in x[-2:] for x in mr.probes("エクセル", "ja", {"suffix": ["とは"]}))


def test_clean_title():
    assert mr.clean_title("Python (Programmiersprache)") == "python"


def test_score_weights_rpm_and_monetization():
    m = mr.load_market()
    base = dict(breadth=50, pageviews=10000, gap=0.5, monetization=2)
    rows = [dict(base, lang="es", niche="a"), dict(base, lang="de", niche="a"),
            dict(base, lang="en", niche="a"), dict(base, lang="tr", niche="b", breadth=10, pageviews=10, gap=0.0)]
    ranked = mr.score(rows, m)
    assert [r["lang"] for r in ranked][:2] == ["de", "es"]
    assert ranked[0]["value"] == 100 and all(r["lang"] != "en" for r in ranked)
    assert ranked[0]["rpm_usd"] == [3.8, 9.5]


def test_run_end_to_end_with_cache(tmp_path, monkeypatch):
    monkeypatch.setattr(mr, "DATA", tmp_path)
    m = mr.load_market()
    m["niches"] = m["niches"][:2]
    m["settings"]["autocomplete_pause"] = 0
    monkeypatch.setattr(mr, "langlinks", lambda t: {"en": t, "de": t + " DE"})
    monkeypatch.setattr(mr, "lengths", lambda titles, lang: {t: (1000 if lang == "de" else 4000) for t in titles})
    monkeypatch.setattr(mr, "pageviews", lambda t, l, d: 500)
    calls = {"n": 0}

    def ac(q, lang):
        calls["n"] += 1
        return [q + " x", q + " y"]
    monkeypatch.setattr(mr, "autocomplete", ac)
    monkeypatch.setattr(mr.time, "sleep", lambda s: None)
    ranked = mr.run(m, llm=None, langs=["de", "es"])
    assert {r["lang"] for r in ranked} == {"de", "es"}
    de = next(r for r in ranked if r["lang"] == "de")
    assert de["gap"] == 0.75
    es = next(r for r in ranked if r["lang"] == "es")
    assert es["gap"] == 1.0 and es["pageviews"] == 0  # İspanyolca makale yok
    assert (tmp_path / "market" / "report.md").exists()
    n = calls["n"]
    mr.run(m, llm=None, langs=["de", "es"])  # önbellekten, yeni istek yok
    assert calls["n"] == n


def test_estimate_and_cross_language():
    m = mr.load_market()
    rows = [dict(lang="de", niche="a", breadth=40, pageviews=9000, gap=0.5, monetization=3),
            dict(lang="es", niche="a", breadth=20, pageviews=900, gap=0.2, monetization=3),
            dict(lang="en", niche="a", breadth=80, pageviews=90000, gap=0.0, monetization=3)]
    de = mr.score(rows, m)[0]
    assert de["demand_vs_en"] == 0.1 and de["breadth_vs_en"] == 0.5
    # 9000/90 gün = 3000/ay -> x5 x1% = 150 ; x20 x4% = 2400
    assert de["visits_12m"] == [150, 2400]
    assert de["ad_revenue_12m_usd"][1] == round(2400 * 1.5 * 9.5 / 1000)


def test_months_back():
    import datetime as dt
    from agents import topic_scout as ts
    assert ts.months_back(3, dt.date(2026, 2, 15)) == [(2026, 1), (2025, 12), (2025, 11)]


def test_discovered_niches_merge(tmp_path, monkeypatch):
    import yaml
    (tmp_path / "market").mkdir()
    (tmp_path / "market" / "discovered.yaml").write_text(yaml.safe_dump({"niches": [
        {"key": "lego", "en": "lego", "wiki_en": "Lego", "monetization": 3, "group": "oyun", "found_in": {"de": 9}},
        {"key": "excel2", "en": "excel", "wiki_en": "Microsoft Excel", "monetization": 3, "group": "x"}]}))
    monkeypatch.setattr(mr, "DATA", tmp_path)
    base = len(mr.load_market(include_discovered=False)["niches"])
    m = mr.load_market()
    assert len(m["niches"]) == base + 1 and m["niches"][-1]["key"] == "lego" and "found_in" not in m["niches"][-1]


def test_classify_keeps_only_listed_titles():
    from agents import topic_scout as ts

    class Fake:
        def complete_json(self, prompt, system=""):
            return {"topics": [{"title": "Lego", "niche_en": "lego"}, {"title": "Uydurma", "niche_en": "x"}]}
    assert [t["title"] for t in ts.classify(["Lego", "Olaf Scholz"], "Almanca", Fake())] == ["Lego"]


def test_tool_words_cover_all_languages():
    m = mr.load_market(include_discovered=False)
    assert set(m["languages"]) <= set(mr.TOOL_WORDS)
    assert all(len(v) == 7 for v in mr.TOOL_WORDS.values())


def test_report_tool_section(tmp_path, monkeypatch):
    m = mr.load_market(include_discovered=False)
    monkeypatch.setattr(mr, "DATA", tmp_path)
    base = dict(breadth=50, pageviews=10000, gap=0.5, monetization=2, seed="x", samples=[], wiki_title="X",
                wiki_len=1, wiki_len_en=2, group="g")
    rows = [dict(base, lang="es", niche="excel", tool_breadth=40, tool_samples=["excel plantilla"]),
            dict(base, lang="de", niche="excel", tool_breadth=10, tool_samples=["excel vorlage"])]
    mr.write_report(mr.score(rows, m), rows, m)
    rep = (tmp_path / "market" / "report.md").read_text(encoding="utf-8")
    assert "Makale dışı fırsat" in rep and "excel plantilla" in rep


def test_report_from_shards(tmp_path, monkeypatch):
    import json
    monkeypatch.setattr(mr, "DATA", tmp_path)
    d = tmp_path / "market"
    d.mkdir()
    base = dict(breadth=50, pageviews=10000, gap=0.5, monetization=3, seed="x", samples=[], wiki_title="X",
                wiki_len=1, wiki_len_en=2, group="g", date="2026-11-29")
    (d / "cache_es.json").write_text(json.dumps({"es|excel": dict(base, lang="es", niche="excel"), "_links": {}}))
    (d / "cache_de.json").write_text(json.dumps({"de|excel": dict(base, lang="de", niche="excel")}))
    ranked = mr.report_from_shards(mr.load_market(include_discovered=False))
    assert [r["lang"] for r in ranked] == ["de", "es"] and (d / "report.md").exists()
