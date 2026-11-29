"""Görsel Tasarımcı: makale için kapak ve iç görselleri ücretsiz üretir (Pollinations)."""
from __future__ import annotations

import re
from urllib.parse import quote

from .core import LLM, Article, http_get

MARKER = re.compile(r"\[IMAGEN:\s*([^\]]+)\]")
STYLE = "editorial photo, natural light, high detail, no text, no logos, no watermark"


def image_url(prompt: str, cfg: dict, seed: int = 1) -> str:
    im = cfg["images"]
    return (f"https://image.pollinations.ai/prompt/{quote(prompt + ', ' + STYLE)}"
            f"?width={im['width']}&height={im['height']}&nologo=true&seed={seed}")


def plan_images(art: Article, cfg: dict, llm: LLM) -> Article:
    descs = MARKER.findall(art.body_md)[:2]
    cover = llm.complete(
        f"Write a short English image prompt (max 25 words) for the cover photo of an article titled "
        f"'{art.title}'. No people's faces, no brands. Output only the prompt.", temperature=0.5).strip()
    art.images = [{"role": "cover", "prompt": cover, "alt": art.title}]
    for i, d in enumerate(descs, 2):
        en = llm.complete(f"Translate to a short English image prompt, output only the prompt: {d}", temperature=0).strip()
        art.images.append({"role": "inline", "marker": d, "prompt": en, "alt": d.strip()})
    for i, img in enumerate(art.images):
        img["source_url"] = image_url(img["prompt"], cfg, seed=abs(hash(art.slug)) % 10000 + i)
    return art


def download(url: str) -> bytes:
    return http_get(url, timeout=120).content
