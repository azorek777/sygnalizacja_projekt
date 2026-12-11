"""Logika sterownika sygnalizacji (czysta, bez MQTT -- łatwa do testowania).

Dwie fazy niekolizyjne: NS (północ+południe) i EW (wschód+zachód).
Cykl przejścia: zielone -> żółte -> wszystkie czerwone -> zielone drugiej fazy.

Tryby:
  adaptive -- długość zielonego zależy od kolejek (min/max zielonego,
              przełączenie gdy kolejka na zielonym się wyczerpie)
  fixed    -- klasyczny stały cykl (punkt odniesienia do porównań)
  night    -- migające żółte na wszystkich wlotach
Dodatkowo:
  override -- priorytet dla pojazdu uprzywilejowanego (karetka, straż)
  degraded -- awaria czujników w trybie adaptive => automatyczny stały cykl
"""
from dataclasses import asdict, dataclass, fields

from ..config import APPROACHES, PHASES

MODES = ("adaptive", "fixed", "night")
MODE_LABELS = {"adaptive": "Adaptacyjny", "fixed": "Stały cykl", "night": "Nocny (migające żółte)"}
SAFETY_MIN_GREEN = 3.0  # nawet przy priorytecie zielone trwa co najmniej tyle


@dataclass
class ControllerConfig:
    min_green: float = 8.0      # minimalny czas zielonego [s]
    max_green: float = 40.0     # maksymalny czas zielonego [s]
    fixed_green: float = 20.0   # zielone w trybie stałym [s]
    yellow: float = 3.0         # żółte [s]
    all_red: float = 2.0        # wszystkie czerwone (czas ewakuacji) [s]
    gap_threshold: int = 1      # kolejka na zielonym <= tyle => można przełączyć

    LIMITS = {
        "min_green": (3, 60), "max_green": (5, 180), "fixed_green": (5, 120),
        "yellow": (3, 5), "all_red": (1, 5), "gap_threshold": (0, 10),
    }

    def update(self, changes: dict):
        """Waliduje i nanosi zmiany. Rzuca ValueError przy złych wartościach."""
        names = {f.name for f in fields(self)}
        new = asdict(self)
        for k, v in changes.items():
            if k not in names:
                raise ValueError(f"Nieznany parametr: {k}")
            lo, hi = self.LIMITS[k]
            if not isinstance(v, (int, float)) or not lo <= v <= hi:
                raise ValueError(f"{k} musi być liczbą z zakresu {lo}-{hi}")
            new[k] = int(v) if k == "gap_threshold" else float(v)
        if new["max_green"] < new["min_green"]:
            raise ValueError("max_green nie może być mniejsze niż min_green")
        for k, v in new.items():
            setattr(self, k, v)

    def to_dict(self):
        return asdict(self)


class TrafficController:
    def __init__(self, cfg: ControllerConfig = None, mode: str = "adaptive"):
        self.cfg = cfg or ControllerConfig()
        self.mode = mode
        self.phase = "NS"
        self.next_phase = "EW"
        self.stage = "night" if mode == "night" else "green"
        self.t_stage = 0.0
        self.override = None        # {"phase": "NS", "remaining": 20.0}
        self.degraded = False
        self.reason = "start sterownika"
        self.switch_count = 0
        self.events = []            # (poziom, tekst) -- odbierane przez węzeł MQTT

    # -- pomocnicze --------------------------------------------------------
    def _emit(self, level, text):
        self.events.append((level, text))

    def drain_events(self):
        ev, self.events = self.events, []
        return ev

    @staticmethod
    def other(phase):
        return "EW" if phase == "NS" else "NS"

    # -- polecenia ---------------------------------------------------------
    def set_mode(self, mode: str):
        if mode not in MODES:
            raise ValueError(f"Nieznany tryb: {mode}")
        if mode == self.mode:
            return
        old, self.mode = self.mode, mode
        if mode == "night":
            self.stage, self.t_stage = "night", 0.0
        elif self.stage == "night":
            # wyjście z trybu nocnego przez "wszystkie czerwone"
            self.stage, self.t_stage, self.next_phase = "all_red", 0.0, "NS"
        self._emit("info", f"Zmiana trybu: {MODE_LABELS[old]} -> {MODE_LABELS[mode]}")

    def request_override(self, phase: str, duration: float = 20.0):
        if phase not in PHASES:
            raise ValueError(f"Nieznana faza: {phase}")
        if not 5 <= duration <= 120:
            raise ValueError("Czas priorytetu musi mieścić się w zakresie 5-120 s")
        self.override = {"phase": phase, "remaining": float(duration)}
        self._emit("warning", f"PRIORYTET dla pojazdu uprzywilejowanego: faza {phase} na {duration:.0f} s")

    def cancel_override(self):
        if self.override:
            self.override = None
            self._emit("info", "Priorytet anulowany")

    # -- główna pętla ------------------------------------------------------
    def tick(self, dt: float, queues: dict, sensors_ok: bool = True) -> dict:
        self.t_stage += dt

        degraded = (not sensors_ok) and self.mode == "adaptive"
        if degraded != self.degraded:
            self.degraded = degraded
            if degraded:
                self._emit("error", "Brak danych z czujników -- przejście na stały cykl (tryb awaryjny)")
            else:
                self._emit("info", "Czujniki znów działają -- powrót do sterowania adaptacyjnego")

        if self.override:
            self.override["remaining"] -= dt
            if self.override["remaining"] <= 0:
                self.override = None
                self._emit("info", "Koniec priorytetu -- powrót do normalnej pracy")

        if self.stage == "green":
            switch, reason = self._decide(queues)
            if switch:
                self.stage, self.t_stage, self.reason = "yellow", 0.0, reason
                self.next_phase = self.other(self.phase)
        elif self.stage == "yellow" and self.t_stage >= self.cfg.yellow:
            self.stage, self.t_stage = "all_red", 0.0
        elif self.stage == "all_red" and self.t_stage >= self.cfg.all_red:
            self.phase, self.stage, self.t_stage = self.next_phase, "green", 0.0
            self.switch_count += 1
            self._emit("debug", f"Zielone dla fazy {self.phase} (powód zmiany: {self.reason})")
        return self.signals()

    def _decide(self, queues: dict):
        """Czy kończyć bieżące zielone? Zwraca (bool, powód)."""
        t = self.t_stage
        if self.override:
            if self.override["phase"] == self.phase:
                return False, ""
            return t >= SAFETY_MIN_GREEN, "priorytet dla pojazdu uprzywilejowanego"
        if self.mode == "fixed":
            return t >= self.cfg.fixed_green, "stały cykl"
        if self.degraded:
            return t >= self.cfg.fixed_green, "awaria czujników - stały cykl"
        # --- tryb adaptacyjny ---
        if t < self.cfg.min_green:
            return False, ""
        q_green = sum(queues.get(a, 0) for a in PHASES[self.phase])
        q_red = sum(queues.get(a, 0) for a in PHASES[self.other(self.phase)])
        if q_red == 0:
            return False, ""          # nikt nie czeka na czerwonym -> trzymamy zielone
        if t >= self.cfg.max_green:
            return True, f"osiągnięto maks. czas zielonego ({self.cfg.max_green:.0f} s)"
        if q_green <= self.cfg.gap_threshold:
            return True, "kolejka na zielonym wyczerpana"
        return False, ""

    # -- wyjście -----------------------------------------------------------
    def signals(self) -> dict:
        if self.stage == "night":
            return {a: "yellow_blink" for a in APPROACHES}
        light = {"green": "green", "yellow": "yellow", "all_red": "red"}[self.stage]
        return {a: (light if a in PHASES[self.phase] else "red") for a in APPROACHES}

    def status(self) -> dict:
        return {
            "mode": self.mode,
            "phase": self.phase,
            "stage": self.stage,
            "t_stage": round(self.t_stage, 1),
            "reason": self.reason,
            "override": ({"phase": self.override["phase"],
                          "remaining": round(self.override["remaining"], 1)} if self.override else None),
            "degraded": self.degraded,
            "switch_count": self.switch_count,
        }
