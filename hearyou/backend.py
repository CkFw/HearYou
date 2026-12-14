# -*- coding: utf-8 -*-
# HEARYOU — Backend: сборка всех сетевых миксинов в один объект.


import os
import queue
import threading
import time
from hearyou.calls import CallMixin
from hearyou.discovery import HunterMixin
from hearyou.events import BusMixin
from hearyou.history import hist_flush
from hearyou.node import NodeMixin
from hearyou.relay_logic import RelayMixin
from hearyou.roster import SessionsMixin
from hearyou.sending import FileMixin, MessagingMixin
from hearyou.webrtc import MQTT_VID_BURST
class Backend(BusMixin, NodeMixin, RelayMixin, SessionsMixin,
              HunterMixin, MessagingMixin, FileMixin, CallMixin):
    def __init__(self, app):
        self.app = app
        # v3.2.4: активные передачи (fid -> состояние)
        self.file_tx = {}
        self.file_rx = {}
        self.file_offers = {}
        self.node = None
        self.ready = False
        self.my_port = 0
        self.my_nick = ""
        self.q = queue.Queue()
        self.sessions = {}
        self.hunt = None
        self.hunt_timer = None
        self._helloed = False
        self._seen_ids = {}
        self._seen_lock = threading.Lock()
        self.public_ip = ""
        self.mqtt = None
        # v3.5.20: отдельная голосовая линия MQTT (сокет только для звука)
        self.mqtt_voice = None
        self._rooms_sub = set()
        self.last_send_mode = ""
        self.stopped = False
        self.call = None
        # v3.2.5: E2E-ключи сессии (DH-2048) и секрет чата (анти-MITM);
        # v3.2.7: секрет хранится в зашифрованном store, не в открытом конфиге
        self.chat_secret = self._load_chat_secret()
        self._kx_priv = int.from_bytes(os.urandom(256), "big")
        self._kx_keys = {}
        self._kx_peer_pub = {}
        self._kx_sent = set()
        # v3.5.54: id последнего ключа сессии по нику — по смене ключа обнуляем
        # replay-счётчики (см. _cb_kx), иначе после перезахода одной стороны
        # tx/rx-окна расходятся и все пакеты падают как replay
        self._kx_keyid = {}
        # v3.2.6: TOFU-пины ников (кэш + предупреждение один раз)
        self._auth_pins = {}
        self._auth_warned = set()
        # v3.2.7: rate-limit входящих, запросы адреса (TOFU-проверённым)
        self._rate = {}
        self._rate_warned = set()
        self._addr_asked = {}
        # v3.3.0: EtM/replay/rekey/антидаунгрейд
        self._tx_seq = {}
        self._rx_seq = {}
        self._kx_time = {}
        self._kx_priv_n = {}
        self._legacy_warned = set()
        # v3.4.0: p2p-счётчик отправки, очередь неотправленных, персистентный replay
        self._tx_seq_p = {}
        self._seq_dirty = set()
        # v3.5.9: токен-бакет исходящего видео по релею (камера + демка)
        self._vid_tb = [MQTT_VID_BURST, time.monotonic()]
        self.outbox = []
        self._outbox_load()
        self._seq_restore()
        # v3.5.23: ожидание квитанции «доставлено» для текста, отправленного
        # пиру со статусом «online» (mid -> [key, время отправки])
        self._dwait = {}
        self._dwait_lock = threading.Lock()

    def shutdown(self):
        self.stopped = True
        self.stop_hunt()
        self._cleanup_call()
        try:
            self._seq_flush()
        except Exception:
            pass
        try:
            hist_flush()
        except Exception:
            pass
        try:
            if self.node is not None:
                self.node.stop()
                self.node.destroy()
        except Exception:
            pass
        try:
            if self.mqtt is not None:
                self.mqtt.stopped = True
                self.mqtt._drop()
        except Exception:
            pass
        # v3.5.20: останавливаем и голосовую линию
        try:
            if self.mqtt_voice is not None:
                self.mqtt_voice.stopped = True
                self.mqtt_voice._drop()
        except Exception:
            pass

# ----------------------------------------------------------------------
# UI: экран регистрации
# ----------------------------------------------------------------------