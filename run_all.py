"""Uruchamia cały ekosystem Smart Traffic IIoT jednym poleceniem.

    python run_all.py [--scenario szczyt_poranny] [--no-browser]

Kolejność: broker MQTT (wbudowany, jeśli na porcie 1883 nie działa już np.
Mosquitto) -> sygnalizatory -> sterownik -> symulator -> backend + panel WWW.
Zatrzymanie: Ctrl+C.
"""
import argparse
import os
import signal
import socket
import subprocess
import sys
import time
import webbrowser

ROOT = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, ROOT)
from smart_traffic import config  # noqa: E402

procs = []


def port_open(host, port):
    try:
        with socket.create_connection((host, port), timeout=0.5):
            return True
    except OSError:
        return False


def wait_port(host, port, timeout=15):
    t0 = time.time()
    while time.time() - t0 < timeout:
        if port_open(host, port):
            return True
        time.sleep(0.2)
    return False


def spawn(name, module, *args):
    p = subprocess.Popen([sys.executable, "-m", module, *args], cwd=ROOT)
    procs.append((name, p))
    print(f"  ✔ uruchomiono: {name} (PID {p.pid})")
    return p


def _on_term(signum, frame):
    raise KeyboardInterrupt


def main():
    signal.signal(signal.SIGTERM, _on_term)
    ap = argparse.ArgumentParser()
    ap.add_argument("--scenario", default="normalny")
    ap.add_argument("--no-browser", action="store_true")
    args = ap.parse_args()

    print("=== Smart Traffic IIoT ===")
    if port_open(config.MQTT_HOST, config.MQTT_PORT):
        print(f"  ✔ wykryto działający broker MQTT na {config.MQTT_HOST}:{config.MQTT_PORT} (np. Mosquitto)")
    else:
        spawn("broker MQTT (wbudowany)", "smart_traffic.broker.mini_broker", "--port", str(config.MQTT_PORT))
        if not wait_port(config.MQTT_HOST, config.MQTT_PORT):
            print("  ✘ broker nie wystartował"); return shutdown(1)

    spawn("sygnalizatory", "smart_traffic.devices.signal_head")
    spawn("sterownik", "smart_traffic.controller.node")
    spawn("symulator ruchu", "smart_traffic.devices.traffic_sim", "--scenario", args.scenario)
    spawn("backend + panel WWW", "smart_traffic.backend.app")

    url = f"http://{config.HTTP_HOST}:{config.HTTP_PORT}"
    if wait_port(config.HTTP_HOST, config.HTTP_PORT, 30):
        print(f"\n  Panel administratora: {url}   (hasło: {config.ADMIN_TOKEN})")
        print(f"  Dokumentacja REST API: {url}/docs")
        print("  Zatrzymanie: Ctrl+C\n")
        if not args.no_browser:
            webbrowser.open(url)
    try:
        while True:
            for name, p in procs:
                if p.poll() is not None:
                    print(f"  ✘ proces '{name}' zakończył się (kod {p.returncode})")
                    return shutdown(1)
            time.sleep(1)
    except KeyboardInterrupt:
        return shutdown(0)


def shutdown(code):
    print("\nZatrzymywanie...")
    for name, p in reversed(procs):
        if p.poll() is None:
            p.terminate()
    for name, p in procs:
        try:
            p.wait(5)
        except subprocess.TimeoutExpired:
            p.kill()
    return code


if __name__ == "__main__":
    sys.exit(main() or 0)
