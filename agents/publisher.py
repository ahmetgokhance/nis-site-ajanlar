"""Yayıncı: WordPress REST API ile görselleri yükler ve yazıyı yayınlar."""
from __future__ import annotations

import datetime as dt
import os

import markdown
import requests

from . import ad_placement, image_designer, seo
from .core import Article, log


class WordPress:
    def __init__(self, url: str | None = None, user: str | None = None, app_password: str | None = None):
        self.url = (url or os.environ.get("WP_URL", "")).rstrip("/")
        self.auth = (user or os.environ.get("WP_USER", ""), app_password or os.environ.get("WP_APP_PASSWORD", ""))
        if not self.url or not all(self.auth):
            raise RuntimeError("WP_URL, WP_USER, WP_APP_PASSWORD tanımlı değil")
        self.api = f"{self.url}/wp-json/wp/v2"

    def _req(self, method, path, **kw):
        r = requests.request(method, f"{self.api}/{path}", auth=self.auth, timeout=120, **kw)
        r.raise_for_status()
        return r.json()

    def raw(self, method, url, **kw):
        """WordPress'in başka bir REST adresine (eklenti uçları, global stiller) istek."""
        r = requests.request(method, url, auth=self.auth, timeout=120, **kw)
        r.raise_for_status()
        return r.json()

    def upload_image(self, data: bytes, filename: str, alt: str, content_type: str = "image/jpeg") -> dict:
        media = self._req("POST", "media", data=data, headers={
            "Content-Disposition": f'attachment; filename="{filename}"', "Content-Type": content_type})
        self._req("POST", f"media/{media['id']}", json={"alt_text": alt})
        return media

    def category_id(self, name: str) -> int | None:
        if not name:
            return None
        found = self._req("GET", "categories", params={"search": name})
        if found:
            return found[0]["id"]
        return self._req("POST", "categories", json={"name": name})["id"]

    def create_post(self, payload: dict) -> dict:
        return self._req("POST", "posts", json=payload)


def render_html(art: Article, inline_images: dict[str, str]) -> str:
    body = art.body_md
    for marker, html in inline_images.items():
        body = body.replace(f"[IMAGEN: {marker}]", html)
    body = image_designer.MARKER.sub("", body)  # yerleşmeyen işaretleri temizle
    html = markdown.markdown(body, extensions=["tables", "fenced_code"])
    html = ad_placement.insert_ads(html)
    return html + seo.faq_schema(art.body_md)


def publish(art: Article, wp: WordPress) -> Article:
    featured, inline = None, {}
    for i, img in enumerate(art.images):
        try:
            media = wp.upload_image(image_designer.download(img["source_url"]), f"{art.slug}-{i}.jpg", img["alt"])
        except Exception as e:  # görsel hatası yayını durdurmaz
            log.warning("görsel yüklenemedi: %s", e)
            continue
        if img["role"] == "cover":
            featured = media["id"]
        else:
            inline[img["marker"]] = f'\n\n<figure><img src="{media["source_url"]}" alt="{img["alt"]}" loading="lazy"/></figure>\n\n'
    payload = {
        "title": art.title, "slug": art.slug, "status": "publish",
        "content": render_html(art, inline), "excerpt": art.meta_description,
        # Rank Math meta alanları (eklenti REST'te açıksa)
        "meta": {"rank_math_title": art.meta_title, "rank_math_description": art.meta_description,
                 "rank_math_focus_keyword": art.keyword},
    }
    if featured:
        payload["featured_media"] = featured
    cat = wp.category_id(art.cluster)
    if cat:
        payload["categories"] = [cat]
    post = wp.create_post(payload)
    art.wp_id, art.url = post["id"], post["link"]
    art.status = "published"
    art.published_at = dt.datetime.now(dt.timezone.utc).isoformat()
    return art
