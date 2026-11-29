"""Genel Yayın Yönetmeni: günlük üretim hattını sırayla çalıştırır.

planned -> Kaynak Araştırmacı -> Yazar -> Ana Dil Editörü -> Editör (+ yeniden yazım) -> Uyum Denetçisi
        -> Görsel Tasarımcı -> SEO Uzmanı -> Yayıncı (WordPress) -> published
"""
from __future__ import annotations

import datetime as dt
import os

import requests

from . import bus, compliance, editor, image_designer, native_editor, publisher, seo, source_researcher, writer
from .core import LLM, Queue, load_config, log


def notify(text: str) -> None:
    token, chat = os.environ.get("TELEGRAM_BOT_TOKEN"), os.environ.get("TELEGRAM_CHAT_ID")
    if token and chat:
        try:
            requests.post(f"https://api.telegram.org/bot{token}/sendMessage",
                          json={"chat_id": chat, "text": text}, timeout=15)
        except requests.RequestException:
            pass
    log.info("BİLDİRİM: %s", text)


def published_today(queue: Queue) -> int:
    today = dt.datetime.now(dt.timezone.utc).date().isoformat()
    return sum(1 for a in queue.by_status("published") if a.published_at.startswith(today))


def produce_one(art, cfg, llm, queue) -> None:
    lim = cfg["limits"]
    if art.status == "planned":
        source_researcher.research(art, cfg, llm)
        bus.send("source_researcher", "writer", f"«{art.title}» için {len(art.sources)} kaynaktan olgu notu hazır.", status="done")
        queue.save()
    feedback = ""
    while True:
        writer.write(art, cfg, llm, feedback)
        bus.send("writer", "native_editor", f"«{art.title}» taslağı hazır, ana dil kontrolüne gönderiyorum.", status="done")
        native_editor.revise(art, cfg, llm)
        score, feedback = editor.review(art, cfg, llm)
        art.quality_score, art.review_notes = score, feedback
        if score >= lim["min_quality_score"]:
            bus.send("editor", "compliance", f"«{art.title}» {score}/10 ile kaliteden geçti.", status="done")
            break
        art.rewrites += 1
        if art.rewrites > lim["max_rewrites"]:
            art.status = "rejected"
            bus.send("editor", "strategy", f"«{art.title}» {art.rewrites} denemede {score}/10'da kaldı, reddedildi.\n{feedback}")
            log.warning("reddedildi (puan %.1f): %s", score, art.title)
            return
        bus.send("editor", "writer", f"«{art.title}» {score}/10, yeniden yaz:\n{feedback}", status="done")
    problems = compliance.check(art, cfg)
    if problems:
        art.status, art.review_notes = "rejected", "; ".join(problems)
        bus.send("compliance", "strategy", f"«{art.title}» uyum nedeniyle durduruldu: {art.review_notes}")
        log.warning("uyum reddi: %s: %s", art.title, art.review_notes)
        return
    image_designer.plan_images(art, cfg, llm)
    seo.optimize(art, cfg, llm, queue)
    bus.send("seo", "publisher", f"«{art.title}» meta ve iç linkleri hazır, yayına alınabilir.", status="done")
    art.status = "approved"


def run_daily(cfg: dict | None = None) -> dict:
    cfg = cfg or load_config()
    llm, queue = LLM.from_config(cfg), Queue()
    quota = min(cfg["limits"]["posts_per_day"], cfg["limits"]["max_posts_per_day"]) - published_today(queue)
    stats = {"produced": 0, "published": 0, "rejected": 0}
    try:
        wp = publisher.WordPress()
    except RuntimeError as e:
        wp = None
        log.warning("%s; yazılar 'approved' olarak bekleyecek", e)

    # Önce onaylı bekleyenleri yayınla, sonra yenilerini üret
    candidates = queue.by_status("approved") + queue.by_status("researched") + queue.by_status("planned")
    for art in candidates:
        if quota <= 0:
            break
        try:
            if art.status != "approved":
                produce_one(art, cfg, llm, queue)
                stats["produced"] += 1
            if art.status == "rejected":
                stats["rejected"] += 1
            elif art.status == "approved" and wp:
                publisher.publish(art, wp)
                stats["published"] += 1
                quota -= 1
            elif art.status == "approved":
                quota -= 1
        except Exception as e:
            notify(f"Hata, hat durduruldu: {art.title}: {e}")
            queue.save()
            raise
        queue.save()
    if stats["rejected"] >= 3:
        notify(f"Uyarı: bugün {stats['rejected']} yazı kalite/uyum kontrolünden geçemedi.")
    log.info("günlük özet: %s", stats)
    return stats
