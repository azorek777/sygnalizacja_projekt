"""Eksperyment weryfikujący główną hipotezę projektu (T-PR-3):

    H1: Sterowanie adaptacyjne skraca średni czas oczekiwania aut
        w porównaniu z klasycznym stałym cyklem.

Dla każdego scenariusza ruchu symulujemy 1 h pracy skrzyżowania
(model ruchu + logika sterownika, ta sama co w systemie), 5 powtórzeń
z różnymi ziarnami losowości. Wyniki: experiments/wyniki.md i wyniki.csv

Uruchomienie:  python -m experiments.porownanie_strategii
"""
import csv
import os
import statistics
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from smart_traffic.controller.logic import ControllerConfig, TrafficController  # noqa: E402
from smart_traffic.devices.traffic_model import SCENARIO_LABELS, SCENARIOS, TrafficModel  # noqa: E402

DT = 0.5
DURATION = 3600
SEEDS = [1, 2, 3, 4, 5]
OUT_DIR = os.path.dirname(os.path.abspath(__file__))


def simulate(scenario: str, mode: str, seed: int, duration: float = DURATION):
    model = TrafficModel(scenario, seed=seed)
    ctrl = TrafficController(ControllerConfig(), mode=mode)
    signals = ctrl.signals()
    for _ in range(int(duration / DT)):
        green = {a for a, s in signals.items() if s == "green"}
        model.step(DT, green)
        signals = ctrl.tick(DT, model.queue_lengths())
    return {
        "avg_wait": model.avg_wait(),
        "max_wait": model.max_wait,
        "max_queue": max(model.max_queue.values()),
        "passed": model.passed,
        "left_in_queue": sum(model.queue_lengths().values()),
    }


def main():
    rows = []
    for sc in SCENARIOS:
        for mode in ("fixed", "adaptive"):
            runs = [simulate(sc, mode, s) for s in SEEDS]
            rows.append({
                "scenario": sc, "mode": mode,
                **{k: round(statistics.mean(r[k] for r in runs), 1) for k in runs[0]},
            })
            print(f"{sc:22s} {mode:9s} avg_wait={rows[-1]['avg_wait']:6.1f}s  max_queue={rows[-1]['max_queue']}")

    with open(os.path.join(OUT_DIR, "wyniki.csv"), "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=list(rows[0]))
        w.writeheader()
        w.writerows(rows)

    lines = ["# Wyniki eksperymentu: stały cykl vs sterowanie adaptacyjne", "",
             f"Symulacja {DURATION // 60} min na scenariusz, średnia z {len(SEEDS)} powtórzeń.", "",
             "| Scenariusz | Śr. czas oczekiwania – stały [s] | Śr. czas oczekiwania – adaptacyjny [s] | Zmiana | "
             "Maks. kolejka – stały | Maks. kolejka – adaptacyjny | Przejechało – stały | Przejechało – adaptacyjny |",
             "|---|---|---|---|---|---|---|---|"]
    for sc in SCENARIOS:
        f = next(r for r in rows if r["scenario"] == sc and r["mode"] == "fixed")
        a = next(r for r in rows if r["scenario"] == sc and r["mode"] == "adaptive")
        change = (a["avg_wait"] - f["avg_wait"]) / f["avg_wait"] * 100 if f["avg_wait"] else 0
        lines.append(f"| {SCENARIO_LABELS[sc]} | {f['avg_wait']} | {a['avg_wait']} | {change:+.0f}% | "
                     f"{f['max_queue']} | {a['max_queue']} | {f['passed']:.0f} | {a['passed']:.0f} |")
    with open(os.path.join(OUT_DIR, "wyniki.md"), "w", encoding="utf-8") as fh:
        fh.write("\n".join(lines) + "\n")
    print("\nZapisano experiments/wyniki.md i experiments/wyniki.csv")


if __name__ == "__main__":
    main()
