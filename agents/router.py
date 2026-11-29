"""Talimat Yönlendirici: Gökhan'ın talimatını anlar, ilgili ajan(lar)a iletir ve uygular.

Giriş: "talimat" etiketli GitHub issue (başlık + metin). Bir talimat birden fazla ajanı
ilgilendiriyorsa her birine ayrı mesaj gider; ajanlar işi yapıp panoya cevap yazar.
"""
from __future__ import annotations

import json
import re

from . import bus
from .core import LLM, Article, Queue, load_config, log, save_config, slugify

SYSTEM = "Sen bir yayıncılık şirketinin operasyon yöneticisisin. Sadece JSON döndürürsün."

# Router'ın doğrudan değiştirebildiği ayarlar (güvenlik için beyaz liste)
CONFIG_PATHS = {
    "limits.posts_per_day": int, "limits.min_words": int, "limits.max_words": int,
    "limits.min_quality_score": float, "site.niche": str, "site.name": str, "site.country": str,
    "site.tagline": str, "design.primary": str, "design.accent": str, "design.background": str,
    "design.text": str, "design.font": str,
}


def set_config(cfg: dict, path: str, value) -> str:
    if path not in CONFIG_PATHS:
        return f"'{path}' ayarı talimatla değiştirilemez"
    sect, key = path.split(".")
    value = CONFIG_PATHS[path](value)
    if path == "limits.posts_per_day":
        value = max(1, min(value, cfg["limits"]["max_posts_per_day"]))
    if sect == "design" and key != "font" and not re.fullmatch(r"#[0-9a-fA-F]{6}", str(value)):
        return f"{path}: renk #RRGGBB biçiminde olmalı"
    cfg.setdefault(sect, {})[key] = value
    return f"{path} = {value}"


def parse_target(body: str) -> tuple[str, str]:
    """Gövdenin ilk satırı 'kime: <ajan>' olabilir (izleme panelinin 'Talimat gönder' düğmesi)."""
    lines = (body or "").strip().splitlines()
    if lines and lines[0].lower().startswith("kime:"):
        target = lines[0].split(":", 1)[1].strip().lower()
        rest = "\n".join(lines[1:]).strip()
        return (target if target in bus.AGENTS and target not in ("owner", "router") else "otomatik"), rest
    return "otomatik", body or ""


def plan_actions(text: str, llm: LLM, target: str = "otomatik") -> dict:
    agents = "\n".join(f"- {k}: {v}" for k, v in bus.AGENTS.items() if k not in ("owner", "router"))
    hint = (f"Sahip bu talimatı '{target}' ajanına yazdı. O ajanın işi olanı ona ver; başka ajanların "
            "alanına giren kısımlar varsa onları da ilgili ajanlara yönlendir.\n") if target != "otomatik" else ""
    return llm.complete_json(
        f"Ajanlar:\n{agents}\n\n{hint}Sahibin talimatı:\n{text}\n\n"
        "Talimatı ilgili ajan(lar)a böl. İzinli eylemler:\n"
        f"- set_config: {{\"path\": bir_tanesi {list(CONFIG_PATHS)}, \"value\": ...}}\n"
        "- block_topic: {\"topic\": \"İspanyolca kelime\"} (uyum listesine ekler)\n"
        "- add_topics: {\"titles\": [\"İspanyolca makale başlıkları\"]} (takvime ekler)\n"
        "- standing_note: {\"note\": \"ajanın bundan sonra her işte uyacağı kural, ajanın çalıştığı dilde\"}\n"
        "- unsupported: {\"reason\": \"neden otomatik yapılamaz\"}\n"
        'Döndür: {"summary_tr": "Türkçe kısa özet", "actions": [{"agent": "...", "action": "...", "args": {...}, '
        '"message_tr": "ajana Türkçe iş tanımı"}]}', SYSTEM)


def execute(action: dict, cfg: dict, queue: Queue) -> str:
    a, args, agent = action.get("action"), action.get("args", {}), action.get("agent", "")
    if a == "set_config":
        return set_config(cfg, args.get("path", ""), args.get("value"))
    if a == "block_topic":
        t = args.get("topic", "").lower().strip()
        if t and t not in cfg["compliance"]["blocked_topics"]:
            cfg["compliance"]["blocked_topics"].append(t)
        return f"engellenen konu: {t}"
    if a == "add_topics":
        n = sum(queue.add(Article(slug=slugify(t), title=t, keyword=t.lower())) for t in args.get("titles", []))
        return f"takvime {n} başlık eklendi"
    if a == "standing_note":
        if agent not in bus.AGENTS:
            return f"bilinmeyen ajan: {agent}"
        bus.add_note(agent, args.get("note", ""))
        return "kalıcı talimat kaydedildi"
    return "otomatik yapılamadı: " + args.get("reason", "desteklenmeyen eylem")


def handle(title: str, body: str, llm: LLM | None = None) -> str:
    cfg = load_config()
    llm = llm or LLM.from_config(cfg)
    target, body = parse_target(body)
    title = title.removeprefix("Talimat:").strip()
    text = f"{title}\n\n{body}".strip()
    root = bus.send("owner", target if target != "otomatik" else "router", text)
    plan = plan_actions(text, llm, target)
    queue = Queue()
    lines = [plan.get("summary_tr", ""), ""]
    for act in plan.get("actions", []):
        agent = act.get("agent", "?")
        msg = bus.send("router", agent, act.get("message_tr") or json.dumps(act, ensure_ascii=False), reply_to=root["id"])
        try:
            result = execute(act, cfg, queue)
        except Exception as e:
            result = f"hata: {e}"
            log.warning("talimat eylemi başarısız: %s", e)
        bus.reply(msg, agent, result)
        lines.append(f"- **{bus.AGENTS.get(agent, agent)}**: {result}")
    save_config(cfg)
    queue.save()
    bus.reply(root, "router", "\n".join(lines))
    return "\n".join(lines).strip()
