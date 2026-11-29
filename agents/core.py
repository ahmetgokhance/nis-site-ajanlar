"""Tüm ajanların paylaştığı altyapı: ayarlar, LLM istemcisi, iş kuyruğu."""
from __future__ import annotations

import json
import logging
import os
import re
import time
import unicodedata
from dataclasses import dataclass, field, asdict
from pathlib import Path
from typing import Any

import requests
import yaml

ROOT = Path(__file__).resolve().parent.parent
DATA = ROOT / "data"
CONFIG_PATH = ROOT / "config" / "site.yaml"
USER_AGENT = "nis-site-ajanlar/0.1 (https://github.com/ahmetgokhance/nis-site-ajanlar) python-requests"

log = logging.getLogger("ajan")


def load_config(path: Path = CONFIG_PATH) -> dict:
    with open(path, encoding="utf-8") as f:
        return yaml.safe_load(f)


def save_config(cfg: dict, path: Path = CONFIG_PATH) -> None:
    with open(path, "w", encoding="utf-8") as f:
        yaml.safe_dump(cfg, f, allow_unicode=True, sort_keys=False)


def slugify(text: str) -> str:
    text = unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode()
    text = re.sub(r"[^a-zA-Z0-9]+", "-", text).strip("-").lower()
    return text[:80]


def http_get(url: str, params: dict | None = None, timeout: int = 20, retries: int = 4) -> requests.Response:
    """GET; 429/5xx ve ağ hatalarında Retry-After'a uyarak artan beklemeyle tekrar dener."""
    last: object = None
    for attempt in range(retries + 1):
        try:
            r = requests.get(url, params=params, timeout=timeout, headers={"User-Agent": USER_AGENT})
            if r.status_code == 429 or r.status_code >= 500:
                last = f"HTTP {r.status_code}"
                retry_after = r.headers.get("Retry-After", "")
                time.sleep(int(retry_after) if retry_after.isdigit() else 5 * 2 ** attempt)
                continue
            r.raise_for_status()
            return r
        except requests.RequestException as e:  # ağ hatasında tekrar dene
            last = e
            time.sleep(2 * 2 ** attempt)
    raise RuntimeError(f"GET başarısız: {url}: {last}")


# --------------------------------------------------------------------- LLM

class LLMUnavailable(RuntimeError):
    pass


@dataclass
class LLM:
    """Ücretsiz katmanlı sağlayıcılar arasında otomatik geçiş yapan istemci."""

    providers: list[dict]
    min_interval: float = 4.0  # ücretsiz kotada dakikalık limit için yavaşlat
    _last_call: float = 0.0

    @classmethod
    def from_config(cls, cfg: dict) -> "LLM":
        return cls(providers=cfg["llm"]["providers"])

    def available(self) -> list[dict]:
        return [p for p in self.providers if os.environ.get(p["env_key"])]

    def complete(self, prompt: str, system: str = "", json_mode: bool = False, temperature: float = 0.7) -> str:
        errors = []
        for p in self.available():
            wait = self.min_interval - (time.time() - self._last_call)
            if wait > 0:
                time.sleep(wait)
            try:
                self._last_call = time.time()
                fn = getattr(self, f"_call_{p['name']}")
                return fn(p, prompt, system, json_mode, temperature)
            except Exception as e:  # kota/hata: sıradaki sağlayıcı
                log.warning("LLM %s başarısız: %s", p["name"], e)
                errors.append(f"{p['name']}: {e}")
        raise LLMUnavailable("Kullanılabilir LLM yok. " + "; ".join(errors) if errors else "Hiç API anahtarı tanımlı değil.")

    def complete_json(self, prompt: str, system: str = "") -> Any:
        text = self.complete(prompt, system, json_mode=True, temperature=0.3)
        return parse_json(text)

    def _gemini_candidates(self, p) -> list[str]:
        """Kullanılabilir Flash modelleri, en uygun olan başta. Google eski modelleri listede
        bırakıp kapatabildiği için 404 alan model atlanır, sıradaki denenir."""
        if p.get("_candidates") is None:
            r = requests.get("https://generativelanguage.googleapis.com/v1beta/models",
                             params={"pageSize": 1000}, headers={"x-goog-api-key": os.environ[p["env_key"]]},
                             timeout=30)
            r.raise_for_status()
            names = [m["name"].removeprefix("models/") for m in r.json().get("models", [])
                     if "generateContent" in m.get("supportedGenerationMethods", [])]
            p["_candidates"] = rank_gemini_models(names, p.get("model", ""))
            log.info("Gemini aday modeller: %s", ", ".join(p["_candidates"][:6]))
        return p["_candidates"]

    def _call_gemini(self, p, prompt, system, json_mode, temperature):
        body: dict = {
            "contents": [{"role": "user", "parts": [{"text": prompt}]}],
            "generationConfig": {"temperature": temperature},
        }
        if system:
            body["systemInstruction"] = {"parts": [{"text": system}]}
        if json_mode:
            body["generationConfig"]["responseMimeType"] = "application/json"
        cands = self._gemini_candidates(p)
        if not cands:
            raise LLMUnavailable("Gemini'de uygun model yok")
        busy = []
        for model in list(cands)[:8]:
            url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"
            # Anahtar adres yerine başlıkta: hata mesajlarına ve kayıtlara sızmaz
            r = requests.post(url, headers={"x-goog-api-key": os.environ[p["env_key"]]}, json=body, timeout=180)
            if r.status_code in (403, 404):  # bu model bu anahtar için kapalı: listeden çıkar
                log.warning("Gemini %s kullanılamıyor (%s), sıradaki deneniyor", model, r.status_code)
                cands.remove(model)
                continue
            if r.status_code in (429, 500, 502, 503, 504):  # geçici yoğunluk: sıradaki modeli dene
                log.warning("Gemini %s meşgul (%s), sıradaki deneniyor", model, r.status_code)
                busy.append(model)
                time.sleep(2)
                continue
            r.raise_for_status()
            if cands[0] != model:
                cands.remove(model)
                cands.insert(0, model)
            return r.json()["candidates"][0]["content"]["parts"][0]["text"]
        raise LLMUnavailable("Gemini modelleri meşgul: " + ", ".join(busy) if busy else "Hiçbir Gemini modeli bu anahtarla çalışmadı")

    def _openai_compatible(self, base, p, prompt, system, json_mode, temperature):
        msgs = ([{"role": "system", "content": system}] if system else []) + [{"role": "user", "content": prompt}]
        body: dict = {"model": p["model"], "messages": msgs, "temperature": temperature}
        if json_mode:
            body["response_format"] = {"type": "json_object"}
        r = requests.post(base, json=body, timeout=180,
                          headers={"Authorization": f"Bearer {os.environ[p['env_key']]}"})
        r.raise_for_status()
        return r.json()["choices"][0]["message"]["content"]

    def _call_groq(self, p, *a):
        return self._openai_compatible("https://api.groq.com/openai/v1/chat/completions", p, *a)

    def _call_openrouter(self, p, *a):
        return self._openai_compatible("https://openrouter.ai/api/v1/chat/completions", p, *a)


def rank_gemini_models(names: list[str], preferred: str) -> list[str]:
    bad = ("image", "tts", "audio", "live", "embedding", "thinking", "exp", "learnlm", "gemma", "aqa")

    def key(n: str):
        m = re.search(r"gemini-(\d+(?:\.\d+)?)", n)
        return ("preview" not in n, "lite" not in n, float(m.group(1)) if m else 0.0, "latest" in n, -len(n))
    flash = sorted((n for n in names if "flash" in n and not any(b in n for b in bad)), key=key, reverse=True)
    pro = sorted((n for n in names if "pro" in n and "gemini" in n and not any(b in n for b in bad)), key=key, reverse=True)
    ordered = ([preferred] if preferred in names else []) + flash + pro
    return list(dict.fromkeys(ordered))


def pick_gemini_model(names: list[str], preferred: str) -> str:
    ranked = rank_gemini_models(names, preferred)
    if not ranked:
        raise LLMUnavailable("Gemini'de uygun model bulunamadı")
    return ranked[0]


def parse_json(text: str) -> Any:
    text = text.strip()
    m = re.search(r"```(?:json)?\s*(.*?)```", text, re.S)
    if m:
        text = m.group(1).strip()
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        start = min([i for i in (text.find("{"), text.find("[")) if i >= 0], default=-1)
        if start < 0:
            raise
        return json.loads(text[start:])


# ------------------------------------------------------------- Kuyruk

STATUSES = ["planned", "researched", "drafted", "approved", "rejected", "published"]


@dataclass
class Article:
    slug: str
    title: str
    keyword: str
    intent: str = "informational"
    cluster: str = ""
    status: str = "planned"
    sources: list[dict] = field(default_factory=list)
    facts: str = ""
    body_md: str = ""
    meta_title: str = ""
    meta_description: str = ""
    quality_score: float = 0.0
    review_notes: str = ""
    rewrites: int = 0
    lt_remaining: int = 0
    images: list[dict] = field(default_factory=list)
    wp_id: int | None = None
    url: str = ""
    published_at: str = ""


class Queue:
    """İçerik takvimi. Basit JSON dosyası; GitHub Actions her çalışmada commit eder."""

    def __init__(self, path: Path = DATA / "queue.json"):
        self.path = path
        self.items: list[Article] = []
        if path.exists():
            raw = json.loads(path.read_text(encoding="utf-8"))
            self.items = [Article(**a) for a in raw]

    def save(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.path.write_text(json.dumps([asdict(a) for a in self.items], ensure_ascii=False, indent=1), encoding="utf-8")

    def add(self, art: Article) -> bool:
        if any(a.slug == art.slug for a in self.items):
            return False
        self.items.append(art)
        return True

    def by_status(self, status: str) -> list[Article]:
        return [a for a in self.items if a.status == status]
