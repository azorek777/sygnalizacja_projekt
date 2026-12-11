"""Testy modelu ruchu (symulator czujników)."""
import pytest

from smart_traffic.devices.traffic_model import SCENARIOS, TrafficModel


def test_tc12_no_departures_on_red():
    """TC-12: na czerwonym żadne auto nie przejeżdża, kolejka rośnie."""
    m = TrafficModel("szczyt_poranny", seed=1)
    for _ in range(600):
        m.step(0.5, green=set())
    assert m.passed == 0 and m.queue_lengths()["N"] > 50


def test_tc13_saturation_flow_limit():
    """TC-13: przy zielonym odjeżdża co najwyżej 1 auto / 2 s z wlotu."""
    m = TrafficModel("noc", seed=1)
    for a in m.queues:
        m.queues[a].extend([0.0] * 100)
    for _ in range(120):          # 60 s zielonego dla N
        m.step(0.5, green={"N"})
    assert 28 <= 100 - m.queue_lengths()["N"] <= 30


def test_tc14_arrival_rate_matches_scenario():
    """TC-14: średnia liczba przyjazdów zgadza się z parametrami scenariusza (+-10%)."""
    m = TrafficModel("normalny", seed=7)
    for _ in range(int(3600 / 0.5)):
        m.step(0.5, green=set())
    for a, rate in SCENARIOS["normalny"].items():
        assert abs(m.queue_lengths()[a] - rate * 3600) <= 0.1 * rate * 3600


def test_tc15_unknown_scenario():
    """TC-15: nieznany scenariusz -> wyjątek."""
    with pytest.raises(ValueError):
        TrafficModel("armagedon")
