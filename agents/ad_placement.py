"""Reklam Yerleşim ajanı.

- ADSENSE_CLIENT (ca-pub-...) tanımlıysa yazı içine reklam birimleri ekler:
  2. ara başlıktan önce ve "Preguntas frecuentes" bölümünden önce. Auto Ads açıksa Google
  ayrıca kendisi yerleştirir; bu iki nokta yüksek görünürlüklü sabit yerlerdir.
- Yoğunluk kuralları (Google spam güncellemeleri sonrası yayıncı ağlarının önerisi):
  500 kelimeden kısa sayfaya reklam konmaz; her ~400 kelimeye en fazla 1 sabit birim düşer.
- ads.txt dosyasının sitede olup olmadığını kontrol eder ve içeriğini üretir.
"""
from __future__ import annotations

import os
import re

import requests

AD_UNIT = ('<!-- wp:html --><ins class="adsbygoogle" style="display:block; text-align:center;" '
           'data-ad-layout="in-article" data-ad-format="fluid" data-ad-client="{client}" '
           'data-ad-slot="{slot}"></ins><script>(adsbygoogle = window.adsbygoogle || []).push({{}});</script>'
           '<!-- /wp:html -->')
LOADER = ('<script async src="https://pagead2.googlesyndication.com/pagead/js/adsbygoogle.js?client={client}" '
          'crossorigin="anonymous"></script>')


MIN_WORDS = 500
WORDS_PER_UNIT = 400


def word_count(html: str) -> int:
    return len(re.sub(r"<[^>]+>", " ", html).split())


def insert_ads(html: str, client: str | None = None, slot: str | None = None, min_words: int = MIN_WORDS) -> str:
    words = word_count(html)
    if words < min_words:
        return html
    client = client or os.environ.get("ADSENSE_CLIENT")
    slot = slot or os.environ.get("ADSENSE_SLOT_INARTICLE")
    if not client or not slot:
        return html  # AdSense onayı gelene kadar reklamsız
    unit = AD_UNIT.format(client=client, slot=slot)
    h2 = [m.start() for m in re.finditer(r"<h2", html)]
    points = []
    if len(h2) >= 2:
        points.append(h2[1])
    faq = re.search(r"<h2[^>]*>\s*Preguntas frecuentes", html, re.I)
    if faq and faq.start() not in points:
        points.append(faq.start())
    points = points[:max(1, words // WORDS_PER_UNIT)] if min_words else points
    for p in sorted(points, reverse=True):
        html = html[:p] + unit + html[p:]
    return LOADER.format(client=client) + html if points else html


def ads_txt_line(client: str) -> str:
    pub = client.replace("ca-", "")
    return f"google.com, {pub}, DIRECT, f08c47fec0942fa0"


def check_ads_txt(site_url: str, client: str) -> bool:
    try:
        r = requests.get(site_url.rstrip("/") + "/ads.txt", timeout=15)
        return r.ok and client.replace("ca-", "") in r.text
    except requests.RequestException:
        return False
