from agents import core, router, site_setup


class FakeWP:
    url = "https://s.test"

    def __init__(self):
        self.calls = []
        self.n = 100

    def _req(self, method, path, **kw):
        self.calls.append((method, path, kw.get("json")))
        if path == "plugins" and method == "GET":
            return [{"plugin": "litespeed-cache/litespeed-cache", "status": "inactive"}]
        if path == "themes":
            return [{"stylesheet": "twentytwentyfive", "_links": {"wp:user-global-styles": [{"href": "https://s.test/gs/7"}]}}]
        if path.startswith("categories/"):
            return {"link": "https://s.test/c/x"}
        self.n += 1
        return {"id": self.n, "link": f"https://s.test/p/{self.n}"}

    def raw(self, method, url, **kw):
        self.calls.append((method, url, kw.get("json")))
        return [{"id": 55}] if "contact-forms" in url else {}

    def upload_image(self, data, filename, alt, content_type="image/jpeg"):
        assert data[:4] == b"\x89PNG"
        self.n += 1
        return {"id": self.n}

    def category_id(self, name):
        return 3


class FakeLLM:
    def complete_json(self, prompt, system=""):
        return {"title": "Página", "slug": "pagina", "html": "<p>Hola</p>"}


def test_site_setup_runs_and_is_idempotent(tmp_path, monkeypatch):
    monkeypatch.setattr(site_setup, "STATE", tmp_path / "s.json")
    monkeypatch.setattr(core, "DATA", tmp_path)
    monkeypatch.setattr(site_setup, "load_config", lambda: {
        "site": {"name": "Celdalia", "language": "es", "niche": "excel"}, "categories": ["Fórmulas"],
        "design": {"primary": "#123456"}})
    wp = FakeWP()
    st = site_setup.run(wp, FakeLLM())
    paths = [c[1] for c in wp.calls]
    assert ("POST", "plugins", {"slug": "seo-by-rank-math", "status": "active"}) in wp.calls
    assert ("POST", "plugins/litespeed-cache/litespeed-cache", {"status": "active"}) in wp.calls
    gs = next(c[2] for c in wp.calls if c[1] == "https://s.test/gs/7")
    assert gs["styles"]["elements"]["link"]["color"]["text"] == "#123456"
    assert len(st["pages"]) == len(site_setup.PAGES) and st["cf7_id"] == 55 and st["nav_id"]
    contact = next(c[2] for c in wp.calls if c[1] == "pages" and "contact-form-7" in c[2]["content"])
    assert 'id="55"' in contact["content"]
    n_pages = paths.count("pages")
    wp.calls.clear()
    site_setup.run(wp, FakeLLM())
    assert [c[1] for c in wp.calls].count("pages") == 0 and "https://s.test/gs/7" not in [c[1] for c in wp.calls]
    assert n_pages == len(site_setup.PAGES)


def test_router_design_color_validation():
    cfg = {"limits": {"max_posts_per_day": 4}}
    assert router.set_config(cfg, "design.primary", "#AA3300") == "design.primary = #AA3300"
    assert "#RRGGBB" in router.set_config(cfg, "design.primary", "kırmızı")
    assert cfg["design"]["primary"] == "#AA3300"


def test_nav_markup():
    assert site_setup.nav_markup([("Fórmulas", "https://s/c")]) == \
        '<!-- wp:navigation-link {"label": "Fórmulas", "url": "https://s/c"} /-->'
