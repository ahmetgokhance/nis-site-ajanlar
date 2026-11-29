"""Konu Kaşifi: yüksek ödeyen dillerde insanların en çok okuduğu konulardan niş adayı keşfeder.

1. Her hedef dilde (reklam endeksi eşiğin üstünde) Vikipedi'nin son N ayda en çok okunan
   makalelerini çeker (Wikimedia "top" API, ücretsiz).
2. LLM bunlardan blog nişi olabilecek, kalıcı (evergreen), pratik konuları ayıklar:
   kişi, film, haber, yer ve YMYL (sağlık, para, hukuk) konuları elenir.
3. Her aday için İngilizce makale ile uzunluk karşılaştırılır (içerik açığı).
4. Sonuç data/market/discovered.yaml'a yazılır; Pazar Araştırmacı bunları da ölçer.
"""
from __future__ import annotations

import datetime as dt
import time

import yaml

from . import activity
from .core import DATA, LLM, http_get, load_config, log
from .market_research import WIKI, load_market

TOP = "https://wikimedia.org/api/rest_v1/metrics/pageviews/top/{lang}.wikipedia/all-access/{y}/{m:02d}/all-days"
SKIP_PREFIX = ("Special:", "Spezial:", "Especial:", "Spécial:", "Speciale:", "Wikipedia:", "Wikipedia：", "特別:",
               "Portal:", "Datei:", "Archivo:", "Fichier:", "File:", "Help:", "Hilfe:", "Ayuda:")
SYSTEM = "You are a content strategist for niche websites. Respond only in JSON."


def months_back(n: int, today: dt.date | None = None) -> list[tuple[int, int]]:
    d = (today or dt.date.today()).replace(day=1)
    out = []
    for _ in range(n):
        d = (d - dt.timedelta(days=1)).replace(day=1)
        out.append((d.year, d.month))
    return out


def top_articles(lang: str, months: int = 3) -> dict[str, int]:
    views: dict[str, int] = {}
    for y, m in months_back(months):
        try:
            items = http_get(TOP.format(lang=lang, y=y, m=m)).json()["items"][0]["articles"]
        except Exception as e:
            log.warning("top makaleler alınamadı (%s %s-%s): %s", lang, y, m, e)
            continue
        for a in items:
            t = a["article"].replace("_", " ")
            if t.startswith(SKIP_PREFIX) or t in ("Main Page", "Hauptseite", "Wikipedia"):
                continue
            views[t] = views.get(t, 0) + int(a.get("views", 0))
        time.sleep(0.5)
    return views


def en_titles(titles: list[str], lang: str) -> dict[str, str]:
    """Hedef dildeki başlık -> İngilizce Vikipedi başlığı."""
    out: dict[str, str] = {}
    for i in range(0, len(titles), 50):
        try:
            r = http_get(WIKI.format(lang=lang), params={
                "action": "query", "titles": "|".join(titles[i:i + 50]), "prop": "langlinks",
                "lllang": "en", "lllimit": 500, "redirects": 1, "format": "json"})
        except RuntimeError as e:
            log.warning("dil bağlantısı: %s", e)
            continue
        q = r.json().get("query", {})
        back = {n["to"]: n["from"] for n in q.get("normalized", []) + q.get("redirects", [])}
        for p in q.get("pages", {}).values():
            for ll in p.get("langlinks", []):
                src = back.get(p.get("title"), p.get("title"))
                out[src] = ll.get("*") or ll.get("title", "")
        time.sleep(0.3)
    return out


def classify(titles: list[str], lang_name: str, llm: LLM) -> list[dict]:
    keep: list[dict] = []
    for i in range(0, len(titles), 120):
        batch = titles[i:i + 120]
        try:
            out = llm.complete_json(
                f"These are the most-read {lang_name} Wikipedia articles. Pick ONLY those that could anchor an evergreen "
                "how-to / guide niche website with 100+ practical articles (hobbies, crafts, software, tools, home, "
                "garden, pets, cooking, outdoor, games, technology, DIY, learning skills).\n"
                "EXCLUDE: people, films, TV, music artists, sports teams, events, news, places/countries, history, "
                "religion, politics, and anything about health, medicine, diseases, diet, finance, investing, "
                "insurance, law, gambling.\n"
                'Return {"topics": [{"title": "<exact title from list>", "niche_en": "<short English search term>", '
                '"monetization": 1-3, "group": "<one word category>"}]}\n\n' + "\n".join(batch), SYSTEM)
            keep += [t for t in out.get("topics", []) if t.get("title") in batch]
        except Exception as e:
            log.warning("sınıflandırma başarısız: %s", e)
    return keep


def run(min_rpm_index: float = 0.15, per_lang: int = 400, months: int = 3, llm: LLM | None = None) -> list[dict]:
    m = load_market(include_discovered=False)
    llm = llm or LLM.from_config(load_config())
    if not llm.available():
        raise SystemExit("Konu Kaşifi için LLM anahtarı gerekli (GEMINI_API_KEY).")
    known = {n["wiki_en"].lower() for n in m["niches"]}
    found: dict[str, dict] = {}
    for lang, L in m["languages"].items():
        if lang == "en" or L["rpm_index"] < min_rpm_index:
            continue
        with activity.step("topic_scout", "En çok okunan konular tarandı", dil=lang) as s:
            views = top_articles(lang, months)
            top = sorted(views, key=views.get, reverse=True)[:per_lang]
            picks = classify(top, L["name"], llm)
            mapping = en_titles([p["title"] for p in picks], lang)
            added = 0
            for p in picks:
                en = mapping.get(p["title"])
                if not en or en.lower() in known:
                    continue
                key = "".join(ch if ch.isalnum() else "_" for ch in p["niche_en"].lower()).strip("_")[:40]
                rec = found.setdefault(en, {"key": key, "en": p["niche_en"].lower(), "wiki_en": en,
                                            "monetization": int(p.get("monetization", 2)), "group": p.get("group", "keşif"),
                                            "found_in": {}})
                rec["found_in"][lang] = views[p["title"]]
                added += 1
            s.update({"taranan": len(top), "uygun": len(picks), "yeni_aday": added})
    # Birden çok yüksek ödeyen dilde çok okunan konular öne çıkar
    ranked = sorted(found.values(), key=lambda r: (len(r["found_in"]), sum(r["found_in"].values())), reverse=True)
    seen, unique = set(), []
    for r in ranked:
        if r["key"] not in seen:
            seen.add(r["key"])
            unique.append(r)
    out = DATA / "market"
    out.mkdir(parents=True, exist_ok=True)
    (out / "discovered.yaml").write_text(yaml.safe_dump({"niches": unique[:30]}, allow_unicode=True, sort_keys=False),
                                         encoding="utf-8")
    activity.summary(keşfedilen=len(unique), ilk=", ".join(r["en"] for r in unique[:5]))
    log.info("keşfedilen aday: %d", len(unique))
    return unique[:30]
