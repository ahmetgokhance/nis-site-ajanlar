"""Anahtar Kelime Analisti: nişten içerik takvimi (başlık, ana kelime, niyet, küme) üretir."""
from __future__ import annotations

import string
import time

from .core import LLM, Article, Queue, load_config, log, slugify
from .niche_researcher import autocomplete, is_blocked

SYSTEM = ("Eres un analista SEO experto en el mercado hispanohablante. "
          "Agrupas búsquedas reales en temas de artículos. Respondes solo en JSON.")


def expand(seed: str, lang: str, pause: float = 1.0) -> list[str]:
    """Tohum + alfabe harfleri ve soru kalıplarıyla gerçek aramaları toplar."""
    queries = {seed}
    probes = [f"{seed} {c}" for c in string.ascii_lowercase] + [
        f"{w} {seed}" for w in ["cómo", "qué", "cuál", "mejor", "por qué", "cuándo", "dónde"]]
    for q in probes:
        try:
            queries.update(autocomplete(q, lang))
        except RuntimeError as e:
            log.warning("%s", e)
        time.sleep(pause)
    return sorted(queries)


def plan(cfg: dict | None = None, llm: LLM | None = None, target: int = 60) -> int:
    cfg = cfg or load_config()
    niche, lang = cfg["site"]["niche"], cfg["site"]["language"]
    if not niche:
        raise SystemExit("Önce niş seçilmeli (strategy).")
    queue = Queue()
    existing = {a.keyword for a in queue.items}
    searches = [q for q in expand(niche, lang) if not is_blocked(q, cfg["compliance"]["blocked_topics"])]
    llm = llm or LLM.from_config(cfg)
    out = llm.complete_json(
        f"Nicho: {niche}\nBúsquedas reales de Google:\n" + "\n".join(searches)
        + f"\n\nCrea hasta {target} artículos distintos (sin canibalización) que respondan a estas búsquedas. "
          "Agrúpalos en 4-8 clusters temáticos. Para cada uno: "
          '{"title": "título atractivo en español", "keyword": "búsqueda principal", '
          '"intent": "informational|commercial", "cluster": "nombre del cluster"}. '
          'Devuelve {"articles": [...]}. Excluye temas de salud, finanzas o legales.', SYSTEM)
    added = 0
    for a in out.get("articles", []):
        if a["keyword"] in existing or is_blocked(a["title"], cfg["compliance"]["blocked_topics"]):
            continue
        added += queue.add(Article(slug=slugify(a["title"]), title=a["title"], keyword=a["keyword"],
                                   intent=a.get("intent", "informational"), cluster=a.get("cluster", "")))
    queue.save()
    log.info("%d yeni başlık takvime eklendi", added)
    return added
