# Smart Traffic IIoT – inteligentna sygnalizacja świetlna

Projekt zaliczeniowy z przedmiotu **Przemysłowy Internet Rzeczy i systemy automotive**
(grupa L1, prowadzący: dr inż. Piotr Lech).
Zespół: **Kacper Zawada** (Scrum Master / Product Owner), **Alan Mniedło** (developer IoT),
**Adam Suchomski** (developer backend / sterownik), **Filip Wojno** (QA / tester + frontend).

System steruje sygnalizacją na skrzyżowaniu z 4 wlotami. Czujniki (symulowane
pętle indukcyjne) mierzą kolejki aut i wysyłają je przez **MQTT**. Sterownik
(odpowiednik sterownika PLC) wydłuża zielone tam, gdzie czeka więcej aut.
Administrator nadzoruje wszystko w **panelu WWW** (REST API + WebSocket).

## Szybki start (Windows)

1. Zainstaluj Pythona 3.10+ (python.org, zaznacz „Add Python to PATH”).
2. Kliknij dwukrotnie **`start.bat`** – zainstaluje biblioteki i uruchomi cały system.
3. Otworzy się przeglądarka: **http://127.0.0.1:8000** (hasło administratora: `admin`).
4. Dokumentacja API (Swagger): **http://127.0.0.1:8000/docs**
5. Zatrzymanie: `Ctrl+C` w oknie konsoli.

Testy automatyczne: **`testy.bat`** (lub `python -m pytest -v`).
Eksperyment porównawczy: `python -m experiments.porownanie_strategii`.

Ręcznie (dowolny system):

```bash
pip install -r requirements.txt
python run_all.py --scenario szczyt_poranny
```

### Broker MQTT
`run_all.py` sprawdza, czy na porcie 1883 działa broker (np. **Mosquitto**).
Jeśli nie, uruchamia wbudowany, minimalny broker MQTT 3.1.1 (`smart_traffic/broker`).
Aby użyć Mosquitto: zainstaluj go, uruchom usługę i dopiero potem `start.bat`.
Podgląd ruchu MQTT: `mosquitto_sub -h 127.0.0.1 -t "smartcity/#" -v` albo MQTT Explorer.

## Architektura

```
 [Symulator ruchu + czujniki] --sensor/N,S,E,W--> ┐
                                                  │        ┌──────────────┐
 [Sterownik (PLC)] <--------- sensor/+ ---------- ├──────> │ Broker MQTT  │
 [Sterownik] ----------- signal/cmd ------------> │        └──────────────┘
 [Sygnalizatory + monitor konfliktów] -- signal/state (retained) --> wszyscy
 [Backend FastAPI + SQLite] <------ smartcity/skrzyzowanie1/# -------┘
        │  REST API + WebSocket
        ▼
 [Panel administratora w przeglądarce]
```

| Węzeł | Plik | Rola |
|---|---|---|
| Broker | `smart_traffic/broker/mini_broker.py` | broker MQTT (zapasowy dla Mosquitto) |
| Symulator / czujniki | `smart_traffic/devices/traffic_sim.py`, `traffic_model.py` | generuje ruch, publikuje kolejki |
| Sygnalizatory | `smart_traffic/devices/signal_head.py` | wykonują rozkazy, monitor konfliktów |
| Sterownik | `smart_traffic/controller/logic.py`, `node.py` | algorytm adaptacyjny, tryby, priorytety |
| Backend | `smart_traffic/backend/app.py`, `db.py` | REST API, WebSocket, baza SQLite |
| Panel WWW | `smart_traffic/web/` | wizualizacja i sterowanie |

## Tematy MQTT (prefiks `smartcity/skrzyzowanie1/`)

| Temat | Kierunek | Treść (JSON) |
|---|---|---|
| `sensor/{N,S,E,W}` | czujnik → wszyscy | `{"queue": 5, "arrivals_per_min": 12, "ts": ...}` |
| `signal/cmd` | sterownik → sygnalizatory | `{"signals": {"N":"green",...}}` lub `{"reset": true}` |
| `signal/state` (retained) | sygnalizatory → wszyscy | `{"signals": {...}, "fail_safe": false}` |
| `signal/alarm` | sygnalizatory → wszyscy | `{"alarm": "KONFLIKT..."}` |
| `controller/status` (retained) | sterownik → wszyscy | tryb, faza, etap, powód decyzji |
| `controller/event` | sterownik → backend | `{"level": "info", "message": "..."}` |
| `controller/set/mode` | backend → sterownik | `{"mode": "adaptive" / "fixed" / "night"}` |
| `controller/set/override` | backend → sterownik | `{"phase": "NS", "duration": 20}` / `{"cancel": true}` |
| `controller/set/config` | backend → sterownik | `{"min_green": 8, ...}` |
| `simulator/set/scenario` | backend → symulator | `{"scenario": "..."}` / `{"sensor_fault": true}` |
| `device/{nazwa}/status` (retained, LWT) | każde urządzenie | `{"online": true/false}` |

## REST API (najważniejsze)

| Metoda | Ścieżka | Opis |
|---|---|---|
| GET | `/api/state` | pełny stan systemu |
| GET | `/api/history?minutes=10` | historia kolejek (wykres) |
| GET | `/api/stats?minutes=60` | statystyki |
| GET | `/api/events` | dziennik zdarzeń |
| POST 🔒 | `/api/mode` | zmiana trybu |
| POST/DELETE 🔒 | `/api/override` | priorytet dla pojazdu uprzywilejowanego |
| PUT 🔒 | `/api/config` | parametry sterownika |
| POST 🔒 | `/api/simulator/scenario`, `/api/simulator/sensor-fault` | sterowanie symulacją |
| POST 🔒 | `/api/signal/reset`, `/api/signal/test-conflict` | alarm sygnalizatorów |
| WS | `/ws` | stan na żywo (co 0,5 s) |

🔒 = wymaga nagłówka `X-Admin-Token` (domyślnie `admin`, zmienna `ADMIN_TOKEN`).

## Struktura katalogów

```
smart_traffic/   kod systemu (broker, devices, controller, backend, web)
tests/           31 testów automatycznych (TC-01 … TC-31)
experiments/     eksperyment: stały cykl vs sterowanie adaptacyjne + wyniki
docs/            raport z testów, zrzuty ekranu, sprawozdanie
run_all.py       uruchamia cały ekosystem
start.bat        start na Windows,  testy.bat – testy
```
