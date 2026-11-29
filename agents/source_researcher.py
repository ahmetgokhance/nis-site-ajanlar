"""Kaynak Araştırmacı: kaynak dilde güvenilir bilgiyi toplar, alıntı değil olgu notu çıkarır.

Telif için önemli: metin kopyalanmaz. Sadece olgular (sayılar, adımlar, tanımlar)
madde madde not edilir ve kaynak linki saklanır. Yazar ajan bu notlardan özgün metin yazar.
"""
from __future__ import annotations

from .core import LLM, Article, http_get, log

WIKI_API = "https://{lang}.wikipedia.org/w/api.php"
SYSTEM = ("You are a research assistant. Extract verifiable facts as short bullet points in English. "
          "Never copy sentences verbatim. Respond only in JSON.")


def wiki_search(query: str, lang: str, n: int = 3) -> list[dict]:
    r = http_get(WIKI_API.format(lang=lang), params={
        "action": "query", "list": "search", "srsearch": query, "srlimit": n, "format": "json"})
    return r.json().get("query", {}).get("search", [])


def wiki_extract(title: str, lang: str, chars: int = 6000) -> str:
    r = http_get(WIKI_API.format(lang=lang), params={
        "action": "query", "prop": "extracts", "explaintext": 1, "titles": title,
        "redirects": 1, "format": "json"})
    for p in r.json().get("query", {}).get("pages", {}).values():
        return p.get("extract", "")[:chars]
    return ""


def research(art: Article, cfg: dict, llm: LLM) -> Article:
    src = cfg["site"]["source_language"]
    tgt = cfg["site"]["language"]
    material, sources = [], []
    for lang, query in [(src, llm.complete(
            f"Translate this search query to {src}, output only the query: {art.keyword}", temperature=0)), (tgt, art.keyword)]:
        for hit in wiki_search(query.strip(), lang):
            text = wiki_extract(hit["title"], lang)
            if text:
                material.append(text)
                sources.append({"title": hit["title"], "url": f"https://{lang}.wikipedia.org/wiki/{hit['title'].replace(' ', '_')}",
                                "license": "CC BY-SA 4.0"})
    if not material:
        log.warning("kaynak bulunamadı: %s", art.title)
    out = llm.complete_json(
        f"Topic: {art.title} (search intent: {art.keyword})\n\nSource material:\n"
        + "\n---\n".join(material)
        + '\n\nReturn {"facts": ["...30 concise, verifiable facts, steps, numbers relevant to the topic"], '
          '"gaps": ["questions readers likely have that the sources do not answer"]}', SYSTEM)
    art.facts = "\n".join(f"- {f}" for f in out.get("facts", []))
    if out.get("gaps"):
        art.facts += "\n\nBoşluklar (genel bilgiyle doldurulabilir, iddia uydurulmaz):\n" + "\n".join(f"- {g}" for g in out["gaps"])
    art.sources = sources
    art.status = "researched"
    return art
