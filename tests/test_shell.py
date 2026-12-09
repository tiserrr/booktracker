def test_base_has_manifest_and_theme_color(auth_client):
    html = auth_client.get("/").text
    assert 'rel="manifest"' in html and "/static/manifest.webmanifest" in html
    assert '<meta name="theme-color" content="#1B2238">' in html
    assert "viewport-fit=cover" in html


def test_login_uses_shell(client):
    html = client.get("/login").text
    assert "/static/css/app.css" in html and 'rel="manifest"' in html


def test_no_external_font_requests(auth_client, client):
    for html in (auth_client.get("/").text, client.get("/login").text):
        assert "fonts.googleapis.com" not in html and "fonts.gstatic.com" not in html


def test_nav_center_label_follows_retellings_pref(auth_client):
    html = auth_client.get("/").text
    assert ">Record<" in html and 'href="/record"' in html
    auth_client.patch("/api/v1/preferences", json={"retellings_enabled": False})
    html = auth_client.get("/").text
    assert ">Record<" not in html and ">Log progress<" in html and 'href="/record"' in html


def test_nav_links(auth_client):
    html = auth_client.get("/").text
    for href in ("/", "/library", "/stats", "/account/preferences"):
        assert f'href="{href}"' in html


def test_static_fonts_served(client):
    css = client.get("/static/css/app.css")
    assert css.status_code == 200 and "Newsreader" in css.text and "Sora" in css.text
    for name in ("newsreader-400.woff2", "newsreader-600.woff2", "sora-400.woff2", "sora-600.woff2"):
        r = client.get(f"/static/fonts/{name}")
        assert r.status_code == 200 and r.content[:4] == b"wOF2", name


def test_static_assets_served(client):
    assert client.get("/static/js/htmx.min.js").status_code == 200
    assert client.get("/static/js/app.js").status_code == 200
    m = client.get("/static/manifest.webmanifest").json()
    assert m["theme_color"] == "#1B2238" and m["display"] == "standalone"
    for icon in ("icon-192.png", "icon-512.png", "apple-touch-icon.png"):
        r = client.get(f"/static/icons/{icon}")
        assert r.status_code == 200 and r.content[:8] == b"\x89PNG\r\n\x1a\n", icon


def _rule(css: str, selector: str) -> str:
    start = css.index(selector + " {")
    return css[start:css.index("}", start)]


def test_lamp_glow_is_still_and_reaches_past_the_bottom(client):
    # iPhone home-screen mode: an always-animating layer blurs text above it, and iOS can report
    # the screen a home-bar shorter than it is, leaving a strip under fixed elements.
    css = client.get("/static/css/app.css").text
    glow = _rule(css, ".lamp-glow")
    assert "animation" not in glow
    assert "bottom: -120px" in glow


def test_tabbar_background_continues_below_it(client):
    css = client.get("/static/css/app.css").text
    after = _rule(css, ".tabbar::after")
    assert "top: 100%" in after and "background" in after
