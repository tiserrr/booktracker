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


def test_home_screen_app_status_bar_is_not_translucent(auth_client, client):
    # iOS 26+ blurs the top of a home-screen app drawn under a translucent status bar,
    # and sizes its screen short so the tab bar floats above the bottom edge.
    for html in (auth_client.get("/").text, client.get("/login").text):
        assert "black-translucent" not in html
        assert 'name="apple-mobile-web-app-capable"' in html
