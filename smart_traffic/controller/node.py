"""Węzeł IIoT: sterownik sygnalizacji (odpowiednik sterownika PLC).

Subskrybuje: czujniki, polecenia trybu/priorytetu/konfiguracji.
Publikuje:   rozkazy dla sygnalizatorów, status, zdarzenia, konfigurację.
"""
import logging
import threading
import time

from .. import config
from ..mqtt_util import MqttNode
from .logic import ControllerConfig, TrafficController

log = logging.getLogger("controller")


class ControllerNode:
    def __init__(self):
        self.ctrl = TrafficController(ControllerConfig())
        self.queues = {a: 0 for a in config.APPROACHES}
        self.last_seen = {a: 0.0 for a in config.APPROACHES}
        self.signal_state = None
        self.lock = threading.Lock()
        self.node = MqttNode("controller")
        self.node.on(config.T_SENSOR_ALL, self._on_sensor)
        self.node.on(config.T_SIGNAL_STATE, self._on_signal_state)
        self.node.on(config.T_CTRL_SET_MODE, self._on_mode)
        self.node.on(config.T_CTRL_SET_OVERRIDE, self._on_override)
        self.node.on(config.T_CTRL_SET_CONFIG, self._on_config)

    # -- obsługa wiadomości ------------------------------------------------
    def _on_sensor(self, topic, data):
        a = topic.rsplit("/", 1)[-1]
        if a in self.queues and isinstance(data, dict) and isinstance(data.get("queue"), int):
            with self.lock:
                self.queues[a] = data["queue"]
                self.last_seen[a] = time.time()

    def _on_signal_state(self, topic, data):
        self.signal_state = data

    def _reject(self, text):
        log.warning(text)
        self.node.publish(config.T_CTRL_EVENT, {"level": "error", "message": text, "ts": time.time()})

    def _on_mode(self, topic, data):
        try:
            with self.lock:
                self.ctrl.set_mode(data.get("mode"))
        except (ValueError, AttributeError) as e:
            self._reject(f"Odrzucono polecenie trybu: {e}")

    def _on_override(self, topic, data):
        try:
            with self.lock:
                if data.get("cancel"):
                    self.ctrl.cancel_override()
                else:
                    self.ctrl.request_override(data.get("phase"), float(data.get("duration", 20)))
        except (ValueError, AttributeError, TypeError) as e:
            self._reject(f"Odrzucono polecenie priorytetu: {e}")

    def _on_config(self, topic, data):
        try:
            with self.lock:
                self.ctrl.cfg.update(data)
            self.ctrl._emit("info", f"Zmieniono konfigurację: {data}")
            self.node.publish(config.T_CTRL_CONFIG, self.ctrl.cfg.to_dict(), retain=True, qos=1)
        except (ValueError, AttributeError) as e:
            self._reject(f"Odrzucono konfigurację: {e}")

    # -- pętla sterowania --------------------------------------------------
    def run(self):
        self.node.start()
        # okres karencji na start: dajemy czujnikom czas na pierwszy pomiar
        self.last_seen = {a: time.time() for a in config.APPROACHES}
        self.node.publish(config.T_CTRL_CONFIG, self.ctrl.cfg.to_dict(), retain=True, qos=1)
        log.info("Sterownik uruchomiony (tryb %s)", self.ctrl.mode)
        tick, last_cmd, last_status, prev = 0.25, 0.0, 0.0, None
        last_loop = time.time()
        try:
            while True:
                now = time.time()
                dt, last_loop = now - last_loop, now
                with self.lock:
                    sensors_ok = all(now - t < config.SENSOR_TIMEOUT_S for t in self.last_seen.values())
                    signals = self.ctrl.tick(dt, dict(self.queues), sensors_ok)
                    status = self.ctrl.status()
                    events = self.ctrl.drain_events()
                for level, text in events:
                    log.info(text)
                    self.node.publish(config.T_CTRL_EVENT, {"level": level, "message": text, "ts": now})
                # rozkaz przy każdej zmianie + co 1 s (odświeżanie stanu)
                if signals != prev or now - last_cmd >= 1.0:
                    self.node.publish(config.T_SIGNAL_CMD, {"signals": signals, "ts": now}, qos=1)
                    prev, last_cmd = signals, now
                if now - last_status >= 0.5:
                    status.update({"queues": dict(self.queues), "sensors_ok": sensors_ok,
                                   "config": self.ctrl.cfg.to_dict(), "ts": now})
                    self.node.publish(config.T_CTRL_STATUS, status, retain=True)
                    last_status = now
                time.sleep(tick)
        except KeyboardInterrupt:
            pass
        finally:
            self.node.stop()


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(asctime)s [sterownik] %(message)s")
    ControllerNode().run()
