"""Testy REST API backendu (bez brokera -- most MQTT zastąpiony atrapą)."""
import time

import pytest
from fastapi.testclient import TestClient

from smart_traffic import config
from smart_traffic.backend.app import create_app

H = {"X-Admin-Token": config.ADMIN_TOKEN}


@pytest.fixture
def client():
    app = create_app(use_mqtt=False, db_path=":memory:")
    with TestClient(app) as c:
        c.app_ref = app
        yield c


def test_tc23_read_endpoints(client):
    """TC-23: endpointy odczytu zwracają 200 i poprawną strukturę."""
    for path in ("/api/health", "/api/state", "/api/history", "/api/stats", "/api/events", "/api/scenarios"):
        r = client.get(path)
        assert r.status_code == 200, path
    assert len(client.get("/api/scenarios").json()) == 5
    assert client.get("/").status_code == 200          # panel WWW


def test_tc24_admin_requires_token(client):
    """TC-24: polecenia bez poprawnego tokenu są odrzucane (401)."""
    assert client.post("/api/mode", json={"mode": "night"}).status_code == 401
    assert client.post("/api/mode", json={"mode": "night"}, headers={"X-Admin-Token": "zle"}).status_code == 401
    assert client.app_ref.state.bridge.published == []


def test_tc25_command_published_to_mqtt(client):
    """TC-25: polecenie z panelu jest zamieniane na wiadomość MQTT do sterownika."""
    r = client.post("/api/mode", json={"mode": "night"}, headers=H)
    assert r.status_code == 200
    assert (config.T_CTRL_SET_MODE, {"mode": "night"}) in client.app_ref.state.bridge.published
    client.post("/api/override", json={"phase": "EW", "duration": 30}, headers=H)
    assert (config.T_CTRL_SET_OVERRIDE, {"phase": "EW", "duration": 30}) in client.app_ref.state.bridge.published


def test_tc26_input_validation(client):
    """TC-26: niepoprawne dane wejściowe -> 422 i nic nie trafia do MQTT."""
    assert client.post("/api/mode", json={"mode": "turbo"}, headers=H).status_code == 422
    assert client.post("/api/override", json={"phase": "EW", "duration": 500}, headers=H).status_code == 422
    assert client.put("/api/config", json={"min_green": 30, "max_green": 20}, headers=H).status_code == 422
    assert client.post("/api/simulator/scenario", json={"scenario": "xyz"}, headers=H).status_code == 422
    assert client.app_ref.state.bridge.published == []


def test_tc27_mqtt_data_stored_and_served(client):
    """TC-27: dane z MQTT trafiają do stanu, bazy danych i statystyk API."""
    st = client.app_ref.state.system
    now = time.time()
    for i in range(5):
        st.handle(config.T_SENSOR.format(approach="N"), {"queue": 4 + i, "ts": now})
    st.handle(config.T_SIGNAL_ALARM, {"alarm": "KONFLIKT test"})
    st.handle(config.T_DEVICE_STATUS.format(name="controller"), {"online": False})
    s = client.get("/api/state").json()
    assert s["sensors"]["N"]["queue"] == 8 and s["alarm"]["alarm"] == "KONFLIKT test"
    stats = client.get("/api/stats?minutes=5").json()
    n = next(a for a in stats["approaches"] if a["approach"] == "N")
    assert n["max_queue"] == 8 and n["avg_queue"] == 6
    msgs = [e["message"] for e in client.get("/api/events").json()]
    assert any("KONFLIKT" in m for m in msgs) and any("OFFLINE" in m for m in msgs)
