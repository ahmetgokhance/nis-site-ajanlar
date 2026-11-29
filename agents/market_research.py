"""Pazar Araştırmacı: niş x dil matrisini ölçer.

Her (niş, dil) çifti için:
  talep genişliği  Google otomatik tamamlamanın o dilde verdiği farklı arama sayısı
  talep hacmi      o dildeki Vikipedi sayfasının son 90 gün görüntülenmesi
  içerik açığı     o dildeki Vikipedi makalesinin İngilizcesine göre eksikliği
  reklam değeri    dilin ABD'ye göre reklam endeksi (config/market.yaml)
  para kazanma     nişin affiliate ve dijital ürün potansiyeli (1-3)

Sonuçlar data/market/ altına yazılır. Ara sonuçlar önbelleğe alındığı için
yarıda kalan bir çalışma kaldığı yerden devam eder.
"""
from __future__ import annotations

import datetime as dt
import json
import math
import re
import string
import time
from pathlib import Path
from urllib.parse import quote

import yaml

from . import activity
from .core import DATA, LLM, ROOT, http_get, log
from .niche_researcher import autocomplete

CONFIG = ROOT / "config" / "market.yaml"
WIKI = "https://{lang}.wikipedia.org/w/api.php"
PV = ("https://wikimedia.org/api/rest_v1/metrics/pageviews/per-article/"
      "{lang}.wikipedia/all-access/user/{title}/daily/{start}/{end}")
CACHE_DAYS = 14


def out_dir() -> Path:
    d = DATA / "market"
    d.mkdir(parents=True, exist_ok=True)
    return d


def load_market(path: Path = CONFIG, include_discovered: bool = True) -> dict:
    """Pazar ayarları. Konu Kaşifi'nin bulduğu adaylar (data/market/discovered.yaml) da eklenir."""
    with open(path, encoding="utf-8") as f:
        m = yaml.safe_load(f)
    disc = DATA / "market" / "discovered.yaml"
    if include_discovered and disc.exists():
        known = {n["key"] for n in m["niches"]} | {n["wiki_en"].lower() for n in m["niches"]}
        for n in (yaml.safe_load(disc.read_text(encoding="utf-8")) or {}).get("niches", []):
            if n["key"] not in known and n["wiki_en"].lower() not in known:
                m["niches"].append({k: n[k] for k in ("key", "en", "wiki_en", "monetization", "group")} | {"discovered": True})
                known |= {n["key"], n["wiki_en"].lower()}
    return m


# ------------------------------------------------------------ Vikipedi

def langlinks(title_en: str) -> dict[str, str]:
    r = http_get(WIKI.format(lang="en"), params={
        "action": "query", "titles": title_en, "prop": "langlinks", "lllimit": 500,
        "redirects": 1, "format": "json"})
    out = {}
    for p in r.json().get("query", {}).get("pages", {}).values():
        if "missing" in p:
            return {}
        out["en"] = p.get("title", title_en)
        for ll in p.get("langlinks", []):
            out[ll["lang"]] = ll.get("*") or ll.get("title", "")
    return out


def lengths(titles: list[str], lang: str) -> dict[str, int]:
    """En fazla 50 başlık için makale uzunluğu (bayt)."""
    res: dict[str, int] = {}
    for i in range(0, len(titles), 50):
        r = http_get(WIKI.format(lang=lang), params={
            "action": "query", "titles": "|".join(titles[i:i + 50]), "prop": "info", "format": "json"})
        q = r.json().get("query", {})
        norm = {n["to"]: n["from"] for n in q.get("normalized", [])}
        for p in q.get("pages", {}).values():
            t = norm.get(p.get("title"), p.get("title"))
            res[t] = int(p.get("length", 0))
        time.sleep(0.3)
    return res


def pageviews(title: str, lang: str, days: int) -> int:
    end = dt.date.today() - dt.timedelta(days=1)
    start = end - dt.timedelta(days=days)
    url = PV.format(lang=lang, title=quote(title.replace(" ", "_"), safe=""),
                    start=start.strftime("%Y%m%d"), end=end.strftime("%Y%m%d"))
    try:
        return sum(i.get("views", 0) for i in http_get(url).json().get("items", []))
    except RuntimeError:
        return 0


# ------------------------------------------------------------ Tohumlar

def clean_title(t: str) -> str:
    return re.sub(r"\s*\(.*?\)\s*", " ", t).strip().lower()


def translate_seeds(niches: list[dict], lang: str, name: str, llm: LLM | None) -> dict[str, str]:
    """Her niş için o dilde insanların Google'a yazacağı en doğal kısa ifade."""
    if lang == "en" or not llm or not llm.available():
        return {}
    try:
        out = llm.complete_json(
            f"For each topic give the short, natural search term native {name} speakers type into Google "
            "for this hobby/software (lowercase, 1-3 words, keep brand names as is). "
            'Return {"key": "term", ...}.\n' + json.dumps({n["key"]: n["en"] for n in niches}, ensure_ascii=False))
        return {k: str(v).strip().lower() for k, v in out.items() if isinstance(v, str) and v.strip()}
    except Exception as e:
        log.warning("tohum çevirisi başarısız (%s): %s", lang, e)
        return {}


def probes(seed: str, lang: str, words: dict) -> list[str]:
    q = [seed] + [f"{p} {seed}" for p in words.get("prefix", [])] + [f"{seed} {s}" for s in words.get("suffix", [])]
    if lang != "ja":
        q += [f"{seed} {c}" for c in string.ascii_lowercase[:6]]
    return q


# Araç / şablon / hesaplayıcı türü arama niyeti: makale dışı site fırsatlarını ölçer
TOOL_WORDS = {
    "en": ["online", "free", "template", "calculator", "generator", "converter", "download"],
    "es": ["online", "gratis", "plantilla", "calculadora", "generador", "convertidor", "descargar"],
    "de": ["online", "kostenlos", "vorlage", "rechner", "generator", "konverter", "download"],
    "fr": ["en ligne", "gratuit", "modèle", "calculateur", "générateur", "convertisseur", "télécharger"],
    "pt": ["online", "grátis", "modelo", "calculadora", "gerador", "conversor", "baixar"],
    "it": ["online", "gratis", "modello", "calcolatore", "generatore", "convertitore", "scaricare"],
    "nl": ["online", "gratis", "sjabloon", "berekenen", "generator", "converter", "downloaden"],
    "pl": ["online", "za darmo", "szablon", "kalkulator", "generator", "konwerter", "pobierz"],
    "ja": ["無料", "テンプレート", "計算", "ツール", "変換", "ダウンロード", "オンライン"],
    "tr": ["online", "ücretsiz", "şablon", "hesaplama", "oluşturucu", "dönüştürücü", "indir"],
}


def tool_demand(seed: str, lang: str, pause: float) -> tuple[int, list[str]]:
    """Konu için araç/şablon/hesaplayıcı aramalarının sayısı ve örnekleri."""
    found: set[str] = set()
    for w in TOOL_WORDS.get(lang, TOOL_WORDS["en"]):
        try:
            found.update(autocomplete(f"{seed} {w}", lang))
        except RuntimeError as e:
            log.warning("otomatik tamamlama: %s", e)
        time.sleep(pause)
    return len(found), sorted(found)


def breadth(seed: str, lang: str, words: dict, pause: float) -> tuple[int, list[str]]:
    found: set[str] = set()
    for q in probes(seed, lang, words):
        try:
            found.update(autocomplete(q, lang))
        except RuntimeError as e:
            log.warning("otomatik tamamlama: %s", e)
        time.sleep(pause)
    return len(found), sorted(found)


# ------------------------------------------------------------ Puanlama

def gap(len_lang: int, len_en: int) -> float:
    if len_en <= 0 or len_lang < 0:
        return 0.0
    return round(max(0.0, 1.0 - len_lang / len_en), 3)


def score(rows: list[dict], m: dict) -> list[dict]:
    cand = [r for r in rows if r["lang"] != "en"]
    if not cand:
        return rows

    def norm(vals):
        lo, hi = min(vals), max(vals)
        return [0.0 if hi == lo else (v - lo) / (hi - lo) for v in vals]
    d = norm([math.log10(1 + r["pageviews"]) for r in cand])
    b = norm([r["breadth"] for r in cand])
    raw = []
    for r, dn, bn in zip(cand, d, b):
        r["opportunity"] = round(0.35 * dn + 0.30 * bn + 0.35 * r["gap"], 3)
        idx = m["languages"][r["lang"]]["rpm_index"]
        lo, hi = m["us_rpm_usd"]
        r["rpm_usd"] = [round(idx * lo, 1), round(idx * hi, 1)]
        raw.append(r["opportunity"] * idx * (0.6 + 0.2 * r["monetization"]))
    top = max(raw) or 1
    en = {r["niche"]: r for r in rows if r["lang"] == "en"}
    for r, v in zip(cand, raw):
        r["value"] = round(100 * v / top, 1)
        r.update(estimate(r, m, en.get(r["niche"])))
    return sorted(cand, key=lambda r: r["value"], reverse=True)


def estimate(r: dict, m: dict, en_row: dict | None) -> dict:
    """Çapraz dil kıyası ve 12. ay trafik/gelir aralığı (varsayımlara dayalı)."""
    tm = m.get("traffic_model", {"wiki_multiplier": [5, 20], "capture_12m": [0.01, 0.04], "pages_per_visit": 1.5})
    days = m.get("settings", {}).get("pageview_days", 90)
    monthly_wiki = r["pageviews"] * 30 / days
    lo = monthly_wiki * tm["wiki_multiplier"][0] * tm["capture_12m"][0]
    hi = monthly_wiki * tm["wiki_multiplier"][1] * tm["capture_12m"][1]
    ppv = tm["pages_per_visit"]
    rev = [round(lo * ppv * r["rpm_usd"][0] / 1000), round(hi * ppv * r["rpm_usd"][1] / 1000)]
    out = {"visits_12m": [round(lo), round(hi)], "ad_revenue_12m_usd": rev}
    if en_row and en_row.get("pageviews"):
        out["demand_vs_en"] = round(r["pageviews"] / en_row["pageviews"], 3)
        out["breadth_vs_en"] = round(r["breadth"] / max(1, en_row["breadth"]), 2)
    return out


# ------------------------------------------------------------ Çalıştır

def run(m: dict | None = None, llm: LLM | None = None, langs: list[str] | None = None,
        shard: bool = False) -> list[dict]:
    m = m or load_market()
    st = m.get("settings", {})
    pause, days = st.get("autocomplete_pause", 1.0), st.get("pageview_days", 90)
    # shard: paralel iş, her dil kendi önbellek dosyasına yazar; rapor sonra birleştirilir
    langs = langs or list(m["languages"])
    llm = llm if llm is not None else LLM.from_config(_site_cfg())
    cache_path = out_dir() / (f"cache_{'_'.join(langs)}.json" if shard else "cache.json")
    cache = json.loads(cache_path.read_text(encoding="utf-8")) if cache_path.exists() else {}
    fresh = (dt.date.today() - dt.timedelta(days=CACHE_DAYS)).isoformat()

    # 1) Vikipedi başlıkları ve uzunlukları
    links = cache.get("_links", {})
    for n in m["niches"]:
        if n["key"] not in links:
            try:
                links[n["key"]] = langlinks(n["wiki_en"])
            except RuntimeError as e:
                log.warning("dil bağlantıları alınamadı (%s): %s", n["key"], e)
                links[n["key"]] = {}
            time.sleep(0.3)
    cache["_links"] = links
    lens: dict[str, dict[str, int]] = {}
    for lang in set(langs) | {"en"}:
        titles = [links[n["key"]][lang] for n in m["niches"] if lang in links.get(n["key"], {})]
        try:
            lens[lang] = lengths(titles, lang) if titles else {}
        except RuntimeError as e:
            log.warning("uzunluklar alınamadı (%s): %s", lang, e)
            lens[lang] = {}
    _save(cache_path, cache)

    # 2) Her dil için talep
    for lang in langs:
        L = m["languages"][lang]
        seeds = cache.get(f"_seeds_{lang}") or {}
        missing = [n for n in m["niches"] if n["key"] not in seeds]
        if missing:
            seeds |= translate_seeds(missing, lang, L["name"], llm)
        cache[f"_seeds_{lang}"] = seeds
        for n in m["niches"]:
            key = f"{lang}|{n['key']}"
            if cache.get(key, {}).get("date", "") >= fresh:
                continue
            title = links.get(n["key"], {}).get(lang, "")
            seed = n["en"] if lang == "en" else (seeds.get(n["key"]) or (clean_title(title) if title else n["en"]))
            with activity.step("market_researcher", "Niş x dil ölçüldü", niş=n["key"], dil=lang, tohum=seed) as s:
                br, sugg = breadth(seed, lang, L["words"], pause)
                pv = pageviews(title, lang, days) if title else 0
                ln = lens.get(lang, {}).get(title, 0) if title else 0
                len_en = lens.get("en", {}).get(links.get(n["key"], {}).get("en", ""), 0)
                cache[key] = {"lang": lang, "niche": n["key"], "group": n["group"], "monetization": n["monetization"],
                              "seed": seed, "wiki_title": title, "breadth": br, "pageviews": pv,
                              "wiki_len": ln, "wiki_len_en": len_en, "gap": gap(ln if title else 0, len_en),
                              "samples": sugg[:12], "date": dt.date.today().isoformat()}
                s.update({"öneri": br, "görüntülenme": pv, "açık": cache[key]["gap"]})
            _save(cache_path, cache)
        # Makale dışı site türleri için araç niyeti (önbellekte eksikse)
        for n in m["niches"]:
            rec = cache.get(f"{lang}|{n['key']}")
            if rec and "tool_breadth" not in rec:
                with activity.step("market_researcher", "Araç/şablon talebi ölçüldü", niş=n["key"], dil=lang) as s:
                    rec["tool_breadth"], tools = tool_demand(rec["seed"], lang, pause)
                    rec["tool_samples"] = tools[:12]
                    s["araç_araması"] = rec["tool_breadth"]
                _save(cache_path, cache)

    if shard:
        return []
    rows = [v for k, v in cache.items() if not k.startswith("_") and v["lang"] in langs]
    ranked = score(rows, m)
    write_report(ranked, rows, m)
    if ranked:
        activity.summary(ölçülen_çift=len(rows), en_iyi=f"{ranked[0]['niche']} ({ranked[0]['lang']})")
    return ranked


def report_from_shards(m: dict | None = None) -> list[dict]:
    """Paralel dil işlerinin önbelleklerini birleştirip tek rapor yazar."""
    m = m or load_market()
    keys = {n["key"] for n in m["niches"]}
    rows = {}
    for f in sorted(out_dir().glob("cache*.json")):
        for k, v in json.loads(f.read_text(encoding="utf-8")).items():
            if not k.startswith("_") and v.get("niche") in keys and v.get("lang") in m["languages"]:
                if k not in rows or v.get("date", "") >= rows[k].get("date", ""):
                    rows[k] = v
    rows_l = list(rows.values())
    ranked = score(rows_l, m)
    write_report(ranked, rows_l, m)
    if ranked:
        activity.summary(ölçülen_çift=len(rows_l), en_iyi=f"{ranked[0]['niche']} ({ranked[0]['lang']})")
    return ranked


def _site_cfg() -> dict:
    from .core import load_config
    return load_config()


def _save(path: Path, data: dict) -> None:
    path.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")


def write_report(ranked: list[dict], rows: list[dict], m: dict) -> None:
    d = out_dir()
    (d / "report.json").write_text(json.dumps(ranked, ensure_ascii=False, indent=1), encoding="utf-8")
    L = m["languages"]
    lines = [f"# Niş x dil pazar raporu", "", f"Tarih: {dt.date.today().isoformat()} · Ölçülen çift: {len(rows)}", "",
             "**Fırsat** = %35 talep hacmi (Vikipedi görüntülenme) + %30 talep genişliği (Google otomatik tamamlama) "
             "+ %35 içerik açığı (o dildeki makalenin İngilizceye göre eksikliği). "
             "**Değer** = Fırsat x dilin reklam endeksi x para kazanma katsayısı, en iyisi 100.", "",
             "## En değerli 25 çift", "",
             "| Sıra | Niş | Dil | Değer | Fırsat | Öneri | 90 gün görüntülenme | Açık | Tahmini RPM ($) |",
             "| --- | --- | --- | --- | --- | --- | --- | --- | --- |"]
    for i, r in enumerate(ranked[:25], 1):
        lines.append(f"| {i} | {r['niche']} | {L[r['lang']]['name']} | {r['value']} | {r['opportunity']} | {r['breadth']} "
                     f"| {r['pageviews']:,} | %{round(100 * r['gap'])} | {r['rpm_usd'][0]}-{r['rpm_usd'][1]} |")
    lines += ["", "## Çapraz dil kıyası ve 12. ay tahmini (ilk 10)", "",
              "İngilizce aynı konu kıyas alınır. **Talep/İng.** hedef dildeki ilginin İngilizceye oranı; "
              "**Ziyaret** ve **Reklam geliri** aylık, 12. ay için düşük-yüksek aralık (varsayımlar config/market.yaml'da).", "",
              "| Niş | Dil | Talep/İng. | Öneri/İng. | Ziyaret/ay | Reklam geliri/ay ($) |", "| --- | --- | --- | --- | --- | --- |"]
    for r in ranked[:10]:
        dv = f"%{round(100 * r['demand_vs_en'])}" if "demand_vs_en" in r else "-"
        bv = f"%{round(100 * r['breadth_vs_en'])}" if "breadth_vs_en" in r else "-"
        lines.append(f"| {r['niche']} | {L[r['lang']]['name']} | {dv} | {bv} | {r['visits_12m'][0]:,}-{r['visits_12m'][1]:,} "
                     f"| {r['ad_revenue_12m_usd'][0]}-{r['ad_revenue_12m_usd'][1]} |")
    lines += ["", "## Her dilin en iyi 3 nişi", "", "| Dil | 1 | 2 | 3 |", "| --- | --- | --- | --- |"]
    for lang in L:
        best = [r for r in ranked if r["lang"] == lang][:3]
        if best:
            lines.append(f"| {L[lang]['name']} | " + " | ".join(f"{r['niche']} ({r['value']})" for r in best) + " |")
    lines += ["", "## Her nişin en iyi dili", "", "| Niş | Dil | Değer |", "| --- | --- | --- |"]
    seen = set()
    for r in ranked:
        if r["niche"] not in seen:
            seen.add(r["niche"])
            lines.append(f"| {r['niche']} | {L[r['lang']]['name']} | {r['value']} |")
    tool_rows = [r for r in ranked if r.get("tool_breadth")]
    if tool_rows:
        top_tb = max(r["tool_breadth"] for r in tool_rows) or 1
        for r in tool_rows:
            r["tool_value"] = round(100 * r["tool_breadth"] / top_tb * L[r["lang"]]["rpm_index"] / max(
                v["rpm_index"] for k, v in L.items() if k != "en"))
        tool_rows.sort(key=lambda r: r["tool_value"], reverse=True)
        lines += ["", "## Makale dışı fırsat: araç, şablon, hesaplayıcı (ilk 15)", "",
                  "İnsanların bu konuda \"şablon, hesaplayıcı, dönüştürücü, ücretsiz indir\" gibi aradığı farklı sorgu sayısı. "
                  "Yüksekse ücretsiz araç veya şablon kütüphanesi sitesi de kurulabilir.", "",
                  "| # | Niş | Dil | Araç değeri | Araç araması | Örnekler |", "| --- | --- | --- | --- | --- | --- |"]
        for i, r in enumerate(tool_rows[:15], 1):
            lines.append(f"| {i} | {r['niche']} | {L[r['lang']]['name']} | {r['tool_value']} | {r['tool_breadth']} | "
                         + "; ".join(r.get("tool_samples", [])[:4]) + " |")
    lines += ["", "## İlk 10 çiftte örnek aramalar", ""]
    for r in ranked[:10]:
        lines.append(f"**{r['niche']} ({r['lang']}, tohum: {r['seed']}):** " + "; ".join(r["samples"][:8]))
        lines.append("")
    lines += ["## Sınırlar", "",
              "- Google'ın gerçek aylık arama sayısı ölçülmedi (Keyword Planner hesabı gerekir); görüntülenme ve öneri sayısı vekil göstergedir.",
              "- Rekabet (ilk sayfadaki sitelerin gücü) ölçülmedi; finalistler elle kontrol edilmeli.",
              "- RPM endeksi iki kamu kaynağının ortalamasından türetilmiş tahmindir.",
              "- Trafik tahmini Vikipedi ilgisinden türetilmiş kaba bir aralıktır; gerçek sonuç yazı kalitesine ve rekabete bağlıdır."]
    (d / "report.md").write_text("\n".join(lines), encoding="utf-8")
