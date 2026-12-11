"""Backend + panel administratora (FastAPI).

* subskrybuje całe drzewo tematów skrzyżowania (smartcity/skrzyzowanie1/#)
* zapisuje historię do SQLite
* udostępnia REST API (dokumentacja Swagger: http://127.0.0.1:8000/docs)
* wysyła stan na żywo do przeglądarki przez WebSocket (/ws)
* polecenia z panelu (wymagają nagłówka X-Admin-Token) zamienia na
  wiadomości MQTT do sterownika / symulatora / sygnalizatorów
"""
import asyncio
import copy
import logging
import os
import threading
import time
from contextlib import asynccontextmanager
from typing import Literal, Optional

from fastapi import Depends, FastAPI, Header, HTTPException, WebSocket, WebSocketDisconnect
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from .. import config
from ..devices.traffic_model import SCENARIO_LABELS, SCENARIOS
from .db import Database

log = logging.getLogger("backend")
WEB_DIR = os.path.join(os.path.dirname(__file__), "..", "web")


# ---------------------------------------------------------------------------
# Stan systemu (ostatnie znane wartości z MQTT)
# ---------------------------------------------------------------------------
class SystemState:
    def __init__(self, db: Database):
        self.db = db
        self.lock = threading.Lock()
        self.sensors = {}
        self.signals = None
        self.controller = None
        self.ctrl_config = None
        self.simulator = None
        self.devices = {}
        self.alarm = None
        self.mqtt_connected = False
        self._last_signals = None

    def handle(self, topic: str, data):
        """Rozdziela wiadomość MQTT wg tematu."""
        base = config.BASE + "/"
        if not topic.startswith(base):
            return
        rel = topic[len(base):]
        with self.lock:
            if rel.startswith("sensor/") and isinstance(data, dict):
                a = rel.split("/")[1]
                self.sensors[a] = data
                self.db.add_reading(a, data.get("queue", 0), data.get("ts"))
            elif rel == "signal/state" and isinstance(data, dict):
                self.signals = data
                sig = data.get("signals")
                if sig != self._last_signals:
                    self._last_signals = sig
                    self.db.add_signal_change(sig)
                if not data.get("fail_safe"):
                    self.alarm = None
            elif rel == "signal/alarm" and isinstance(data, dict):
                self.alarm = data
                self.db.add_event("error", "sygnalizatory", data.get("alarm", "alarm"))
            elif rel == "controller/status":
                self.controller = data
            elif rel == "controller/config":
                self.ctrl_config = data
            elif rel == "controller/event" and isinstance(data, dict):
                self.db.add_event(data.get("level", "info"), "sterownik", data.get("message", ""), data.get("ts"))
            elif rel == "simulator/status":
                self.simulator = data
            elif rel.startswith("device/") and isinstance(data, dict):
                name = rel.split("/")[1]
                online = bool(data.get("online"))
                if self.devices.get(name, {}).get("online") != online:
                    self.db.add_event("info" if online else "error", "urządzenia",
                                      f"Urządzenie '{name}' {'online' if online else 'OFFLINE'}")
                self.devices[name] = {"online": online, "ts": data.get("ts")}

    def snapshot(self) -> dict:
        with self.lock:
            now = time.time()
            sensors = {a: {**v, "age_s": round(now - v.get("ts", now), 1)} for a, v in self.sensors.items()}
            return copy.deepcopy({
                "ts": now,
                "mqtt_connected": self.mqtt_connected,
                "sensors": sensors,
                "signals": self.signals,
                "controller": self.controller,
                "config": self.ctrl_config,
                "simulator": self.simulator,
                "devices": self.devices,
                "alarm": self.alarm,
            })


# ---------------------------------------------------------------------------
# Most MQTT
# ---------------------------------------------------------------------------
class MqttBridge:
    def __init__(self, state: SystemState):
        from ..mqtt_util import MqttNode
        self.state = state
        self.node = MqttNode("backend")
        self.node.on(config.T_ALL, state.handle)

    def start(self):
        def run():
            try:
                self.node.start(wait=3600)
            except Exception:  # noqa: BLE001
                log.exception("Nie udało się połączyć z brokerem")
        threading.Thread(target=run, daemon=True).start()

    @property
    def connected(self):
        return self.node.connected

    def publish(self, topic, data, retain=False):
        self.node.publish(topic, data, retain=retain, qos=1)

    def stop(self):
        self.node.stop()


class FakeBridge:
    """Zastępczy most do testów API (bez brokera) -- zapamiętuje publikacje."""
    connected = True

    def __init__(self, state=None):
        self.published = []

    def start(self):
        pass

    def publish(self, topic, data, retain=False):
        self.published.append((topic, data))

    def stop(self):
        pass


# ---------------------------------------------------------------------------
# Modele danych wejściowych (walidacja przez Pydantic)
# ---------------------------------------------------------------------------
class ModeIn(BaseModel):
    mode: Literal["adaptive", "fixed", "night"]


class OverrideIn(BaseModel):
    phase: Literal["NS", "EW"]
    duration: int = Field(20, ge=5, le=120)


class ScenarioIn(BaseModel):
    scenario: str


class SensorFaultIn(BaseModel):
    active: bool


class ConfigIn(BaseModel):
    min_green: Optional[float] = Field(None, ge=3, le=60)
    max_green: Optional[float] = Field(None, ge=5, le=180)
    fixed_green: Optional[float] = Field(None, ge=5, le=120)
    yellow: Optional[float] = Field(None, ge=3, le=5)
    all_red: Optional[float] = Field(None, ge=1, le=5)
    gap_threshold: Optional[int] = Field(None, ge=0, le=10)


# ---------------------------------------------------------------------------
# Aplikacja
# ---------------------------------------------------------------------------
def create_app(use_mqtt: bool = True, db_path: str = None) -> FastAPI:
    db = Database(db_path or config.DB_PATH)
    state = SystemState(db)
    bridge = MqttBridge(state) if use_mqtt else FakeBridge(state)

    @asynccontextmanager
    async def lifespan(app):
        db.prune()
        db.add_event("info", "backend", "Backend uruchomiony")
        bridge.start()
        yield
        bridge.stop()

    app = FastAPI(title="Smart Traffic IIoT – API",
                  description="REST API inteligentnej sygnalizacji świetlnej (projekt IIoT).",
                  version="1.0.0", lifespan=lifespan)
    app.state.bridge, app.state.db, app.state.system = bridge, db, state

    def require_admin(x_admin_token: str = Header(default="")):
        if x_admin_token != config.ADMIN_TOKEN:
            raise HTTPException(status_code=401, detail="Brak uprawnień – niepoprawny token administratora")

    def admin_log(msg):
        db.add_event("info", "admin", msg)

    # ---- odczyt (publiczny) ----
    @app.get("/api/health", tags=["system"])
    def health():
        snap = state.snapshot()
        return {"status": "ok", "mqtt_connected": bridge.connected, "devices": snap["devices"]}

    @app.get("/api/state", tags=["odczyt"])
    def get_state():
        s = state.snapshot()
        s["mqtt_connected"] = bridge.connected
        return s

    @app.get("/api/history", tags=["odczyt"])
    def get_history(minutes: int = 10, bucket: int = 10):
        if not 1 <= minutes <= 24 * 60:
            raise HTTPException(422, "minutes: 1-1440")
        return db.history(minutes, max(1, bucket))

    @app.get("/api/stats", tags=["odczyt"])
    def get_stats(minutes: int = 60):
        out = db.stats(minutes)
        out["simulator"] = state.snapshot()["simulator"]
        return out

    @app.get("/api/events", tags=["odczyt"])
    def get_events(limit: int = 50):
        return db.events(min(max(limit, 1), 500))

    @app.get("/api/scenarios", tags=["odczyt"])
    def get_scenarios():
        return [{"id": k, "label": SCENARIO_LABELS[k], "rates": v} for k, v in SCENARIOS.items()]

    @app.get("/api/config", tags=["odczyt"])
    def get_config():
        return state.snapshot()["config"]

    # ---- polecenia (wymagają tokenu) ----
    @app.post("/api/auth/check", tags=["admin"], dependencies=[Depends(require_admin)])
    def auth_check():
        return {"ok": True}

    @app.post("/api/mode", tags=["admin"], dependencies=[Depends(require_admin)])
    def set_mode(body: ModeIn):
        bridge.publish(config.T_CTRL_SET_MODE, {"mode": body.mode})
        admin_log(f"Administrator ustawił tryb: {body.mode}")
        return {"ok": True, "sent": body.model_dump()}

    @app.post("/api/override", tags=["admin"], dependencies=[Depends(require_admin)])
    def set_override(body: OverrideIn):
        bridge.publish(config.T_CTRL_SET_OVERRIDE, body.model_dump())
        admin_log(f"Administrator wymusił priorytet fazy {body.phase} na {body.duration} s")
        return {"ok": True, "sent": body.model_dump()}

    @app.delete("/api/override", tags=["admin"], dependencies=[Depends(require_admin)])
    def cancel_override():
        bridge.publish(config.T_CTRL_SET_OVERRIDE, {"cancel": True})
        admin_log("Administrator anulował priorytet")
        return {"ok": True}

    @app.put("/api/config", tags=["admin"], dependencies=[Depends(require_admin)])
    def set_config(body: ConfigIn):
        changes = body.model_dump(exclude_none=True)
        if not changes:
            raise HTTPException(422, "Brak parametrów do zmiany")
        cur = state.snapshot()["config"] or {}
        mn = changes.get("min_green", cur.get("min_green", 0))
        mx = changes.get("max_green", cur.get("max_green", 999))
        if mx < mn:
            raise HTTPException(422, "max_green nie może być mniejsze niż min_green")
        bridge.publish(config.T_CTRL_SET_CONFIG, changes)
        admin_log(f"Administrator zmienił konfigurację: {changes}")
        return {"ok": True, "sent": changes}

    @app.post("/api/simulator/scenario", tags=["symulator"], dependencies=[Depends(require_admin)])
    def set_scenario(body: ScenarioIn):
        if body.scenario not in SCENARIOS:
            raise HTTPException(422, f"Nieznany scenariusz. Dostępne: {list(SCENARIOS)}")
        bridge.publish(config.T_SIM_SET_SCENARIO, {"scenario": body.scenario})
        admin_log(f"Scenariusz ruchu: {SCENARIO_LABELS[body.scenario]}")
        return {"ok": True}

    @app.post("/api/simulator/sensor-fault", tags=["symulator"], dependencies=[Depends(require_admin)])
    def sensor_fault(body: SensorFaultIn):
        bridge.publish(config.T_SIM_SET_SCENARIO, {"sensor_fault": body.active})
        admin_log(f"Symulacja awarii czujników: {'WŁ' if body.active else 'WYŁ'}")
        return {"ok": True}

    @app.post("/api/signal/reset", tags=["admin"], dependencies=[Depends(require_admin)])
    def reset_signals():
        bridge.publish(config.T_SIGNAL_CMD, {"reset": True})
        admin_log("Reset alarmu sygnalizatorów")
        return {"ok": True}

    @app.post("/api/signal/test-conflict", tags=["symulator"], dependencies=[Depends(require_admin)])
    def test_conflict():
        """Wysyła celowo błędny rozkaz (zielone na N i E) -- test monitora konfliktów."""
        bad = {"N": "green", "S": "red", "E": "green", "W": "red"}
        bridge.publish(config.T_SIGNAL_CMD, {"signals": bad, "ts": time.time()})
        admin_log("TEST: wysłano kolizyjny rozkaz do sygnalizatorów")
        return {"ok": True, "sent": bad}

    # ---- WebSocket: stan na żywo ----
    @app.websocket("/ws")
    async def ws(websocket: WebSocket):
        await websocket.accept()
        try:
            while True:
                s = state.snapshot()
                s["mqtt_connected"] = bridge.connected
                await websocket.send_json(s)
                await asyncio.sleep(0.5)
        except (WebSocketDisconnect, RuntimeError):
            pass

    app.mount("/", StaticFiles(directory=WEB_DIR, html=True), name="web")
    return app


if __name__ == "__main__":
    import uvicorn
    logging.basicConfig(level=logging.INFO, format="%(asctime)s [backend] %(message)s")
    app = create_app(use_mqtt=os.getenv("NO_MQTT") != "1")
    uvicorn.run(app, host=config.HTTP_HOST, port=config.HTTP_PORT, log_level="warning")
