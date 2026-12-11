"""Wspólna konfiguracja systemu Smart Traffic IIoT.

Wszystkie moduły (symulator, sygnalizatory, sterownik, backend) importują
stąd adres brokera MQTT i nazwy tematów, dzięki czemu struktura tematów
jest zdefiniowana w jednym miejscu (tzw. "topic tree" / kontrakt MQTT).
"""
import os

# --- Broker MQTT -----------------------------------------------------------
MQTT_HOST = os.getenv("MQTT_HOST", "127.0.0.1")
MQTT_PORT = int(os.getenv("MQTT_PORT", "1883"))

# --- Backend / panel WWW ---------------------------------------------------
HTTP_HOST = os.getenv("HTTP_HOST", "127.0.0.1")
HTTP_PORT = int(os.getenv("HTTP_PORT", "8000"))
ADMIN_TOKEN = os.getenv("ADMIN_TOKEN", "admin")          # hasło panelu admina
DB_PATH = os.getenv("DB_PATH", os.path.join(os.path.dirname(__file__), "..", "data", "traffic.db"))

# --- Skrzyżowanie ------------------------------------------------------------
INTERSECTION_ID = "skrzyzowanie1"
APPROACHES = ["N", "S", "E", "W"]            # wloty: północ, południe, wschód, zachód
PHASES = {"NS": ["N", "S"], "EW": ["E", "W"]}  # fazy niekolizyjne
APPROACH_NAMES = {"N": "Północ", "S": "Południe", "E": "Wschód", "W": "Zachód"}

# --- Drzewo tematów MQTT -----------------------------------------------------
BASE = f"smartcity/{INTERSECTION_ID}"

T_SENSOR = BASE + "/sensor/{approach}"          # telemetria z czujników (kolejka aut)
T_SENSOR_ALL = BASE + "/sensor/+"
T_SIGNAL_CMD = BASE + "/signal/cmd"             # rozkaz sterownika -> sygnalizatory
T_SIGNAL_STATE = BASE + "/signal/state"         # potwierdzony stan świateł (retained)
T_SIGNAL_ALARM = BASE + "/signal/alarm"         # alarm monitora konfliktów
T_CTRL_STATUS = BASE + "/controller/status"     # status sterownika
T_CTRL_SET_MODE = BASE + "/controller/set/mode"
T_CTRL_SET_OVERRIDE = BASE + "/controller/set/override"
T_CTRL_SET_CONFIG = BASE + "/controller/set/config"
T_CTRL_CONFIG = BASE + "/controller/config"     # aktualna konfiguracja (retained)
T_SIM_STATUS = BASE + "/simulator/status"
T_SIM_SET_SCENARIO = BASE + "/simulator/set/scenario"
T_DEVICE_STATUS = BASE + "/device/{name}/status"  # online/offline (Last Will)
T_DEVICE_STATUS_ALL = BASE + "/device/+/status"
T_ALL = BASE + "/#"

# Po ilu sekundach brak danych z czujników uznajemy za awarię
SENSOR_TIMEOUT_S = 5.0
T_CTRL_EVENT = BASE + "/controller/event"       # zdarzenia sterownika (zmiany faz itd.)
