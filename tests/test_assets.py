import re


def test_pages_link_versioned_assets(client):
    html = client.get("/login").text
    css = re.search(r'href="(/static/css/app\.css\?v=[0-9a-f]{10})"', html)
    js = re.search(r'src="(/static/js/app\.js\?v=[0-9a-f]{10})"', html)
    assert css and js


def test_versioned_assets_cache_for_a_year(client):
    url = re.search(r'href="(/static/css/app\.css\?v=[0-9a-f]+)"', client.get("/login").text).group(1)
    r = client.get(url)
    assert r.status_code == 200 and r.headers["cache-control"] == "public, max-age=31536000, immutable"


def test_unversioned_assets_revalidate(client):
    r = client.get("/static/css/app.css")
    assert r.status_code == 200 and r.headers["cache-control"] == "no-cache"
