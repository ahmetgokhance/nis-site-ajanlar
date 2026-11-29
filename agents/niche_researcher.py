"""Niş Araştırmacı ajan.

Her aday niş için üç ücretsiz sinyal toplar ve puanlar:
  1. Talep genişliği: Google otomatik tamamlamanın hedef dilde verdiği farklı arama sayısı.
  2. Talep hacmi: hedef dil Wikipedia sayfasının son 90 gündeki görüntülenmesi.
  3. İçerik açığı: hedef dil Wikipedia makalesinin kaynak dildekine göre ne kadar kısa olduğu.

Çıktı: data/niche_report.json ve data/niche_report.md
"""
from __future__ import annotations

import datetime as dt
import json
import math
import time
from urllib.parse import quote

from . import activity
from .core import DATA, http_get, load_config, log

AUTOCOMPLETE = "https://suggestqueries.google.com/complete/search"
WIKI_API = "https://{lang}.wikipedia.org/w/api.php"
PAGEVIEWS = ("https://wikimedia.org/api/rest_v1/metrics/pageviews/per-article/"
             "{lang}.wikipedia/all-access/user/{title}/daily/{start}/{end}")


def autocomplete(query: str, lang: str) -> list[str]:
    r = http_get(AUTOCOMPLETE, params={"client": "firefox", "hl": lang, "q": query})
    data = r.json()
    return [s for s in data[1] if isinstance(s, str)]


def demand_breadth(seed: str, lang: str, modifiers: list[str], pause: float = 1.0) -> tuple[int, list[str]]:
    found: set[str] = set()
    for q in [seed] + [f"{m} {seed}" for m in modifiers] + [f"{seed} {m}" for m in modifiers[:3]]:
        try:
            found.update(autocomplete(q, lang))
        except RuntimeError as e:
            log.warning("otomatik tamamlama hatası: %s", e)
        time.sleep(pause)
    return len(found), sorted(found)


def wiki_length(title: str, lang: str) -> int:
    """Makale uzunluğu (bayt). Hata olursa -1 (bilinmiyor)."""
    try:
        r = http_get(WIKI_API.format(lang=lang), params={
            "action": "query", "titles": title, "prop": "info", "redirects": 1, "format": "json"})
    except RuntimeError as e:
        log.warning("wikipedia uzunluk alınamadı (%s/%s): %s", lang, title, e)
        return -1
    pages = r.json().get("query", {}).get("pages", {})
    for p in pages.values():
        return int(p.get("length", 0))
    return 0


def wiki_pageviews(title: str, lang: str, days: int = 90) -> int:
    end = dt.date.today() - dt.timedelta(days=1)
    start = end - dt.timedelta(days=days)
    url = PAGEVIEWS.format(lang=lang, title=quote(title.replace(" ", "_"), safe=""),
                           start=start.strftime("%Y%m%d"), end=end.strftime("%Y%m%d"))
    try:
        items = http_get(url).json().get("items", [])
    except RuntimeError:
        return 0
    return sum(i.get("views", 0) for i in items)


def content_gap(len_target: int, len_source: int) -> float:
    """0 = hedef dilde kaynak kadar içerik var, 1 = hiç yok. Veri yoksa 0 (temkinli)."""
    if len_source <= 0 or len_target < 0:
        return 0.0
    return round(max(0.0, 1.0 - len_target / len_source), 3)


def score(rows: list[dict]) -> list[dict]:
    """Sinyalleri 0-1 aralığına çekip ağırlıklı toplam alır."""
    def norm(vals):
        lo, hi = min(vals), max(vals)
        return [0.0 if hi == lo else (v - lo) / (hi - lo) for v in vals]

    if not rows:
        return rows
    pv = norm([math.log10(1 + r["pageviews_90d"]) for r in rows])
    br = norm([r["breadth"] for r in rows])
    for r, p, b in zip(rows, pv, br):
        r["score"] = round(100 * (0.35 * p + 0.30 * b + 0.35 * r["gap"]), 1)
    return sorted(rows, key=lambda r: r["score"], reverse=True)


def is_blocked(text: str, blocked: list[str]) -> bool:
    t = text.lower()
    return any(b in t for b in blocked)


def run(cfg: dict | None = None, limit: int | None = None) -> list[dict]:
    cfg = cfg or load_config()
    lang, src = cfg["site"]["language"], cfg["site"]["source_language"]
    nr = cfg["niche_research"]
    blocked = cfg["compliance"]["blocked_topics"]
    rows = []
    for c in nr["candidates"][:limit]:
        seed = c[lang] if lang in c else c["es"]
        if is_blocked(seed, blocked):
            continue
        log.info("araştırılıyor: %s", seed)
        try:
            with activity.step("niche_researcher", "Niş incelendi", niş=seed) as s:
                breadth, sugg = demand_breadth(seed, lang, nr["modifiers"])
                lt, ls = wiki_length(c[f"wiki_{lang}"], lang), wiki_length(c[f"wiki_{src}"], src)
                row = {
                    "niche": seed, "en": c["en"], "breadth": breadth,
                    "pageviews_90d": wiki_pageviews(c[f"wiki_{lang}"], lang),
                    "wiki_len_target": lt, "wiki_len_source": ls, "gap": content_gap(lt, ls),
                    "sample_queries": sugg[:15],
                }
                s.update({"otomatik_tamamlama": breadth, "görüntülenme_90g": row["pageviews_90d"],
                          "içerik_açığı": f"%{round(100 * row['gap'])}"})
            time.sleep(1)
        except Exception as e:  # tek niş hatası tüm araştırmayı düşürmesin
            log.warning("niş atlandı (%s): %s", seed, e)
            continue
        rows.append(row)
    rows = [r for r in score(rows)]
    write_report(rows, lang)
    activity.summary(incelenen_niş=len(rows), en_iyi=rows[0]["niche"] if rows else "",
                     en_iyi_puan=rows[0]["score"] if rows else 0)
    return rows


def write_report(rows: list[dict], lang: str) -> None:
    DATA.mkdir(exist_ok=True)
    (DATA / "niche_report.json").write_text(json.dumps(rows, ensure_ascii=False, indent=1), encoding="utf-8")
    lines = [f"# Niş araştırma raporu ({lang})", "", f"Tarih: {dt.date.today().isoformat()}", "",
             "Puan = %35 talep hacmi (Wikipedia görüntülenme) + %30 talep genişliği (Google otomatik tamamlama) "
             "+ %35 içerik açığı (hedef dil makalesinin kaynak dile göre eksikliği).", "",
             "| Sıra | Niş | Puan | Otomatik tamamlama | 90 gün görüntülenme | İçerik açığı |",
             "| --- | --- | --- | --- | --- | --- |"]
    for i, r in enumerate(rows, 1):
        lines.append(f"| {i} | {r['niche']} | {r['score']} | {r['breadth']} | {r['pageviews_90d']:,} | %{round(100*r['gap'])} |")
    lines += ["", "## İlk 5 nişte örnek aramalar", ""]
    for r in rows[:5]:
        lines.append(f"**{r['niche']}:** " + "; ".join(r["sample_queries"][:10]))
        lines.append("")
    (DATA / "niche_report.md").write_text("\n".join(lines), encoding="utf-8")
