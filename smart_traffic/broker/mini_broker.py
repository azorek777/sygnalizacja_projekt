"""Minimalny broker MQTT 3.1.1 napisany w asyncio.

Służy jako broker zapasowy, gdy na komputerze nie ma zainstalowanego
Mosquitto. Obsługuje: CONNECT/CONNACK, PUBLISH (QoS 0/1/2 -> dostarczanie
QoS 0), SUBSCRIBE z wildcardami + i #, UNSUBSCRIBE, wiadomości retained,
Last Will and Testament oraz PINGREQ. Nie obsługuje sesji trwałych ani TLS
-- na produkcji należy użyć Mosquitto/EMQX/HiveMQ.

Uruchomienie:  python -m smart_traffic.broker.mini_broker --port 1883
"""
import argparse
import asyncio
import logging
import struct
import threading

log = logging.getLogger("mini_broker")


def topic_matches(filt: str, topic: str) -> bool:
    """Sprawdza, czy temat pasuje do filtra subskrypcji (z + oraz #)."""
    f_parts, t_parts = filt.split("/"), topic.split("/")
    for i, part in enumerate(f_parts):
        if part == "#":
            return True
        if i >= len(t_parts):
            return False
        if part != "+" and part != t_parts[i]:
            return False
    return len(f_parts) == len(t_parts)


def _enc_len(n: int) -> bytes:
    out = bytearray()
    while True:
        b, n = n % 128, n // 128
        out.append(b | (0x80 if n else 0))
        if not n:
            return bytes(out)


def build_publish(topic: str, payload: bytes, retain: bool = False) -> bytes:
    t = topic.encode()
    body = struct.pack("!H", len(t)) + t + payload
    return bytes([0x30 | (1 if retain else 0)]) + _enc_len(len(body)) + body


class _Client:
    def __init__(self, writer):
        self.writer = writer
        self.client_id = "?"
        self.subs: set[str] = set()
        self.will = None
        self.alive = True

    def send(self, data: bytes):
        if not self.alive:
            return
        try:
            self.writer.write(data)
        except Exception:  # noqa: BLE001
            self.alive = False


class MiniBroker:
    def __init__(self):
        self.clients: dict[str, _Client] = {}
        self.retained: dict[str, bytes] = {}

    @staticmethod
    async def _read_packet(reader):
        first = (await reader.readexactly(1))[0]
        mult, length = 1, 0
        while True:
            b = (await reader.readexactly(1))[0]
            length += (b & 0x7F) * mult
            if not b & 0x80:
                break
            mult *= 128
        body = await reader.readexactly(length) if length else b""
        return first, body

    def route(self, topic: str, payload: bytes, retain: bool):
        if retain:
            if payload:
                self.retained[topic] = payload
            else:
                self.retained.pop(topic, None)
        pkt = build_publish(topic, payload)
        for c in list(self.clients.values()):
            if any(topic_matches(f, topic) for f in c.subs):
                c.send(pkt)

    async def handle(self, reader, writer):
        client = _Client(writer)
        clean_disconnect = False
        keepalive = 60
        try:
            while True:
                first, body = await asyncio.wait_for(self._read_packet(reader), timeout=keepalive * 1.5)
                ptype = first >> 4
                if ptype == 1:  # CONNECT
                    pos = 2 + struct.unpack_from("!H", body, 0)[0]
                    flags = body[pos + 1]
                    keepalive = struct.unpack_from("!H", body, pos + 2)[0] or 3600
                    pos += 4

                    def rd():
                        nonlocal pos
                        ln = struct.unpack_from("!H", body, pos)[0]
                        val = body[pos + 2: pos + 2 + ln]
                        pos += 2 + ln
                        return val

                    client.client_id = rd().decode() or f"anon-{id(client)}"
                    if flags & 0x04:
                        client.will = (rd().decode(), rd(), bool(flags & 0x20))
                    old = self.clients.get(client.client_id)
                    if old:
                        old.alive = False
                        old.writer.close()
                    self.clients[client.client_id] = client
                    client.send(b"\x20\x02\x00\x00")
                    log.info("CONNECT %s", client.client_id)
                elif ptype == 3:  # PUBLISH
                    qos, retain = (first >> 1) & 3, bool(first & 1)
                    tlen = struct.unpack_from("!H", body, 0)[0]
                    topic = body[2:2 + tlen].decode()
                    pos = 2 + tlen
                    pid = b""
                    if qos:
                        pid, pos = body[pos:pos + 2], pos + 2
                    if qos == 1:
                        client.send(b"\x40\x02" + pid)
                    elif qos == 2:
                        client.send(b"\x50\x02" + pid)
                    self.route(topic, body[pos:], retain)
                elif ptype == 6:  # PUBREL
                    client.send(b"\x70\x02" + body[:2])
                elif ptype == 8:  # SUBSCRIBE
                    pid, pos, granted, new = body[:2], 2, bytearray(), []
                    while pos < len(body):
                        ln = struct.unpack_from("!H", body, pos)[0]
                        filt = body[pos + 2: pos + 2 + ln].decode()
                        pos += 3 + ln
                        client.subs.add(filt)
                        new.append(filt)
                        granted.append(0)
                    client.send(b"\x90" + _enc_len(2 + len(granted)) + pid + bytes(granted))
                    for t, p in list(self.retained.items()):
                        if any(topic_matches(f, t) for f in new):
                            client.send(build_publish(t, p, retain=True))
                elif ptype == 10:  # UNSUBSCRIBE
                    pid, pos = body[:2], 2
                    while pos < len(body):
                        ln = struct.unpack_from("!H", body, pos)[0]
                        client.subs.discard(body[pos + 2: pos + 2 + ln].decode())
                        pos += 2 + ln
                    client.send(b"\xb0\x02" + pid)
                elif ptype == 12:  # PINGREQ
                    client.send(b"\xd0\x00")
                elif ptype == 14:  # DISCONNECT
                    clean_disconnect = True
                    break
                await writer.drain()
        except (asyncio.IncompleteReadError, asyncio.TimeoutError, ConnectionError, OSError):
            pass
        finally:
            client.alive = False
            if self.clients.get(client.client_id) is client:
                del self.clients[client.client_id]
            if not clean_disconnect and client.will:
                self.route(*client.will)
            if client.client_id != "?":
                log.info("DISCONNECT %s", client.client_id)
            try:
                writer.close()
            except Exception:  # noqa: BLE001
                pass

    async def serve(self, host: str, port: int):
        server = await asyncio.start_server(self.handle, host, port)
        log.info("Mini broker MQTT nasłuchuje na %s:%s", host, port)
        async with server:
            await server.serve_forever()


def start_in_thread(host: str = "127.0.0.1", port: int = 1883) -> MiniBroker:
    """Uruchamia broker w wątku w tle (używane w testach)."""
    broker = MiniBroker()
    ready = threading.Event()

    def run():
        loop = asyncio.new_event_loop()
        asyncio.set_event_loop(loop)

        async def main():
            server = await asyncio.start_server(broker.handle, host, port)
            ready.set()
            async with server:
                await server.serve_forever()

        loop.run_until_complete(main())

    threading.Thread(target=run, daemon=True).start()
    ready.wait(5)
    return broker


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description="Minimalny broker MQTT")
    ap.add_argument("--host", default="127.0.0.1")
    ap.add_argument("--port", type=int, default=1883)
    args = ap.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s [broker] %(message)s")
    try:
        asyncio.run(MiniBroker().serve(args.host, args.port))
    except KeyboardInterrupt:
        pass
