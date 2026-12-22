import re

from app.ui.format import fmt_num


def test_base_has_manifest_and_theme_color(auth_client):
    html = auth_client.get("/").text
    assert 'rel="manifest"' in html and "/static/manifest.webmanifest" in html
    assert '<meta name="theme-color" content="#F6F6F5">' in html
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
    assert ">Record<" not in html and ">Log<" in html and 'href="/record"' in html


def test_nav_links(auth_client):
    html = auth_client.get("/").text
    for href in ("/", "/library", "/stats", "/account/preferences"):
        assert f'href="{href}"' in html


FONTS = [f"source-serif-{sub}{w}.woff2" for sub in ("", "ext-", "cyr-") for w in (400, 600)]


def test_static_fonts_served(client):
    css = client.get("/static/css/app.css")
    assert css.status_code == 200 and "Source Serif 4" in css.text
    for gone in ("Newsreader", "Sora", "Literata", "#1B2238", "#F0B44C"):
        assert gone.lower() not in css.text.lower(), gone
    for name in FONTS:
        assert f"/static/fonts/{name}" in css.text, name
        r = client.get(f"/static/fonts/{name}")
        assert r.status_code == 200 and r.content[:4] == b"wOF2", name


def test_only_the_book_title_font_is_preloaded(client):
    html = client.get("/login").text
    preloaded = re.findall(r'rel="preload" href="([^"]+)"', html)
    assert preloaded == ["/static/fonts/source-serif-400.woff2", "/static/fonts/source-serif-cyr-400.woff2"]


def test_no_page_keeps_the_dark_theme(auth_client, client):
    pages = [auth_client.get(p).text for p in ("/", "/library", "/record", "/stats", "/account/preferences", "/books/new")]
    for html in [*pages, client.get("/login").text]:
        assert "lamp-glow" not in html and "no-glow" not in html and 'class="orb"' not in html


def test_the_bottom_bars_old_name_is_gone(auth_client, client):
    # An app still open from before the redesign swaps in any page with a ".tabbar", keeping its old styles.
    # Without one it loads the page in full, so the name must never come back.
    for path in ("/", "/library", "/record", "/stats", "/account/preferences", "/books/new"):
        html = auth_client.get(path).text
        assert 'class="bottom-bar"' in html and "tabbar" not in html, path
    for path in ("/login", "/static/css/app.css", "/static/js/app.js"):
        assert "tabbar" not in client.get(path).text, path


def test_font_licence_is_shipped(client):
    text = client.get("/static/fonts/OFL.txt").text
    assert "Adobe" in text.splitlines()[0] and "SIL OPEN FONT LICENSE Version 1.1" in text


def test_big_numbers_use_a_thin_space():
    assert fmt_num(999) == "999"
    assert fmt_num(1000) == "1\u202f000"
    assert fmt_num(1234567.25, 1) == "1\u202f234\u202f567.2"


def test_static_assets_served(client):
    assert client.get("/static/js/htmx.min.js").status_code == 200
    assert client.get("/static/js/app.js").status_code == 200
    m = client.get("/static/manifest.webmanifest").json()
    assert m["theme_color"] == "#F6F6F5" and m["background_color"] == "#F6F6F5" and m["display"] == "standalone"
    for icon in ("icon-192.png", "icon-512.png", "apple-touch-icon.png"):
        r = client.get(f"/static/icons/{icon}")
        assert r.status_code == 200 and r.content[:8] == b"\x89PNG\r\n\x1a\n", icon


def test_home_screen_app_status_bar_is_not_translucent(auth_client, client):
    # iOS 26+ blurs the top of a home-screen app drawn under a translucent status bar,
    # and sizes its screen short so the tab bar floats above the bottom edge.
    for html in (auth_client.get("/").text, client.get("/login").text):
        assert "black-translucent" not in html
        assert 'name="apple-mobile-web-app-capable"' in html
