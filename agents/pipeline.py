"""Genel Yayın Yönetmeni: günlük üretim hattını sırayla çalıştırır.

planned -> Kaynak Araştırmacı -> Yazar -> Ana Dil Editörü -> Editör (+ yeniden yazım) -> Uyum Denetçisi
        -> Görsel Tasarımcı -> SEO Uzmanı -> Yayıncı (WordPress) -> published
"""
from __future__ import annotations

import datetime as dt
import os

import requests

from . import activity, bus, compliance, editor, image_designer, native_editor, publisher, seo, source_researcher, writer
from .core import LLM, Queue, load_config, log
from .editor import word_count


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
        with activity.step("source_researcher", "Kaynaklar araştırıldı", yazı=art.title) as s:
            source_researcher.research(art, cfg, llm)
            s["kaynak_sayısı"] = len(art.sources)
            s["kaynaklar"] = [x.get("title") or x.get("url", "") for x in art.sources]
        bus.send("source_researcher", "writer", f"«{art.title}» için {len(art.sources)} kaynaktan olgu notu hazır.", status="done")
        queue.save()
    feedback = ""
    while True:
        deneme = art.rewrites + 1
        with activity.step("writer", "Yazı yazıldı" if deneme == 1 else "Yazı yeniden yazıldı",
                           yazı=art.title, deneme=deneme) as s:
            writer.write(art, cfg, llm, feedback)
            s["kelime"] = word_count(art.body_md)
        bus.send("writer", "native_editor", f"«{art.title}» taslağı hazır, ana dil kontrolüne gönderiyorum.", status="done")
        with activity.step("native_editor", "Dil doğallaştırıldı", yazı=art.title) as s:
            native_editor.revise(art, cfg, llm)
            s["languagetool"] = art.review_notes or "kontrol edildi"
            s["kalan_dil_hatası"] = art.lt_remaining
        with activity.step("editor", "Kalite puanı verildi", yazı=art.title) as s:
            score, feedback = editor.review(art, cfg, llm)
            s["puan"] = score
            s["eşik"] = lim["min_quality_score"]
            s["notlar"] = feedback
            if score < lim["min_quality_score"]:
                s["_status"] = "warning"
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
    with activity.step("compliance", "Uyum kontrolü yapıldı", yazı=art.title) as s:
        problems = compliance.check(art, cfg)
        s["sorunlar"] = problems or "yok"
        if problems:
            s["_status"] = "warning"
    if problems:
        art.status, art.review_notes = "rejected", "; ".join(problems)
        bus.send("compliance", "strategy", f"«{art.title}» uyum nedeniyle durduruldu: {art.review_notes}")
        log.warning("uyum reddi: %s: %s", art.title, art.review_notes)
        return
    with activity.step("image_designer", "Görseller planlandı", yazı=art.title) as s:
        image_designer.plan_images(art, cfg, llm)
        s["görsel_sayısı"] = len(art.images)
    with activity.step("seo", "SEO optimizasyonu yapıldı", yazı=art.title) as s:
        seo.optimize(art, cfg, llm, queue)
        s["meta_başlık"] = art.meta_title
        s["meta_açıklama"] = art.meta_description
    bus.send("seo", "publisher", f"«{art.title}» meta ve iç linkleri hazır, yayına alınabilir.", status="done")
    art.status = "approved"


def run_daily(cfg: dict | None = None) -> dict:
    cfg = cfg or load_config()
    llm, queue = LLM.from_config(cfg), Queue()
    quota = min(cfg["limits"]["posts_per_day"], cfg["limits"]["max_posts_per_day"]) - published_today(queue)
    log.info("bugünkü yayın kotası: %d yazı", max(quota, 0))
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
                with activity.step("publisher", "WordPress'te yayınlandı", yazı=art.title) as s:
                    publisher.publish(art, wp)
                    s["adres"] = art.url
                    s["reklam"] = "açık" if os.environ.get("ADSENSE_CLIENT") else "AdSense onayı bekleniyor"
                stats["published"] += 1
                quota -= 1
            elif art.status == "approved":
                with activity.step("publisher", "Yayın bekliyor (WordPress bağlı değil)", yazı=art.title) as s:
                    s["_status"] = "skipped"
                quota -= 1
        except Exception as e:
            notify(f"Hata, hat durduruldu: {art.title}: {e}")
            queue.save()
            raise
        queue.save()
    if stats["rejected"] >= 3:
        notify(f"Uyarı: bugün {stats['rejected']} yazı kalite/uyum kontrolünden geçemedi.")
    activity.summary(üretilen=stats["produced"], yayınlanan=stats["published"], reddedilen=stats["rejected"])
    log.info("günlük özet: %s", stats)
    return stats
