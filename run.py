"""Komut satırı: python run.py <komut>

  niche-research   Niş Araştırmacı: aday nişleri puanlar, data/niche_report.md yazar
  choose-niche     Strateji Direktörü: raporun en iyisini seçer, site adı önerir
  plan             Anahtar Kelime Analisti: içerik takvimi üretir
  daily            Günlük üretim ve yayın hattı
"""
import logging
import sys

from agents import keyword_analyst, niche_researcher, pipeline, strategy

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")

COMMANDS = {
    "niche-research": lambda: niche_researcher.run(),
    "choose-niche": lambda: strategy.choose_niche(),
    "plan": lambda: keyword_analyst.plan(),
    "daily": lambda: pipeline.run_daily(),
}

if __name__ == "__main__":
    if len(sys.argv) != 2 or sys.argv[1] not in COMMANDS:
        print(__doc__)
        sys.exit(2)
    COMMANDS[sys.argv[1]]()
