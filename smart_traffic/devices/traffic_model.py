"""Model ruchu drogowego na skrzyżowaniu (czysta logika, bez MQTT).

Auta przyjeżdżają losowo (proces Poissona) z intensywnością zależną od
scenariusza. Gdy wlot ma zielone, auta odjeżdżają z natężeniem nasycenia
(domyślnie 1 auto / 2 s). Model liczy czas oczekiwania każdego auta.
"""
import math
import random
from collections import deque

from ..config import APPROACHES

# Intensywność przyjazdów [pojazdy/s] na każdym wlocie
SCENARIOS = {
    "normalny":            {"N": 0.12, "S": 0.12, "E": 0.10, "W": 0.10},
    "szczyt_poranny":      {"N": 0.30, "S": 0.10, "E": 0.07, "W": 0.07},
    "szczyt_popoludniowy": {"N": 0.08, "S": 0.26, "E": 0.12, "W": 0.12},
    "wydarzenie":          {"N": 0.05, "S": 0.05, "E": 0.28, "W": 0.24},
    "noc":                 {"N": 0.02, "S": 0.02, "E": 0.015, "W": 0.015},
}
SCENARIO_LABELS = {
    "normalny": "Ruch normalny",
    "szczyt_poranny": "Szczyt poranny (z północy)",
    "szczyt_popoludniowy": "Szczyt popołudniowy (z południa)",
    "wydarzenie": "Koncert / mecz (oś wschód-zachód)",
    "noc": "Noc (bardzo mały ruch)",
}
SATURATION_FLOW = 0.5  # pojazdów/s na wlot przy zielonym świetle


class TrafficModel:
    def __init__(self, scenario: str = "normalny", seed=None, sat_flow: float = SATURATION_FLOW):
        self.rng = random.Random(seed)
        self.sat_flow = sat_flow
        self.t = 0.0
        self.scenario = None
        self.set_scenario(scenario)
        self.queues = {a: deque() for a in APPROACHES}      # czasy przyjazdu aut w kolejce
        self._credit = {a: 0.0 for a in APPROACHES}
        self.recent_arrivals = {a: deque() for a in APPROACHES}
        self.passed = 0
        self.total_wait = 0.0
        self.max_wait = 0.0
        self.max_queue = {a: 0 for a in APPROACHES}

    def set_scenario(self, name: str):
        if name not in SCENARIOS:
            raise ValueError(f"Nieznany scenariusz: {name}")
        self.scenario = name

    def _poisson(self, lam: float) -> int:
        limit, k, p = math.exp(-lam), 0, 1.0
        while True:
            p *= self.rng.random()
            if p <= limit:
                return k
            k += 1

    def step(self, dt: float, green: set):
        """Przesuwa symulację o dt sekund. green = zbiór wlotów z zielonym."""
        self.t += dt
        rates = SCENARIOS[self.scenario]
        for a in APPROACHES:
            for _ in range(self._poisson(rates[a] * dt)):
                self.queues[a].append(self.t)
                self.recent_arrivals[a].append(self.t)
            while self.recent_arrivals[a] and self.t - self.recent_arrivals[a][0] > 60:
                self.recent_arrivals[a].popleft()
            if a in green:
                self._credit[a] = min(self._credit[a] + self.sat_flow * dt, 1.0 + self.sat_flow * dt)
                while self._credit[a] >= 1.0 and self.queues[a]:
                    wait = self.t - self.queues[a].popleft()
                    self._credit[a] -= 1.0
                    self.passed += 1
                    self.total_wait += wait
                    self.max_wait = max(self.max_wait, wait)
                if not self.queues[a]:
                    self._credit[a] = min(self._credit[a], 1.0)
            else:
                self._credit[a] = 0.0  # po czerwonym auta muszą ruszyć od nowa
            self.max_queue[a] = max(self.max_queue[a], len(self.queues[a]))

    def queue_lengths(self) -> dict:
        return {a: len(q) for a, q in self.queues.items()}

    def avg_wait(self) -> float:
        """Średni czas oczekiwania -- łącznie z autami, które wciąż stoją."""
        waiting = [self.t - x for q in self.queues.values() for x in q]
        n = self.passed + len(waiting)
        return (self.total_wait + sum(waiting)) / n if n else 0.0

    def snapshot(self) -> dict:
        return {
            "scenario": self.scenario,
            "sim_time": round(self.t, 1),
            "queues": self.queue_lengths(),
            "arrivals_per_min": {a: len(q) for a, q in self.recent_arrivals.items()},
            "passed": self.passed,
            "avg_wait": round(self.avg_wait(), 1),
            "max_wait": round(self.max_wait, 1),
            "max_queue": dict(self.max_queue),
        }
