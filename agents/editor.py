"""Editör / Kalite Kontrol: doğruluk, dil, derinlik ve tekrar kontrolü; 10 üzerinden puan."""
from __future__ import annotations

import re

from . import bus
from .core import LLM, Article

SYSTEM = ("Eres un editor jefe exigente. Evalúas artículos según las directrices de contenido útil de Google. "
          "Respondes solo en JSON.")


def word_count(md: str) -> int:
    return len(re.findall(r"\w+", md))


def review(art: Article, cfg: dict, llm: LLM) -> tuple[float, str]:
    wc = word_count(art.body_md)
    if wc < cfg["limits"]["min_words"] * 0.8:
        return 3.0, f"Demasiado corto ({wc} palabras)."
    out = llm.complete_json(
        f"Título: {art.title}\n\nNotas de investigación:\n{art.facts}\n\nArtículo:\n{art.body_md}\n\n"
        "Evalúa de 0 a 10: (1) exactitud frente a las notas (cualquier dato inventado resta mucho), "
        "(2) español natural y nativo, (3) responde de verdad la búsqueda, (4) profundidad y utilidad, "
        "(5) sin relleno ni repeticiones. "
        "Aparte, puntúa de 0 a 10 la NATURALIDAD: ¿un lector nativo notaría que es una traducción o un texto "
        "generado? Cualquier calco del inglés, frase rígida o fórmula repetitiva baja la nota."
        + bus.notes_for("editor") +
        '\nDevuelve {"score": número, "naturalness": número, "issues": ["problemas concretos a corregir"]}', SYSTEM)
    score = min(float(out.get("score", 0)), float(out.get("naturalness", out.get("score", 0))))
    lt = art.lt_remaining
    issues = list(out.get("issues", []))
    if lt:
        score -= min(3.0, 0.5 * lt)  # kalan her dilbilgisi hatası puan düşürür
        issues.append(f"Quedan {lt} posibles errores ortográficos/gramaticales")
    return round(score, 1), "\n".join(f"- {i}" for i in issues)
