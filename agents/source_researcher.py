"""Kaynak Araştırmacı: birçok dilde güvenilir bilgiyi toplar, alıntı değil olgu notu çıkarır.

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


DEFAULT_LANGS = ["en", "de", "fr", "es", "ja", "pt"]


def queries_for(keyword: str, langs: list[str], tgt: str, llm: LLM) -> dict[str, str]:
    """Arama ifadesini her araştırma diline çevirir (tek LLM çağrısı)."""
    out = {tgt: keyword}
    others = [l for l in langs if l != tgt]
    if not others:
        return out
    try:
        q = llm.complete_json(
            f"Translate this search query into each language code {others}. Keep brand names. "
            f'Return {{"<code>": "<query>"}} only.\nQuery: {keyword}')
        out |= {l: str(q[l]).strip() for l in others if isinstance(q, dict) and str(q.get(l, "")).strip()}
    except Exception as e:
        log.warning("sorgu çevirisi başarısız: %s", e)
    return out


def research(art: Article, cfg: dict, llm: LLM) -> Article:
    """Dünyanın çok konuşulan dillerindeki Vikipedi'den olgu toplar (metin değil, olgu)."""
    tgt = cfg["site"]["language"]
    langs = cfg["site"].get("research_languages") or [cfg["site"].get("source_language", "en")] + DEFAULT_LANGS
    langs = list(dict.fromkeys(langs + [tgt]))
    per_lang = 2 if len(langs) > 3 else 3
    material, sources = [], []
    for lang, query in queries_for(art.keyword, langs, tgt, llm).items():
        try:
            hits = wiki_search(query, lang, per_lang)
        except RuntimeError as e:
            log.warning("arama başarısız (%s): %s", lang, e)
            continue
        for hit in hits:
            text = wiki_extract(hit["title"], lang, chars=4000)
            if text:
                material.append(f"[{lang}] {hit['title']}\n{text}")
                sources.append({"title": hit["title"], "lang": lang,
                                "url": f"https://{lang}.wikipedia.org/wiki/{hit['title'].replace(' ', '_')}",
                                "license": "CC BY-SA 4.0"})
    if not material:
        log.warning("kaynak bulunamadı: %s", art.title)
    out = llm.complete_json(
        f"Topic: {art.title} (search intent: {art.keyword})\n\nSource material in several languages "
        "(use facts from all of them; prefer details that appear in only one language, since they add unique value):\n"
        + "\n---\n".join(material)
        + '\n\nReturn {"facts": ["...30 concise, verifiable facts, steps, numbers relevant to the topic"], '
          '"gaps": ["questions readers likely have that the sources do not answer"]}', SYSTEM)
    art.facts = "\n".join(f"- {f}" for f in out.get("facts", []))
    if out.get("gaps"):
        art.facts += "\n\nBoşluklar (genel bilgiyle doldurulabilir, iddia uydurulmaz):\n" + "\n".join(f"- {g}" for g in out["gaps"])
    art.sources = sources
    art.status = "researched"
    return art
