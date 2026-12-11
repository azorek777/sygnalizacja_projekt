"""Test weryfikujący hipotezę projektu H1 (Lean Startup: zbuduj -> zmierz -> wyciągnij wnioski)."""
from experiments.porownanie_strategii import simulate


def test_tc31_adaptive_reduces_waiting_time():
    """TC-31: H1 -- sterowanie adaptacyjne skraca średni czas oczekiwania (ruch normalny i szczyt)."""
    for scenario in ("normalny", "szczyt_poranny"):
        fixed = simulate(scenario, "fixed", seed=11, duration=1800)
        adaptive = simulate(scenario, "adaptive", seed=11, duration=1800)
        assert adaptive["avg_wait"] < fixed["avg_wait"], scenario
