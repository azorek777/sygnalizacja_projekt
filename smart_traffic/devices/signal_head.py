"""Węzeł IIoT: sygnalizatory świetlne (element wykonawczy) z monitorem konfliktów.

Odbiera rozkazy ze sterownika (.../signal/cmd), sprawdza je i dopiero wtedy
"zapala" światła, publikując potwierdzony stan (.../signal/state, retained).
Monitor konfliktów (jak MMU w prawdziwych sterownikach) blokuje rozkaz, który
dawałby jednocześnie zielone/żółte na kolizyjnych kierunkach -- wtedy
sygnalizacja przechodzi w tryb awaryjny (migające żółte) i wysyła alarm.
Tryb awaryjny jest "zatrzaskiwany" do ręcznego resetu: {"reset": true}.
"""
import logging
import time

from .. import config
from ..mqtt_util import MqttNode

log = logging.getLogger("signals")

VALID_STATES = {"green", "yellow", "red", "yellow_blink", "off"}
GO_STATES = {"green", "yellow"}
FAIL_SAFE = {a: "yellow_blink" for a in config.APPROACHES}


def find_conflict(signals: dict):
    """Zwraca opis błędu lub None, jeśli rozkaz jest bezpieczny."""
    if not isinstance(signals, dict) or set(signals) != set(config.APPROACHES):
        return "rozkaz nie zawiera wszystkich wlotów"
    bad = [s for s in signals.values() if s not in VALID_STATES]
    if bad:
        return f"nieznany stan świateł: {bad}"
    active = [p for p, apps in config.PHASES.items() if any(signals[a] in GO_STATES for a in apps)]
    if len(active) > 1:
        return "KONFLIKT: zielone/żółte jednocześnie na kolizyjnych kierunkach"
    return None


class SignalHeads:
    """Logika sygnalizatorów niezależna od MQTT (łatwa do testowania)."""

    def __init__(self):
        self.signals = {a: "red" for a in config.APPROACHES}
        self.fail_safe = False
        self.last_error = None

    def apply(self, cmd: dict):
        """Zwraca (zmieniono: bool, alarm: str|None)."""
        if cmd.get("reset"):
            was = self.fail_safe
            self.fail_safe, self.last_error = False, None
            self.signals = {a: "red" for a in config.APPROACHES}
            return was, None
        if self.fail_safe:
            return False, None
        err = find_conflict(cmd.get("signals"))
        if err:
            self.fail_safe, self.last_error = True, err
            self.signals = dict(FAIL_SAFE)
            return True, err
        changed = cmd["signals"] != self.signals
        self.signals = dict(cmd["signals"])
        return changed, None

    def state(self) -> dict:
        return {"signals": self.signals, "fail_safe": self.fail_safe,
                "error": self.last_error, "ts": time.time()}


class SignalHeadNode:
    def __init__(self):
        self.heads = SignalHeads()
        self.node = MqttNode("signals")
        self.node.on(config.T_SIGNAL_CMD, self._on_cmd)

    def _on_cmd(self, topic, data):
        if not isinstance(data, dict):
            return
        changed, alarm = self.heads.apply(data)
        if alarm:
            log.error("ALARM monitora konfliktów: %s", alarm)
            self.node.publish(config.T_SIGNAL_ALARM, {"alarm": alarm, "cmd": data, "ts": time.time()}, qos=1)
        if changed:
            self.node.publish(config.T_SIGNAL_STATE, self.heads.state(), retain=True, qos=1)

    def run(self):
        self.node.start()
        self.node.publish(config.T_SIGNAL_STATE, self.heads.state(), retain=True, qos=1)
        log.info("Sygnalizatory gotowe")
        try:
            while True:  # heartbeat co 5 s
                time.sleep(5)
                self.node.publish(config.T_SIGNAL_STATE, self.heads.state(), retain=True)
        except KeyboardInterrupt:
            pass
        finally:
            self.node.stop()


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(asctime)s [sygnalizatory] %(message)s")
    SignalHeadNode().run()
