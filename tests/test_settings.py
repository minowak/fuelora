from conftest import login


def test_change_password(client):
    login(client)
    response = client.post(
        "/settings/password",
        data={
            "current_password": "testpass",
            "new_password": "newsecret123",
            "confirm_password": "newsecret123",
        },
        follow_redirects=False,
    )
    assert response.status_code == 303

    client.get("/logout")
    assert login(client, password="testpass").status_code == 401
    assert login(client, password="newsecret123").status_code == 303


def test_rejects_mismatched_passwords(client):
    login(client)
    response = client.post(
        "/settings/password",
        data={
            "current_password": "testpass",
            "new_password": "newsecret123",
            "confirm_password": "different123",
        },
    )
    assert response.status_code == 400
    assert "do not match" in response.text
