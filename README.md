# nis-site-ajanlar

Tam otomatik, çok dilli niş site yayıncılığı için AI ajan ekibi. Sadece domain ve Hostinger ücretlidir; geri kalan her şey ücretsiz katmanlarla çalışır (Gemini API, GitHub Actions, Pollinations, Wikipedia API).

Plan dokümanı: [Otomatik çok dilli niş site planı](https://claude.ai/artifact/PPVZtPfHqXgYdSAAepkJJA)

## Ajanlar

| Ajan | Dosya | Durum |
| --- | --- | --- |
| Strateji Direktörü | `agents/strategy.py` | Hazır |
| Niş Araştırmacı | `agents/niche_researcher.py` | Hazır |
| Anahtar Kelime Analisti | `agents/keyword_analyst.py` | Hazır |
| Kaynak Araştırmacı | `agents/source_researcher.py` | Hazır |
| Yazar | `agents/writer.py` | Hazır |
| Ana Dil Editörü | `agents/native_editor.py` | Hazır |
| Editör / Kalite Kontrol | `agents/editor.py` | Hazır |
| Uyum Denetçisi | `agents/compliance.py` | Hazır |
| Görsel Tasarımcı | `agents/image_designer.py` | Hazır |
| SEO Uzmanı | `agents/seo.py` | Hazır |
| Yayıncı | `agents/publisher.py` | Hazır |
| Reklam Yerleşim | `agents/ad_placement.py` | Hazır (AdSense onayından sonra devreye girer) |
| Genel Yayın Yönetmeni (hat) | `agents/pipeline.py` | Hazır |
| Talimat Yönlendirici | `agents/router.py` | Hazır |
| Analitik ve Gelir | `agents/analytics.py` | Faz 2 |
| Sosyal Medya / Dağıtım | `agents/distributor.py` | Faz 2 |

## Akış

1. **Niş araştırması** (`.github/workflows/niche-research.yml`): her pazartesi ve elle çalıştırılabilir. Aday nişleri Google otomatik tamamlama, Wikipedia görüntülenme sayısı ve hedef dil/kaynak dil içerik açığına göre puanlar. Rapor: `data/niche_report.md`. Gemini anahtarı varsa Strateji Direktörü en iyi nişi seçer ve site adı önerir (`data/site_names.json`).
2. **Günlük yayın** (`.github/workflows/daily.yml`): günde iki kez çalışır. Takvim azaldıysa yeni başlık üretir, sonra her yazı için: kaynak araştırması, yazım, editör puanı (7/10 altı yeniden yazılır, 2 denemede geçemezse reddedilir), uyum kontrolü, görseller, SEO, WordPress'e yayın. Günlük limit `config/site.yaml` içinde (`posts_per_day: 2`).

## Ajanlara talimat vermek

Repoda **"talimat" etiketli bir issue** açın. İsterseniz gövdenin ilk satırına `kime: writer` gibi bir ajan yazın, yoksa `kime: otomatik`. Talimat Yönlendirici işi ilgili ajan(lar)a böler. Örneğin "yazılar daha kısa olsun, günde 3 yazı" derseniz Yazar'a kalıcı not düşer, Yayıncı'nın günlük limiti değişir. Ajanlar sonucu mesaj panosuna (`data/messages.json`) yazar, özet de issue'ya yorum olarak eklenir ve issue kapanır.

Ajanlar kendi aralarında da aynı panodan konuşur: Editör puan düşükse Yazar'a geri bildirim gönderir, Uyum Denetçisi durdurduğu yazıyı Strateji'ye bildirir, SEO hazır olduğunu Yayıncı'ya iletir.

## Dil kalitesi

Yazılar İngilizceden çevrilmez. Olgu notlarından doğrudan İspanyolca yazılır. Ardından şu adımlardan geçer:

1. **Ana Dil Editörü:** İngilizceden kalma kalıpları, yapay zekâ klişelerini ve akışı düzeltir (`config/style_es.yaml`: klişe listesi, calco listesi, terim sözlüğü).
2. **LanguageTool:** Ücretsiz yazım ve dilbilgisi denetimi yapar. Bulunan hatalar düzeltilir ve metin yeniden denetlenir.
3. **Editör:** İçerik puanı ve ayrı bir "doğallık" puanı verir, ikisinden düşük olan geçerli sayılır. Kalan her dilbilgisi hatası puandan düşer. 7/10 altındaki yazı yayınlanmaz.

Hiçbir otomatik sistem %100 hatasız metni garanti edemez. Bu katmanlar hatayı en aza indirmek ve metnin ana dilde yazılmış gibi okunmasını sağlamak içindir.

## İzleme paneli

Her çalışmada ajanlar ne yaptıklarını adım adım `data/runs/` klasörüne yazar (hangi ajan, hangi yazı, puan, süre, hata). Bunu iki yerden takip edebilirsiniz:

- **Web paneli** (`docs/index.html`, ücretsiz GitHub Pages): canlı "şu an ne çalışıyor", 14 ajanın son işi, tüm geçmiş (adım adım zaman çizelgesi ve terminal görünümü), yazılar ve niş raporu. Açmak için bir kez: **Settings > Pages > Build and deployment > Source: Deploy from a branch**, Branch: `main`, klasör: `/docs`, **Save**. Birkaç dakika sonra adres: `https://<kullanıcı>.github.io/nis-site-ajanlar/`
- **Terminal**: `git pull` sonra `python run.py durum` (son 10 çalışma) veya `python run.py durum <id>` (bir çalışmanın tüm adımları).

Not: repo herkese açık olduğu için panel adresi de herkese açıktır (zaten repodaki verileri gösterir; şifre veya anahtar içermez).

## Kurulum (bir kez)

GitHub reposunda **Settings > Secrets and variables > Actions**:

| Ad | Tür | Ne zaman |
| --- | --- | --- |
| `GEMINI_API_KEY` | Secret | Hemen (aistudio.google.com, ücretsiz) |
| `GROQ_API_KEY`, `OPENROUTER_API_KEY` | Secret | İsteğe bağlı yedek LLM'ler |
| `WP_URL`, `WP_USER`, `WP_APP_PASSWORD` | Secret | WordPress kurulunca (Kullanıcılar > Profil > Uygulama şifreleri) |
| `ADSENSE_CLIENT`, `ADSENSE_SLOT_INARTICLE` | Secret | AdSense onayından sonra |
| `TELEGRAM_BOT_TOKEN`, `TELEGRAM_CHAT_ID` | Secret | İsteğe bağlı hata bildirimi |
| `PIPELINE_ENABLED` = `true` | Variable | Her şey hazır olunca günlük yayını açar |

## Yerel çalıştırma

```bash
pip install -r requirements.txt
python run.py niche-research
python -m pytest -q
```

## Uyum kuralları

- Başka sitelerin makaleleri çevrilmez. Kaynaklardan sadece olgular not edilir, yazı özgün yazılır.
- Sağlık, finans, hukuk gibi YMYL konular otomatik engellenir.
- Toplu üretim yok: günde 2-4 yazı.
