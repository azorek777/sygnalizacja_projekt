"""Test systemowy (end-to-end): broker + sterownik + sygnalizatory jako osobne procesy."""
import json
import os
import subprocess
import sys
import time

import pytest

from smart_traffic import config
from smart_traffic.broker.mini_broker import start_in_thread
from tests.conftest import free_port
from tests.test_mqtt_broker import Collector

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


@pytest.fixture(scope="module")
def system():
    port = free_port()
    start_in_thread(port=port)
    env = {**os.environ, "MQTT_PORT": str(port), "PYTHONPATH": ROOT}
    procs = [subprocess.Popen([sys.executable, "-m", m], cwd=ROOT, env=env,
                              stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
             for m in ("smart_traffic.devices.signal_head", "smart_traffic.controller.node")]
    obs = Collector(port, "test-observer", config.T_ALL)
    time.sleep(2)
    yield port, obs
    for p in procs:
        p.terminate()
        p.wait(5)


def latest(obs, topic):
    for t, p, _ in reversed(obs.msgs):
        if t == topic:
            return json.loads(p)
    return None


def feed(obs, queues, seconds):
    t0 = time.time()
    while time.time() - t0 < seconds:
        for a, q in queues.items():
            obs.c.publish(config.T_SENSOR.format(approach=a), json.dumps({"queue": q, "ts": time.time()}))
        time.sleep(0.5)


def test_tc28_e2e_sensor_to_signal(system):
    """TC-28: kolejka tylko na osi EW => po kilkunastu s sygnalizatory pokazują zielone dla E i W."""
    port, obs = system
    feed(obs, {"N": 0, "S": 0, "E": 7, "W": 5}, 16)
    st = latest(obs, config.T_SIGNAL_STATE)
    assert st["signals"]["E"] == "green" and st["signals"]["W"] == "green"
    assert st["signals"]["N"] == "red" and not st["fail_safe"]


def test_tc29_e2e_emergency_override(system):
    """TC-29: polecenie priorytetu przez MQTT => zielone dla osi NS w ciągu ~8 s."""
    port, obs = system
    obs.c.publish(config.T_CTRL_SET_OVERRIDE, json.dumps({"phase": "NS", "duration": 30}))
    feed(obs, {"N": 0, "S": 0, "E": 7, "W": 5}, 9)
    st = latest(obs, config.T_SIGNAL_STATE)
    assert st["signals"]["N"] == "green" and st["signals"]["E"] == "red"
    status = latest(obs, config.T_CTRL_STATUS)
    assert status["override"]["phase"] == "NS"


def test_tc30_e2e_conflict_monitor(system):
    """TC-30: kolizyjny rozkaz => alarm MQTT i migające żółte; reset przywraca pracę."""
    port, obs = system
    bad = {"N": "green", "S": "red", "E": "green", "W": "red"}
    obs.c.publish(config.T_SIGNAL_CMD, json.dumps({"signals": bad}))
    time.sleep(1.5)
    assert latest(obs, config.T_SIGNAL_ALARM) is not None
    assert latest(obs, config.T_SIGNAL_STATE)["fail_safe"] is True
    obs.c.publish(config.T_SIGNAL_CMD, json.dumps({"reset": True}))
    time.sleep(2)
    st = latest(obs, config.T_SIGNAL_STATE)
    assert st["fail_safe"] is False and "yellow_blink" not in st["signals"].values()
