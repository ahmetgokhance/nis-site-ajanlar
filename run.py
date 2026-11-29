"""Komut satırı: python run.py <komut>

  niche-research   Niş Araştırmacı: aday nişleri puanlar, data/niche_report.md yazar
  choose-niche     Strateji Direktörü: raporun en iyisini seçer, site adı önerir
  plan             Anahtar Kelime Analisti: içerik takvimi üretir
  daily            Günlük üretim ve yayın hattı
  instruction      Talimat Yönlendirici: ISSUE_TITLE / ISSUE_BODY ortam değişkenlerinden talimatı uygular
"""
import logging
import os
import sys
from pathlib import Path

from agents import keyword_analyst, niche_researcher, pipeline, router, strategy

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")

COMMANDS = {
    "niche-research": lambda: niche_researcher.run(),
    "choose-niche": lambda: strategy.choose_niche(),
    "plan": lambda: keyword_analyst.plan(),
    "daily": lambda: pipeline.run_daily(),
    "instruction": lambda: Path(os.environ.get("REPLY_FILE", "reply.md")).write_text(
        router.handle(os.environ.get("ISSUE_TITLE", ""), os.environ.get("ISSUE_BODY", "")), encoding="utf-8"),
}

if __name__ == "__main__":
    if len(sys.argv) != 2 or sys.argv[1] not in COMMANDS:
        print(__doc__)
        sys.exit(2)
    COMMANDS[sys.argv[1]]()
