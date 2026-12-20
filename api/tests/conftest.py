import os
import tempfile

import psycopg
from psycopg.conninfo import make_conninfo
import pytest

ADMIN_URL = os.environ.get("FM_TEST_ADMIN_URL", "postgresql://fm:fm@localhost:5432/postgres")
TEST_DB = "firm_memory_test"

os.environ.update({
    "FM_DATABASE_URL": make_conninfo(ADMIN_URL, dbname=TEST_DB),
    "FM_EMBED_PROVIDER": "hash",
    "FM_EMBED_DIM": "512",
    "FM_LLM_PROVIDER": "extractive",
    "FM_DATA_DIR": tempfile.mkdtemp(prefix="fm-test-"),
    "FM_SECRET_KEY": "test-secret-key-that-is-at-least-32-bytes",
    "FM_MIN_SIMILARITY": "0.30",
})


@pytest.fixture(scope="session")
def seeded():
    with psycopg.connect(ADMIN_URL, autocommit=True) as conn:
        conn.execute(f"DROP DATABASE IF EXISTS {TEST_DB} WITH (FORCE)")
        conn.execute(f"CREATE DATABASE {TEST_DB}")
    from app.seed import seed

    ids = seed(verbose=False)
    yield ids
    from app.core.db import close_pool

    close_pool()


@pytest.fixture(scope="session")
def client(seeded):
    from fastapi.testclient import TestClient

    from app.main import app

    with TestClient(app) as c:
        yield c


def login(client, email):
    r = client.post("/v1/auth/login", json={"email": email, "password": "demo-password-123"})
    assert r.status_code == 200, r.text
    return {"Authorization": f"Bearer {r.json()['token']}"}


@pytest.fixture(scope="session")
def as_user(client):
    cache = {}

    def get(email):
        if email not in cache:
            cache[email] = login(client, email)
        return cache[email]
    return get
