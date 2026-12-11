"""Testy integracyjne komunikacji MQTT (wbudowany broker + klient paho)."""
import json
import socket
import time

import paho.mqtt.client as mqtt

from smart_traffic.broker.mini_broker import start_in_thread, topic_matches
from tests.conftest import free_port


class Collector:
    def __init__(self, port, cid, sub=None, will=None):
        self.msgs = []
        self.c = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2, client_id=cid)
        if will:
            self.c.will_set(*will, retain=True)
        self.c.on_message = lambda c, u, m: self.msgs.append((m.topic, m.payload.decode(), m.retain))
        self.c.connect("127.0.0.1", port, keepalive=5)
        self.c.loop_start()
        if sub:
            self.c.subscribe(sub)
        time.sleep(0.3)

    def wait(self, n=1, timeout=3):
        t0 = time.time()
        while len(self.msgs) < n and time.time() - t0 < timeout:
            time.sleep(0.05)
        return self.msgs


def test_tc19_topic_wildcards():
    """TC-19: dopasowanie tematów z + i #."""
    assert topic_matches("a/+/c", "a/b/c")
    assert topic_matches("a/#", "a/b/c/d")
    assert not topic_matches("a/+", "a/b/c")
    assert not topic_matches("a/b", "a/c")


def test_tc20_publish_subscribe():
    """TC-20: wiadomość opublikowana na temat czujnika trafia do subskrybenta z wildcardem."""
    port = free_port()
    start_in_thread(port=port)
    sub = Collector(port, "sub", "smartcity/+/sensor/#")
    pub = Collector(port, "pub")
    pub.c.publish("smartcity/x/sensor/N", json.dumps({"queue": 5}), qos=1)
    msgs = sub.wait(1)
    assert msgs and msgs[0][0] == "smartcity/x/sensor/N" and json.loads(msgs[0][1])["queue"] == 5


def test_tc21_retained_message():
    """TC-21: wiadomość retained trafia do klienta, który zasubskrybował później."""
    port = free_port()
    start_in_thread(port=port)
    pub = Collector(port, "pub")
    pub.c.publish("smartcity/x/signal/state", "ON", retain=True).wait_for_publish(2)
    time.sleep(0.2)
    late = Collector(port, "late", "smartcity/x/signal/state")
    msgs = late.wait(1)
    assert msgs and msgs[0][1] == "ON" and msgs[0][2] is True


def test_tc22_last_will_on_crash():
    """TC-22: po nagłym zerwaniu połączenia broker publikuje Last Will (urządzenie offline)."""
    port = free_port()
    start_in_thread(port=port)
    watcher = Collector(port, "watch", "dev/+/status")
    # "urządzenie" na surowym gnieździe z Last Will, potem twarde zerwanie
    s = socket.create_connection(("127.0.0.1", port))
    will_t, will_m = b"dev/s1/status", b"offline"
    vh = b"\x00\x04MQTT\x04" + bytes([0x02 | 0x04 | 0x20]) + b"\x00\x3c"
    pl = b"\x00\x02s1" + len(will_t).to_bytes(2, "big") + will_t + len(will_m).to_bytes(2, "big") + will_m
    body = vh + pl
    s.sendall(bytes([0x10, len(body)]) + body)
    assert s.recv(4) == b"\x20\x02\x00\x00"
    s.close()
    msgs = watcher.wait(1)
    assert ("dev/s1/status", "offline", False) in msgs
