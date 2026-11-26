import os
import tempfile

TEST_DATA_DIR = tempfile.mkdtemp(prefix="fuelora-tests-")
os.environ["FUELORA_DATA_DIR"] = TEST_DATA_DIR
os.environ["FUELORA_USERNAME"] = "admin"
os.environ["FUELORA_PASSWORD"] = "testpass"
os.environ.pop("FUELORA_SECRET_KEY", None)

import pytest  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

from app.auth import hash_password  # noqa: E402
from app.database import Base, SessionLocal, engine, get_db  # noqa: E402
from app.main import app  # noqa: E402
from app.models import User  # noqa: E402


@pytest.fixture
def db():
    Base.metadata.drop_all(bind=engine)
    Base.metadata.create_all(bind=engine)
    with SessionLocal() as session:
        yield session


@pytest.fixture
def client(db):
    db.query(User).delete()
    db.commit()
    db.add(User(username="admin", password_hash=hash_password("testpass")))
    db.commit()

    def override_get_db():
        yield db

    app.dependency_overrides[get_db] = override_get_db
    with TestClient(app) as test_client:
        yield test_client
    app.dependency_overrides.clear()


def login(client: TestClient, username="admin", password="testpass"):
    return client.post(
        "/login",
        data={"username": username, "password": password},
        follow_redirects=False,
    )
