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
    assert len(subs) == 9
    assert {s["id"] for s in subs} == {
        "traffic", "transit", "parking",
        "weather", "meteo", "medical",
        "events", "venues", "civil_protection",
    }


def test_mock_endpoints(client: TestClient):
    res_hosp = client.get("/api/mock/hospital_capacity")
    assert res_hosp.status_code == 200
    hosp_data = res_hosp.json()
    assert "emergency_department" in hosp_data
    assert hosp_data["hospital_id"] == "san_maurizio_bozen"

    res_cp = client.get("/api/mock/civil_protection")
    assert res_cp.status_code == 200
    cp_data = res_cp.json()
    assert "inventory" in cp_data
    assert "cooling_station" in cp_data["inventory"]
