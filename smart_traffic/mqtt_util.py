"""Wspólna "obudowa" klienta MQTT dla wszystkich węzłów systemu.

Każdy węzeł (urządzenie) ma nazwę, publikuje swój status online (retained)
i ustawia Last Will "offline" -- dzięki temu backend wie, które urządzenie
przestało działać, nawet jeśli padło bez pożegnania.
"""
import json
import logging
import time

import paho.mqtt.client as mqtt

from . import config

log = logging.getLogger("mqtt")


class MqttNode:
    def __init__(self, name: str, host: str = None, port: int = None):
        self.name = name
        self.host = host or config.MQTT_HOST
        self.port = port or config.MQTT_PORT
        self.status_topic = config.T_DEVICE_STATUS.format(name=name)
        self.handlers = []
        self.connected = False
        self.client = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2,
                                  client_id=f"{config.INTERSECTION_ID}-{name}")
        self.client.will_set(self.status_topic, json.dumps({"device": name, "online": False}),
                             qos=1, retain=True)
        self.client.on_connect = self._on_connect
        self.client.on_disconnect = self._on_disconnect
        self.client.on_message = self._on_message
        self.client.reconnect_delay_set(1, 5)

    # -- rejestracja obsługi tematów ---------------------------------------
    def on(self, topic_filter: str, handler):
        """handler(topic: str, data: dict|str|None)"""
        self.handlers.append((topic_filter, handler))
        if self.connected:
            self.client.subscribe(topic_filter, qos=1)

    # -- callbacki paho ----------------------------------------------------
    def _on_connect(self, client, userdata, flags, reason_code, properties):
        self.connected = True
        log.info("[%s] połączono z brokerem %s:%s", self.name, self.host, self.port)
        client.publish(self.status_topic,
                       json.dumps({"device": self.name, "online": True, "ts": time.time()}),
                       qos=1, retain=True)
        for filt, _ in self.handlers:
            client.subscribe(filt, qos=1)

    def _on_disconnect(self, client, userdata, flags, reason_code, properties):
        self.connected = False
        log.warning("[%s] rozłączono z brokerem (%s)", self.name, reason_code)

    def _on_message(self, client, userdata, msg):
        raw = msg.payload.decode("utf-8", errors="replace")
        try:
            data = json.loads(raw) if raw else None
        except json.JSONDecodeError:
            data = raw
        for filt, handler in self.handlers:
            if mqtt.topic_matches_sub(filt, msg.topic):
                try:
                    handler(msg.topic, data)
                except Exception:  # noqa: BLE001
                    log.exception("[%s] błąd obsługi wiadomości %s", self.name, msg.topic)

    # -- API ---------------------------------------------------------------
    def publish(self, topic: str, data, retain: bool = False, qos: int = 0):
        self.client.publish(topic, json.dumps(data), qos=qos, retain=retain)

    def start(self, wait: float = 30.0):
        """Łączy się z brokerem (z ponawianiem -- broker mógł jeszcze nie wstać)."""
        deadline = time.time() + wait
        while True:
            try:
                self.client.connect(self.host, self.port, keepalive=15)
                break
            except OSError:
                if time.time() > deadline:
                    raise
                log.info("[%s] broker niedostępny, ponawiam...", self.name)
                time.sleep(1)
        self.client.loop_start()
        t0 = time.time()
        while not self.connected and time.time() - t0 < 5:
            time.sleep(0.05)

    def stop(self):
        try:
            self.client.publish(self.status_topic, json.dumps({"device": self.name, "online": False}),
                                qos=1, retain=True).wait_for_publish(1)
        except Exception:  # noqa: BLE001
            pass
        self.client.disconnect()
        self.client.loop_stop()
