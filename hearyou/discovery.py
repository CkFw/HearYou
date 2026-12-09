# -*- coding: utf-8 -*-
# HEARYOU — поиск пира: по нику (через want/presence) и по известным адресам.


from kivy.clock import Clock
import json
import time
from hearyou.common import ADDR_RE, HUNT_DIAL_EVERY, HUNT_POLL, HUNT_TIMEOUT, NICK_RE, PEERS_PATH, load_store
from hearyou.mqtt import MQTT_PREFIX
class HunterMixin:
    # ---------------------------------------------------------------- адрес
    def _dial(self, host, port):
        if self.node is None:
            return False
        try:
            self.node.connect(host, port)
            self.node.add_reconnect(host, port)
            return True
        except Exception:
            return False

    def connect_to(self, text):
        text = (text or "").strip().lower()
        if not text:
            return ""
        m = ADDR_RE.match(text)
        if m:
            host, port = m.group(1), int(m.group(2))
            if self._dial(host, port):
                self._remember_peer("", text, "")
                return "Подключаюсь к " + text + "…"
            return "Не удалось подключиться к " + text
        if not NICK_RE.match(text):
            return "Нужен ник (a-z0-9_-, 3-20) или IP:PORT"
        if self.find_by_nick(text) is not None:
            self.start_hunt(text)
            return "Ищу «" + text + "» через ретранслятор…"
        self.start_hunt(text)
        return "Ищу «" + text + "»…"

    # ---------------------------------------------------------------- звонок
    def _dial_known(self, nick):
        for key, e in load_store(PEERS_PATH, {}).items():
            if key != nick:
                continue
            addr = str((e or {}).get("addr") or "")
            m = ADDR_RE.match(addr)
            if m:
                self._dial(m.group(1), int(m.group(2)))

    def _dial_all_known(self):
        for key, e in load_store(PEERS_PATH, {}).items():
            addr = str((e or {}).get("addr") or "")
            m = ADDR_RE.match(addr)
            if m:
                self._dial(m.group(1), int(m.group(2)))

    # ---------------------------------------------------------------- hunt
    def start_hunt(self, nick):
        self.stop_hunt()
        self.hunt = {"nick": nick, "t0": time.time(), "last_dial": 0.0,
                     "mqtt": False}
        # подписка на presence искомого пира (ответ на want придёт туда)
        if self.mqtt is not None:
            t = MQTT_PREFIX + "/who/" + nick
            if t not in self._rooms_sub:
                self._rooms_sub.add(t)
                try:
                    self.mqtt.subscribe(t)
                except Exception:
                    pass
        self.hunt_timer = Clock.schedule_interval(self._hunt_tick, HUNT_POLL)
        self._hunt_tick(0)

    def _hunt_tick(self, dt):
        h = self.hunt
        if not h:
            return
        nick = h["nick"]
        if time.time() - h["t0"] > HUNT_TIMEOUT:
            self.stop_hunt()
            self.post(self.app.on_hunt_found, nick, False)
            return
        # want шлём на каждом тике: если у пира ретранслятор
        # переподключился между тиками — запрос не потеряется
        if self.mqtt is not None and self.mqtt.connected:
            try:
                self.mqtt.publish(MQTT_PREFIX + "/want/" + nick,
                                  json.dumps({"f": self.my_nick}).encode("utf-8"),
                                  qos=1)
                h["mqtt"] = True
            except Exception:
                pass
        if self.mqtt is not None and nick in self._kx_keys:
            self._addr_query(nick)
        if time.time() - h["last_dial"] > HUNT_DIAL_EVERY:
            h["last_dial"] = time.time()
            self._dial_known(nick)
            self._dial_all_known()

    def stop_hunt(self):
        if self.hunt_timer is not None:
            try:
                self.hunt_timer.cancel()
            except Exception:
                pass
            self.hunt_timer = None
        self.hunt = None

# ----------------------------------------------------------------------
# СЕТЬ: отправка сообщений
# ----------------------------------------------------------------------