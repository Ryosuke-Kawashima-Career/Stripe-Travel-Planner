from fastapi.testclient import TestClient

from travel_planner.app import app


def test_app_smoke_boots_and_serves_health() -> None:
    with TestClient(app) as client:
        response = client.get("/health")
        assert response.status_code == 200
        assert response.json()["status"] == "ok"
