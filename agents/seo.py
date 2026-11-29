"""SEO Uzmanı: meta başlık/açıklama, iç linkler ve FAQ schema."""
from __future__ import annotations

import json
import re

from . import bus
from .core import LLM, Article, Queue

SYSTEM = "Eres un especialista SEO en español. Respondes solo en JSON."


def optimize(art: Article, cfg: dict, llm: LLM, queue: Queue) -> Article:
    out = llm.complete_json(
        f"Título: {art.title}\nBúsqueda: {art.keyword}\nInicio del artículo:\n{art.body_md[:1500]}\n\n"
        'Devuelve {"meta_title": "máx 60 caracteres, incluye la búsqueda", '
        '"meta_description": "140-155 caracteres, persuasiva"}' + bus.notes_for("seo"), SYSTEM)
    art.meta_title = out.get("meta_title", art.title)[:65]
    art.meta_description = out.get("meta_description", "")[:160]
    art.body_md = add_internal_links(art, queue)
    return art


def add_internal_links(art: Article, queue: Queue, max_links: int = 3) -> str:
    """Aynı kümedeki yayınlanmış yazılara, anahtar kelime metinde geçiyorsa link verir."""
    body, added = art.body_md, 0
    for other in queue.by_status("published"):
        if other.slug == art.slug or not other.url or added >= max_links:
            continue
        pat = re.compile(rf"(?<!\[)\b({re.escape(other.keyword)})\b(?!\])", re.I)
        if pat.search(body):
            body = pat.sub(lambda m: f"[{m.group(1)}]({other.url})", body, count=1)
            added += 1
    return body


def faq_schema(body_md: str) -> str:
    """'Preguntas frecuentes' bölümündeki ### soruları JSON-LD'ye çevirir."""
    m = re.search(r"##\s*Preguntas frecuentes(.*?)(\n## |\Z)", body_md, re.S | re.I)
    if not m:
        return ""
    qa = re.findall(r"###\s*(.+?)\n(.+?)(?=\n###|\Z)", m.group(1), re.S)
    if not qa:
        return ""
    data = {"@context": "https://schema.org", "@type": "FAQPage", "mainEntity": [
        {"@type": "Question", "name": q.strip(), "acceptedAnswer": {"@type": "Answer", "text": a.strip()}}
        for q, a in qa]}
    return f'<script type="application/ld+json">{json.dumps(data, ensure_ascii=False)}</script>'
