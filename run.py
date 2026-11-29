"""Komut satırı: python run.py <komut>

  niche-research   Niş Araştırmacı: aday nişleri puanlar, data/niche_report.md yazar
  choose-niche     Strateji Direktörü: raporun en iyisini seçer, site adı önerir
  plan             Anahtar Kelime Analisti: içerik takvimi üretir
  daily            Günlük üretim ve yayın hattı
  durum [N|id]     Terminalde son N çalışmayı (varsayılan 10) ya da bir çalışmanın adımlarını gösterir
"""
import logging
import sys

from agents import activity, keyword_analyst, niche_researcher, pipeline, status, strategy

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")

COMMANDS = {
    "niche-research": ("Niş araştırması", lambda: niche_researcher.run()),
    "choose-niche": ("Niş ve site adı seçimi", lambda: strategy.choose_niche()),
    "plan": ("İçerik takvimi", lambda: keyword_analyst.plan()),
    "daily": ("Günlük yayın", lambda: pipeline.run_daily()),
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
