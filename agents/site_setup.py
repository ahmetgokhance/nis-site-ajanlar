"""Site Kurulum ve Tasarım ajanı.

WordPress'e uygulama şifresiyle bağlanır ve siteyi kimse panele girmeden hazırlar:
  1. Eklentiler   Rank Math (SEO + anında dizine ekleme), LiteSpeed Cache (hız), Contact Form 7
  2. Ayarlar      site adı, slogan, saat dilimi, yorumlar kapalı
  3. Tasarım      WordPress'in hazır gelen blok teması (Twenty Twenty-Five) renk ve yazı tipi;
                  logo ve site simgesi marka adından otomatik üretilir
  4. Kategoriler  içerik takviminin ana başlıkları
  5. Sayfalar     Hakkımızda, İletişim, Gizlilik, Çerezler, Yasal uyarı, Yapay zekâ ve editör politikası
  6. Menü         kategoriler + Hakkımızda + İletişim

Her adım tekrar çalıştırılabilir: yapılmış olan atlanır. Tasarım ayarları config/site.yaml'daki
`design` bölümünden okunur; sahibin "rengi değiştir" gibi talimatları bu bölümü değiştirir ve
bir sonraki çalışmada siteye uygulanır.
"""
from __future__ import annotations

import hashlib
import io
import json
import os

from . import activity
from .core import DATA, LLM, load_config, log
from .publisher import WordPress

STATE = DATA / "site_setup.json"
PLUGINS = ["seo-by-rank-math", "litespeed-cache", "contact-form-7"]
DEFAULT_DESIGN = {"primary": "#1f6f50", "accent": "#e8a33d", "background": "#ffffff", "text": "#1c1c1c",
                  "font": "system-ui, -apple-system, 'Segoe UI', Roboto, sans-serif"}
PAGES = {
    "about": "About us: who the brand is (an editorial team, no personal names), what the site covers, how articles are researched, written with AI assistance and checked by editors.",
    "contact": "Contact: a short friendly line inviting readers to send questions or corrections using the form below.",
    "privacy": "Privacy policy compliant with GDPR: data collected (contact form, cookies, analytics, Google AdSense advertising), purposes, legal basis, retention, user rights, how to contact the site.",
    "cookies": "Cookie policy: what cookies are, which ones the site uses (technical, analytics, Google AdSense advertising cookies), how to manage consent and disable them in browsers.",
    "legal": "Legal notice: site ownership described by brand name, terms of use, intellectual property, liability limitations, links to third-party sites and affiliate disclosure.",
    "editorial": "Editorial and AI policy: articles are drafted with AI assistance from multiple reputable sources, reviewed by automated editorial checks for accuracy and naturalness, corrections policy, no medical/financial/legal advice.",
}


def _state() -> dict:
    return json.loads(STATE.read_text(encoding="utf-8")) if STATE.exists() else {}


def _save(st: dict) -> None:
    STATE.parent.mkdir(parents=True, exist_ok=True)
    STATE.write_text(json.dumps(st, ensure_ascii=False, indent=1), encoding="utf-8")


# ------------------------------------------------------------ Görseller

def logo_png(name: str, color: str, size: tuple[int, int] = (600, 150)) -> bytes:
    from PIL import Image, ImageDraw, ImageFont
    img = Image.new("RGBA", size, (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    try:
        font = ImageFont.truetype("DejaVuSans-Bold.ttf", int(size[1] * 0.55))
    except OSError:
        font = ImageFont.load_default()
    box = d.textbbox((0, 0), name, font=font)
    d.text(((size[0] - (box[2] - box[0])) / 2, (size[1] - (box[3] - box[1])) / 2 - box[1]), name, font=font, fill=color)
    buf = io.BytesIO()
    img.save(buf, "PNG")
    return buf.getvalue()


def icon_png(name: str, color: str) -> bytes:
    from PIL import Image, ImageDraw, ImageFont
    img = Image.new("RGBA", (512, 512), color)
    d = ImageDraw.Draw(img)
    try:
        font = ImageFont.truetype("DejaVuSans-Bold.ttf", 320)
    except OSError:
        font = ImageFont.load_default()
    ch = name[:1].upper()
    box = d.textbbox((0, 0), ch, font=font)
    d.text(((512 - (box[2] - box[0])) / 2 - box[0], (512 - (box[3] - box[1])) / 2 - box[1]), ch, font=font, fill="white")
    buf = io.BytesIO()
    img.save(buf, "PNG")
    return buf.getvalue()


def global_styles(design: dict) -> dict:
    return {
        "settings": {"color": {"palette": {"custom": [
            {"slug": "brand", "name": "Brand", "color": design["primary"]},
            {"slug": "accent", "name": "Accent", "color": design["accent"]}]}}},
        "styles": {
            "color": {"background": design["background"], "text": design["text"]},
            "typography": {"fontFamily": design["font"]},
            "elements": {"link": {"color": {"text": design["primary"]}},
                         "button": {"color": {"background": design["primary"], "text": "#ffffff"}},
                         "heading": {"color": {"text": design["text"]}}},
        },
    }


def nav_markup(items: list[tuple[str, str]]) -> str:
    return "".join(f'<!-- wp:navigation-link {json.dumps({"label": label, "url": url}, ensure_ascii=False)} /-->'
                   for label, url in items)


# ------------------------------------------------------------ Adımlar

def ensure_plugins(wp: WordPress) -> list[str]:
    have = {p["plugin"].split("/")[0]: p for p in wp._req("GET", "plugins")}
    done = []
    for slug in PLUGINS:
        p = have.get(slug)
        if not p:
            wp._req("POST", "plugins", json={"slug": slug, "status": "active"})
            done.append(f"{slug} kuruldu")
        elif p.get("status") != "active":
            wp._req("POST", f"plugins/{p['plugin']}", json={"status": "active"})
            done.append(f"{slug} etkinleştirildi")
    return done


def apply_design(wp: WordPress, cfg: dict, st: dict) -> str:
    design = DEFAULT_DESIGN | (cfg.get("design") or {})
    name = cfg["site"].get("name") or "Sitio"
    digest = hashlib.sha1(json.dumps([design, name], sort_keys=True).encode()).hexdigest()[:12]
    if st.get("design_hash") == digest:
        return "değişiklik yok"
    theme = next(iter(wp._req("GET", "themes", params={"status": "active"})), {})
    href = (theme.get("_links", {}).get("wp:user-global-styles") or [{}])[0].get("href")
    if href:
        wp.raw("POST", href, json=global_styles(design))
    logo = wp.upload_image(logo_png(name, design["primary"]), "logo.png", name, "image/png")
    icon = wp.upload_image(icon_png(name, design["primary"]), "site-icon.png", name, "image/png")
    wp._req("POST", "settings", json={"site_logo": logo["id"], "site_icon": icon["id"]})
    st["design_hash"] = digest
    return f"tema: {theme.get('stylesheet', '?')}, ana renk {design['primary']}"


def ensure_pages(wp: WordPress, cfg: dict, llm: LLM, st: dict) -> list[str]:
    pages = st.setdefault("pages", {})
    lang, name = cfg["site"]["language"], cfg["site"].get("name") or "Sitio"
    made = []
    for key, brief in PAGES.items():
        if key in pages:
            continue
        out = llm.complete_json(
            f"Write the '{key}' page for the website {name} ({cfg['site'].get('wordpress_url', '')}), "
            f"topic: {cfg['site'].get('niche', '')}. Language code: {lang}. Native, natural style. "
            "Use only the brand name, never a person's name, never invent addresses, phone numbers or company IDs. "
            f"Content: {brief}\n"
            'Return {"title": "...", "slug": "short-url-slug-in-that-language", "html": "<p>...</p> with <h2> sections"}')
        html = out["html"]
        if key == "contact" and st.get("cf7_id"):
            html += f'\n<!-- wp:shortcode -->[contact-form-7 id="{st["cf7_id"]}"]<!-- /wp:shortcode -->'
        page = wp._req("POST", "pages", json={"title": out["title"], "slug": out.get("slug", key), "content": html,
                                              "status": "publish", "comment_status": "closed"})
        pages[key] = {"id": page["id"], "url": page["link"], "title": out["title"]}
        made.append(out["title"])
        _save(st)
    if "privacy" in pages:
        wp._req("POST", "settings", json={"wp_page_for_privacy_policy": pages["privacy"]["id"]})
    return made


def find_contact_form(wp: WordPress) -> int | None:
    try:
        forms = wp.raw("GET", f"{wp.url}/wp-json/contact-form-7/v1/contact-forms")
        return forms[0]["id"] if forms else None
    except Exception as e:  # eklenti yoksa iletişim sayfası formsuz açılır
        log.warning("iletişim formu bulunamadı: %s", e)
        return None


def ensure_menu(wp: WordPress, cfg: dict, st: dict, categories: list[str]) -> str:
    items = []
    for c in categories[:6]:
        cid = wp.category_id(c)
        if cid:
            items.append((c, wp._req("GET", f"categories/{cid}")["link"]))
    for key in ("about", "contact"):
        if key in st.get("pages", {}):
            items.append((st["pages"][key]["title"], st["pages"][key]["url"]))
    body = {"title": "Menú principal", "status": "publish", "content": nav_markup(items)}
    if st.get("nav_id"):
        wp._req("POST", f"navigation/{st['nav_id']}", json=body)
    else:
        st["nav_id"] = wp._req("POST", "navigation", json=body)["id"]
    return f"{len(items)} bağlantı"


def run(wp: WordPress | None = None, llm: LLM | None = None) -> dict:
    cfg = load_config()
    if not (wp or os.environ.get("WP_URL")):
        log.info("WordPress bilgileri yok; kurulum atlandı")
        return {}
    wp = wp or WordPress()
    llm = llm or LLM.from_config(cfg)
    st = _state()
    with activity.step("site_setup", "Eklentiler kontrol edildi") as s:
        s["yapılan"] = ensure_plugins(wp) or ["hepsi hazır"]
    with activity.step("site_setup", "Genel ayarlar") as s:
        wp._req("POST", "settings", json={
            "title": cfg["site"].get("name", ""), "description": cfg["site"].get("tagline", ""),
            "timezone_string": cfg["site"].get("timezone", "Europe/Madrid"),
            "default_comment_status": "closed", "default_ping_status": "closed"})
        s["site_adı"] = cfg["site"].get("name", "")
    with activity.step("site_setup", "Tasarım uygulandı") as s:
        s["sonuç"] = apply_design(wp, cfg, st)
        _save(st)
    with activity.step("site_setup", "Yasal ve kurumsal sayfalar") as s:
        st.setdefault("cf7_id", find_contact_form(wp))
        s["oluşturulan"] = ensure_pages(wp, cfg, llm, st) or ["hepsi hazır"]
    with activity.step("site_setup", "Kategoriler ve menü") as s:
        cats = cfg.get("categories") or []
        s["menü"] = ensure_menu(wp, cfg, st, cats)
    _save(st)
    return st
