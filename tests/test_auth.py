from conftest import login


def test_dashboard_requires_login(client):
    response = client.get("/", follow_redirects=False)
    assert response.status_code == 303
    assert "/login" in response.headers["location"]


def test_login_with_wrong_password(client):
    response = login(client, password="wrong")
    assert response.status_code == 401
    assert "Invalid username or password" in response.text


def test_login_and_logout(client):
    assert login(client).status_code == 303
    assert client.get("/", follow_redirects=False).status_code == 200
    assert client.get("/logout", follow_redirects=False).status_code == 303
    assert client.get("/", follow_redirects=False).status_code == 303


def test_static_files_are_public(client):
    response = client.get("/static/css/style.css")
    assert response.status_code == 200
