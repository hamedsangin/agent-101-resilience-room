from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from backend.app import app
from backend.db import get_conn, get_constitution_hash, init_db


@pytest.fixture
def client(tmp_path, monkeypatch):
    test_db = tmp_path / "app_test.db"
    monkeypatch.setattr("backend.config.DB_PATH", test_db)
    init_db(test_db)
    with TestClient(app) as test_client:
        yield test_client


def test_health(client: TestClient):
    response = client.get("/health")
    assert response.status_code == 200
    data = response.json()
    assert data["status"] == "ok"
    assert "constitution_hash" in data


def test_departments_and_subdepartments(client: TestClient):
    res_depts = client.get("/departments")
    assert res_depts.status_code == 200
    depts = res_depts.json()
    assert len(depts) == 3
    assert {d["id"] for d in depts} == {"mobility", "health", "operations"}

    res_sub = client.get("/sub_departments")
    assert res_sub.status_code == 200
    subs = res_sub.json()
    assert len(subs) == 5
