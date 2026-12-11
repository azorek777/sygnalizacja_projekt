"""Testy jednostkowe logiki sterownika (bez MQTT)."""
import random

import pytest

from smart_traffic.config import APPROACHES
from smart_traffic.controller.logic import ControllerConfig, TrafficController
from smart_traffic.devices.signal_head import find_conflict

DT = 0.25


def run(ctrl, seconds, queues, sensors_ok=True):
    """Uruchamia sterownik i zwraca listę (czas, faza, etap, sygnały)."""
    out, t = [], 0.0
    for _ in range(int(seconds / DT)):
        q = queues(t) if callable(queues) else queues
        sig = ctrl.tick(DT, q, sensors_ok)
        t += DT
        out.append((t, ctrl.phase, ctrl.stage, sig))
    return out


def green_periods(trace):
    """Długości kolejnych okresów zielonego [(faza, czas)]."""
    periods, cur, start = [], None, None
    for t, ph, st, _ in trace:
        key = ph if st == "green" else None
        if key != cur:
            if cur is not None:
                periods.append((cur, t - start))
            cur, start = key, t
    return periods


def test_tc01_never_conflicting_signals():
    """TC-01: przez 3 h losowego ruchu i losowych poleceń nigdy nie ma kolizyjnych świateł."""
    rng = random.Random(42)
    ctrl = TrafficController()
    for step in range(int(3 * 3600 / DT)):
        if step % 400 == 0:
            r = rng.random()
            if r < 0.1:
                ctrl.set_mode(rng.choice(["adaptive", "fixed", "night"]))
            elif r < 0.2:
                ctrl.request_override(rng.choice(["NS", "EW"]), rng.randint(5, 60))
        q = {a: rng.randint(0, 15) for a in APPROACHES}
        sig = ctrl.tick(DT, q, sensors_ok=rng.random() > 0.05)
        assert find_conflict(sig) is None, sig


def test_tc02_min_green_respected():
    """TC-02: zielone w trybie adaptacyjnym trwa co najmniej min_green."""
    rng = random.Random(1)
    ctrl = TrafficController(ControllerConfig(min_green=8))
    trace = run(ctrl, 1800, lambda t: {a: rng.randint(0, 3) for a in APPROACHES})
    periods = green_periods(trace)[1:-1]
    assert periods and all(d >= 8 - DT for _, d in periods)


def test_tc03_max_green_respected():
    """TC-03: przy dużych kolejkach na obu osiach zielone nie przekracza max_green."""
    ctrl = TrafficController(ControllerConfig(max_green=30))
    trace = run(ctrl, 600, {a: 20 for a in APPROACHES})
    periods = green_periods(trace)[:-1]
    assert periods and all(d <= 30 + DT for _, d in periods)


def test_tc04_yellow_and_all_red_durations():
    """TC-04: żółte trwa 3 s, a wszystkie czerwone 2 s."""
    ctrl = TrafficController(ControllerConfig(yellow=3, all_red=2), mode="fixed")
    trace = run(ctrl, 200, {a: 1 for a in APPROACHES})
    durations = {"yellow": [], "all_red": []}
    cur, start = None, 0
    for t, _, st, _ in trace:
        if st != cur:
            if cur in durations:
                durations[cur].append(t - start)
            cur, start = st, t
    assert all(abs(d - 3) <= DT for d in durations["yellow"])
    assert all(abs(d - 2) <= DT for d in durations["all_red"])


def test_tc05_rest_in_green_when_no_demand():
    """TC-05: gdy nikt nie czeka na czerwonym, zielone zostaje (brak zbędnych zmian)."""
    ctrl = TrafficController()
    run(ctrl, 300, {"N": 3, "S": 2, "E": 0, "W": 0})
    assert ctrl.phase == "NS" and ctrl.stage == "green" and ctrl.switch_count == 0


def test_tc06_adaptive_switches_when_queue_cleared():
    """TC-06: po wyczerpaniu kolejki na zielonym sterownik daje zielone czekającym."""
    ctrl = TrafficController(ControllerConfig(min_green=8))
    run(ctrl, 10, {"N": 0, "S": 0, "E": 6, "W": 4})
    assert ctrl.stage in ("yellow", "all_red") or ctrl.phase == "EW"
    assert "wyczerpana" in ctrl.reason


def test_tc07_fixed_mode_cycle():
    """TC-07: tryb stały zmienia fazy co fixed_green niezależnie od ruchu."""
    ctrl = TrafficController(ControllerConfig(fixed_green=20), mode="fixed")
    trace = run(ctrl, 300, {"N": 50, "S": 50, "E": 0, "W": 0})
    periods = green_periods(trace)[1:-1]
    assert periods and all(abs(d - 20) <= DT for _, d in periods)


def test_tc08_night_mode_and_exit():
    """TC-08: tryb nocny = migające żółte; wyjście przez wszystkie czerwone do fazy NS."""
    ctrl = TrafficController()
    ctrl.set_mode("night")
    sig = ctrl.tick(DT, {a: 0 for a in APPROACHES})
    assert set(sig.values()) == {"yellow_blink"}
    ctrl.set_mode("adaptive")
    assert set(ctrl.tick(DT, {a: 0 for a in APPROACHES}).values()) == {"red"}
    run(ctrl, 3, {a: 0 for a in APPROACHES})
    assert ctrl.phase == "NS" and ctrl.stage == "green"


def test_tc09_emergency_override():
    """TC-09: priorytet dla karetki -- faza EW dostaje zielone w <= 8 s i je utrzymuje."""
    ctrl = TrafficController()
    run(ctrl, 2, {"N": 10, "S": 10, "E": 0, "W": 0})
    ctrl.request_override("EW", 20)
    trace = run(ctrl, 19, {"N": 10, "S": 10, "E": 0, "W": 0})
    first_green = next(t for t, ph, st, _ in trace if ph == "EW" and st == "green")
    assert first_green <= 3 + 3 + 2 + DT
    assert all(ph == "EW" and st == "green" for t, ph, st, _ in trace if t > first_green)


def test_tc10_sensor_failure_fallback():
    """TC-10: awaria czujników w trybie adaptacyjnym => stały cykl + zdarzenie alarmowe."""
    ctrl = TrafficController(ControllerConfig(fixed_green=20))
    trace = run(ctrl, 200, {a: 0 for a in APPROACHES}, sensors_ok=False)
    assert ctrl.degraded
    assert any(l == "error" for l, _ in ctrl.drain_events())
    assert ctrl.switch_count >= 5   # mimo braku danych fazy się zmieniają


def test_tc11_config_validation():
    """TC-11: niepoprawna konfiguracja jest odrzucana."""
    cfg = ControllerConfig()
    for bad in ({"min_green": 1}, {"yellow": 10}, {"min_green": 30, "max_green": 20}, {"foo": 1}, {"max_green": "x"}):
        with pytest.raises(ValueError):
            cfg.update(bad)
    cfg.update({"min_green": 10, "max_green": 50})
    assert cfg.min_green == 10 and cfg.max_green == 50
    with pytest.raises(ValueError):
        TrafficController().set_mode("turbo")
    with pytest.raises(ValueError):
        TrafficController().request_override("NE", 20)
