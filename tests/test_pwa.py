from conftest import login


def test_manifest_is_public(client):
    response = client.get("/manifest.webmanifest")
    assert response.status_code == 200
    assert "application/manifest+json" in response.headers["content-type"]
    data = response.json()
    assert data["display"] == "standalone"
    assert data["start_url"] == "/"
    assert [icon["sizes"] for icon in data["icons"]] == ["192x192", "512x512"]


def test_service_worker_is_public_and_root_scoped(client):
    response = client.get("/service-worker.js")
    assert response.status_code == 200
    assert "javascript" in response.headers["content-type"]
    assert response.headers["service-worker-allowed"] == "/"
    assert "fuelora-v2" in response.text


def test_icons_are_available(client):
    for name in ("icon-192.png", "icon-512.png", "apple-touch-icon.png"):
        response = client.get(f"/static/icons/{name}")
        assert response.status_code == 200
        assert response.headers["content-type"] == "image/png"


def test_icon_font_is_served(client):
    response = client.get("/static/vendor/bootstrap-icons/bootstrap-icons.css")
    assert response.status_code == 200
    assert "bootstrap-icons" in response.text
    font = client.get("/static/vendor/bootstrap-icons/fonts/bootstrap-icons.woff2")
    assert font.status_code == 200
    assert font.content[:4] == b"wOF2"


def test_pwa_metadata_and_yearly_spacing(client):
    login(client)
    for path in (
        "/",
        "/stats/fuel",
        "/stats/costs",
        "/stats/distance",
        "/charts",
    ):
        html = client.get(path).text
        assert 'rel="manifest"' in html
        assert 'rel="apple-touch-icon"' in html
        assert "bootstrap-icons.css" in html
        assert "bi-car-front" in html
        assert "bi-graph-up" in html
        assert "bi-droplet" in html
        assert "bi-cash-coin" in html
        if path != "/":
            assert 'class="panel yearly-panel"' in html
