"""Strateji Direktörü: niş raporundan nişi ve site adını seçer, ayarlara yazar."""
from __future__ import annotations

import json

from . import activity
from .core import DATA, LLM, LLMUnavailable, load_config, log, save_config

SYSTEM = "Eres el director de estrategia de una editorial digital. Respondes solo en JSON."


def choose_niche(cfg: dict | None = None, llm: LLM | None = None) -> dict:
    cfg = cfg or load_config()
    if cfg["site"]["niche"]:
        log.info("niş zaten seçili: %s", cfg["site"]["niche"])
        return cfg["site"]
    report = json.loads((DATA / "niche_report.json").read_text(encoding="utf-8"))
    top = report[:5]
    choice = top[0]
    names: list[str] = []
    out: dict = {}
    llm = llm or LLM.from_config(cfg)
    if llm.available():
        try:
            out = llm.complete_json(
            "Estos son los 5 mejores nichos según datos de demanda y brecha de contenido:\n"
            + json.dumps(top, ensure_ascii=False)
            + "\nElige el mejor para un sitio de contenido monetizado con AdSense y afiliados "
              "(profundidad para 200+ artículos, productos afiliables, no YMYL). "
              'Devuelve {"niche": "...", "reason": "...", "site_names": ["5 nombres de marca cortos, '
              'pronunciables, sin guiones"]}', SYSTEM)
        except LLMUnavailable as e:
            log.warning("LLM yok, en yüksek puanlı niş seçiliyor: %s", e)
    if out:
        choice = next((r for r in top if r["niche"] == out.get("niche")), choice)
        names = out.get("site_names", [])
    with activity.step("strategy", "Niş ve site adı seçildi", niş=choice["niche"]) as s:
        s["gerekçe"] = out.get("reason", "") if llm.available() else "LLM yok; en yüksek puanlı niş seçildi"
        s["site_adı_önerileri"] = names
    activity.summary(seçilen_niş=choice["niche"], site_adı=names[0] if names else "")
    cfg["site"]["niche"] = choice["niche"]
    if names and not cfg["site"]["name"]:
        cfg["site"]["name"] = names[0]
    save_config(cfg)
    (DATA / "site_names.json").write_text(json.dumps(names, ensure_ascii=False, indent=1), encoding="utf-8")
    return cfg["site"]
