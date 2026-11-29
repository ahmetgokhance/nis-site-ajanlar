"""Ana Dil Editörü: metni ana dili İspanyolca olan bir editör gibi doğallaştırır.

Üç katman:
  1. LLM ile ana dil revizyonu (calco, yapay kalıp, akış, terim tutarlılığı).
  2. Kural taraması: yapay zekâ klişeleri ve İngilizce calco'lar; bulunursa hedefli düzeltme.
  3. LanguageTool (ücretsiz genel API) ile yazım/dilbilgisi; bulunan hatalar LLM'e düzelttirilir,
     sonra tekrar kontrol edilir. Kalan hata sayısı Editör puanına yansır.
"""
from __future__ import annotations

import re
import time

import requests
import yaml

from . import bus
from .core import LLM, ROOT, Article, log

LT_URL = "https://api.languagetool.org/v2/check"
STYLE_PATH = ROOT / "config" / "style_es.yaml"
SYSTEM = ("Eres un corrector y editor nativo de español con 20 años de experiencia en revistas. "
          "Tu trabajo es que el texto suene escrito por una persona nativa, sin perder información.")


def load_style() -> dict:
    with open(STYLE_PATH, encoding="utf-8") as f:
        return yaml.safe_load(f)


def find_cliches(md: str, style: dict) -> list[str]:
    low = md.lower()
    hits = [c for c in style.get("ai_cliches", []) if c.lower() in low]
    for pattern, fix in (style.get("calques") or {}).items():
        m = re.search(pattern, low)
        if m:
            hits.append(f"{m.group(0)} -> {fix}")
    return hits


def languagetool(text: str, lang: str = "es", pause: float = 3.5) -> list[dict]:
    """Ücretsiz LanguageTool API: dakikada 20 istek, istek başına ~20 KB."""
    issues = []
    plain = re.sub(r"[#*_`>|\[\]]", " ", text)
    chunks = [plain[i:i + 15000] for i in range(0, len(plain), 15000)]
    for ch in chunks:
        try:
            r = requests.post(LT_URL, data={"text": ch, "language": lang, "level": "picky"}, timeout=60)
            r.raise_for_status()
        except requests.RequestException as e:
            log.warning("LanguageTool erişilemedi: %s", e)
            return []
        for m in r.json().get("matches", []):
            if m["rule"]["issueType"] in ("whitespace",) or m["rule"]["category"]["id"] in ("TYPOGRAPHY",):
                continue
            ctx = m["context"]
            issues.append({"error": ctx["text"][ctx["offset"]:ctx["offset"] + ctx["length"]],
                           "message": m["message"],
                           "suggestions": [x["value"] for x in m.get("replacements", [])[:3]],
                           "context": ctx["text"]})
        time.sleep(pause)
    return issues


def revise(art: Article, cfg: dict, llm: LLM, style: dict | None = None) -> Article:
    style = style or load_style()
    glossary = style.get("glossary") or {}
    gl = ("\nTerminología obligatoria:\n" + "\n".join(f"- {k}: {v}" for k, v in glossary.items())) if glossary else ""
    art.body_md = llm.complete(
        f"Revisa este artículo en Markdown (variante: español {style.get('variant', 'neutro')}).\n"
        "- Reescribe cualquier frase que suene traducida del inglés o artificial.\n"
        "- Varía la longitud de las frases; usa expresiones naturales y concretas.\n"
        "- Elimina muletillas y fórmulas típicas de textos generados: "
        + ", ".join(f"«{c}»" for c in style.get("ai_cliches", [])) + ".\n"
        "- Mantén todos los datos, la estructura de encabezados, las tablas y las marcas [IMAGEN: ...].\n"
        "- Corrige ortografía, acentos, concordancia y puntuación (¿? ¡!).\n"
        f"{gl}{bus.notes_for('native_editor')}\n"
        "Devuelve solo el artículo revisado.\n\n" + art.body_md, SYSTEM, temperature=0.4).strip()

    hits = find_cliches(art.body_md, style)
    if hits:
        bus.send("native_editor", "native_editor", f"Kalıp bulundu, düzeltiliyor: {', '.join(hits)}", status="done")
        art.body_md = llm.complete(
            "Reescribe solo las frases que contienen estas expresiones, con alternativas naturales; "
            f"deja el resto idéntico: {', '.join(hits)}\n\n{art.body_md}", SYSTEM, temperature=0.3).strip()

    art.lt_remaining = 0
    issues = languagetool(art.body_md)
    if issues:
        listing = "\n".join(f"- «{i['error']}»: {i['message']} (sugerencias: {', '.join(i['suggestions'])}) "
                            f"| contexto: {i['context']}" for i in issues[:60])
        art.body_md = llm.complete(
            "Un corrector automático marcó estos posibles errores. Corrige solo los que sean errores reales "
            f"(ignora nombres propios y falsos positivos) y devuelve el artículo completo:\n{listing}\n\n{art.body_md}",
            SYSTEM, temperature=0.2).strip()
        remaining = languagetool(art.body_md)
        art.review_notes = f"LanguageTool: {len(issues)} -> {len(remaining)}"
        art.lt_remaining = len(remaining)
    return art
