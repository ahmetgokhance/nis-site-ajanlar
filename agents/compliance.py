"""Uyum Denetçisi: YMYL, telif ve politika kontrolü. Kural tabanlı, LLM'siz ve hızlı."""
from __future__ import annotations

import re

from .core import Article


def check(art: Article, cfg: dict) -> list[str]:
    problems = []
    text = f"{art.title}\n{art.body_md}".lower()
    for t in cfg["compliance"]["blocked_topics"]:
        if re.search(rf"\b{re.escape(t)}\b", art.title.lower()):
            problems.append(f"YMYL konusu başlıkta: {t}")
    if re.search(r"\b(como (una )?ia|as an ai|modelo de lenguaje)\b", text):
        problems.append("Metin yapay zekâ olduğunu söylüyor")
    if "lorem ipsum" in text or "[insertar" in text:
        problems.append("Yer tutucu metin kalmış")
    # Kaynakla uzun birebir örtüşme = olası kopya
    for chunk in re.findall(r"[^.\n]{70,}", art.facts or ""):
        if chunk.strip(" -*\t").lower() in text:
            problems.append("Kaynak notundan uzun birebir alıntı var")
            break
    return problems
