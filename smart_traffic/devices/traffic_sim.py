"""Węzeł IIoT: symulator ruchu + czujniki pętli indukcyjnych.

Publikuje co 1 s długość kolejki na każdym wlocie (temat .../sensor/<wlot>).
Reaguje na rzeczywisty stan świateł (.../signal/state), a nie na rozkazy
sterownika -- tak jak prawdziwi kierowcy.
Polecenia: .../simulator/set/scenario  {"scenario": "...", "sensor_fault": bool}
"""
import argparse
import logging
import time

from .. import config
from ..mqtt_util import MqttNode
from .traffic_model import SCENARIOS, TrafficModel

log = logging.getLogger("simulator")


class SimulatorNode:
    def __init__(self, scenario="normalny", speed=1.0, seed=None):
        self.model = TrafficModel(scenario, seed=seed)
        self.speed = speed
        self.green = set()
        self.sensor_fault = False
        self.node = MqttNode("simulator")
        self.node.on(config.T_SIGNAL_STATE, self._on_signal_state)
        self.node.on(config.T_SIM_SET_SCENARIO, self._on_set)

    def _on_signal_state(self, topic, data):
        if isinstance(data, dict) and "signals" in data:
            self.green = {a for a, s in data["signals"].items() if s == "green"}

    def _on_set(self, topic, data):
        if not isinstance(data, dict):
            return
        if "scenario" in data and data["scenario"] in SCENARIOS:
            self.model.set_scenario(data["scenario"])
            log.info("Scenariusz -> %s", data["scenario"])
        if "sensor_fault" in data:
            self.sensor_fault = bool(data["sensor_fault"])
            log.warning("Awaria czujników: %s", self.sensor_fault)

    def publish_sensors(self):
        snap = self.model.snapshot()
        now = time.time()
        if not self.sensor_fault:
            for a in config.APPROACHES:
                self.node.publish(config.T_SENSOR.format(approach=a), {
                    "approach": a,
                    "queue": snap["queues"][a],
                    "arrivals_per_min": snap["arrivals_per_min"][a],
                    "ts": now,
                })
        snap.update({"sensor_fault": self.sensor_fault, "ts": now})
        self.node.publish(config.T_SIM_STATUS, snap, retain=True)

    def run(self):
        self.node.start()
        log.info("Symulator działa (scenariusz=%s, prędkość=x%s)", self.model.scenario, self.speed)
        tick, last_pub, last_loop = 0.25, 0.0, time.time()
        try:
            while True:
                now = time.time()
                dt, last_loop = now - last_loop, now
                self.model.step(dt * self.speed, self.green)
                if time.time() - last_pub >= 1.0:
                    self.publish_sensors()
                    last_pub = time.time()
                time.sleep(tick)
        except KeyboardInterrupt:
            pass
        finally:
            self.node.stop()


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--scenario", default="normalny", choices=list(SCENARIOS))
    ap.add_argument("--speed", type=float, default=1.0)
    args = ap.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s [symulator] %(message)s")
    SimulatorNode(args.scenario, args.speed).run()
