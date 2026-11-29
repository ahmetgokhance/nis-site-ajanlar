"""Komut satırı: python run.py <komut>

  niche-research   Niş Araştırmacı: aday nişleri puanlar, data/niche_report.md yazar
  market-report    Paralel dil ölçümlerini birleştirip raporu yazar
  topic-scout      Konu Kaşifi: yüksek ödeyen dillerde en çok okunan konulardan yeni niş adayı bulur
  market-research  Pazar Araştırmacı: niş x dil matrisini ölçer, data/market/report.md yazar
  choose-niche     Strateji Direktörü: raporun en iyisini seçer, site adı önerir
  plan             Anahtar Kelime Analisti: içerik takvimi üretir
  site-setup       Site Kurulum ajanı: eklentiler, tasarım, logo, yasal sayfalar, menü
  daily            Günlük üretim ve yayın hattı
  instruction      Talimat Yönlendirici: ISSUE_TITLE / ISSUE_BODY ortam değişkenlerinden talimatı uygular
  durum [N|id]     Terminalde son N çalışmayı (varsayılan 10) ya da bir çalışmanın adımlarını gösterir
"""
import logging
import os
import sys
from pathlib import Path

from agents import activity, keyword_analyst, market_research, niche_researcher, topic_scout, pipeline, router, site_setup, status, strategy

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")

COMMANDS = {
    "niche-research": ("Niş araştırması", lambda: niche_researcher.run()),
    "topic-scout": ("Yeni niş adayı keşfi", lambda: topic_scout.run()),
    "market-research": ("Niş x dil pazar araştırması", lambda: market_research.run(
        langs=os.environ["LANGS"].split(",") if os.environ.get("LANGS") else None, shard=bool(os.environ.get("LANGS")))),
    "market-report": ("Pazar raporu (birleştirme)", lambda: market_research.report_from_shards()),
    "choose-niche": ("Niş ve site adı seçimi", lambda: strategy.choose_niche()),
    "plan": ("İçerik takvimi", lambda: keyword_analyst.plan()),
    "site-setup": ("Site kurulumu ve tasarım", lambda: site_setup.run()),
    "daily": ("Günlük yayın", lambda: pipeline.run_daily()),
    "instruction": ("Talimat", lambda: Path(os.environ.get("REPLY_FILE", "reply.md")).write_text(
        activity.redact(router.handle(os.environ.get("ISSUE_TITLE", ""), os.environ.get("ISSUE_BODY", ""))), encoding="utf-8")),
}

if __name__ == "__main__":
    if len(sys.argv) >= 2 and sys.argv[1] == "durum":
        status.main(sys.argv[2:])
        sys.exit(0)
    if len(sys.argv) != 2 or sys.argv[1] not in COMMANDS:
        print(__doc__)
        sys.exit(2)
    title, fn = COMMANDS[sys.argv[1]]
    with activity.run(sys.argv[1], title):
        fn()
