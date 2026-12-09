# -*- coding: utf-8 -*-
# HEARYOU — MQTT-ретранслятор («путь как у Linda»): свой мини-клиент
# MQTT 3.1.1 поверх TCP без внешних зависимостей + E2E-шифрование комнат.


import io
import os
import select
import socket
import ssl
import struct
import threading
import time
import traceback
from hearyou.common import CONFIG_PATH, PUBACK_INFLIGHT_MAX, PUBACK_TIMEOUT, PUBACK_TRIES, load_json
MQTT_BROKERS = [("broker.emqx.io", 8883), ("broker.hivemq.com", 8883),
                ("test.mosquitto.org", 8883)]
MQTT_PREFIX = "hearyou-v1"


# ---------------------------------------------------------------- MQTT 3.1.1

def _varint(n):
    out = bytearray()
    while True:
        d = n % 128
        n //= 128
        if n:
            d |= 0x80
        out.append(d)
        if not n:
            break
    return bytes(out)


class MiniMqtt:
    """Мини-клиент MQTT 3.1.1: CONNECT/SUBSCRIBE/PUBLISH/PUBACK/PINGREQ,
    переподключение по кругу к списку брокеров, пересылка пакетов в handler."""

    def __init__(self, handler, voice=False):
        self.handler = handler
        self.connected = False
        self.stopped = False
        self.subs = []
        self.sock = None
        self._mid = 0
        self._pub_drops = 0
        self._inflight = {}
        # v3.5.20: голосовая линия — второе MQTT-соединение ТОЛЬКО для звука:
        # видеопачки (бюджет MQTT_VID_BPS 128 КБ/с) больше не блокируют
        # голосовой сокет (head-of-line, send_ms_max 91.6 мс в диагностике).
        # voice=True — без теней-слушателей и без will.
        self.voice = bool(voice)
        # v3.5.20: брокер голосовой линии следует за основной (публичные
        # брокеры не федерируются — комната живёт только внутри одного)
        self.follow = None
        self._mis_t = 0.0
        # v3.4.7: Last Will — брокер сам разошлёт «bye», если соединение оборвалось
        self.will_topic = None
        self.will_msg = None
        self.on_reconnect = None
        # v3.5.10: текущий брокер (для «следования за пиром») и предпочитаемый
        # брокер — после расщепления пиров по разным брокерам
        self.host = None
        self.port = None
        self._prefer = None
        self._lock = threading.Lock()
        threading.Thread(target=self._loop, name="hy-mqtt-loop",
                         daemon=True).start()
        # v3.5.11: тени-слушатели — по одному соединению на каждый брокер из
        # списка, подписаны на те же топики. Пиры, разъехавшиеся по брокерам
        # после реконнектов, всё равно слышат друг друга.
        self._shadow_on = {}
        self._shadow_ver = 0
        if not self.voice:
            # v3.5.11: тени-слушатели — по одному соединению на каждый брокер из
            # списка, подписаны на те же топики. Пиры, разъехавшиеся по брокерам
            # после реконнектов, всё равно слышат друг друга.
            # v3.5.20: ТОЛЬКО у основной линии — голосовая не должна дублировать
            # входящие пакеты и плодить лишние соединения.
            try:
                _bl = self._broker_list()
            except Exception:
                _bl = list(MQTT_BROKERS)
            for _i, (_h, _p) in enumerate(_bl):
                threading.Thread(target=self._shadow_worker, args=(_i, _h, _p),
                                 name="hy-mqtt-shadow%d" % _i,
                                 daemon=True).start()

    # --- публичное ---

    def subscribe(self, topic):
        if topic not in self.subs:
            self.subs.append(topic)
            # v3.5.11: тени переподпишутся на новый топик (версия подписок)
            self._shadow_ver += 1
        if self.connected:
            try:
                self._send_subscribe(topic)
            except Exception:
                pass

    def publish(self, topic, payload, qos=0):
        with self._lock:
            if not self.connected or self.sock is None:
                raise RuntimeError("нет связи с ретранслятором")
            body = struct.pack(">H", len(topic)) + topic.encode("utf-8")
            flags = 0
            mid = None
            if qos:
                self._mid = (self._mid + 1) & 0xFFFF
                mid = self._mid
                body += struct.pack(">H", mid)
                flags = qos << 1
            body += payload
            pkt = _packet(3, flags, body)
            if qos and mid is not None:
                # v3.2.7: не держим в памяти слишком много неподтверждённых
                while len(self._inflight) >= PUBACK_INFLIGHT_MAX:
                    old = min(self._inflight.items(),
                              key=lambda kv: kv[1]["ts"])[0]
                    self._inflight.pop(old, None)
                    self._pub_drops += 1
            try:
                if not self._send_or_skip(pkt):
                    if qos and mid is not None:
                        # v3.2.7: не выбрасываем сразу — повторим из pump-цикла
                        self._inflight[mid] = {"pkt": pkt, "ts": time.time(),
                                               "tries": 0}
                    else:
                        self._pub_drops += 1
                    return
            except OSError:
                # v1.8.0: сбой отправки (таймаут = сеть притормозила). sendall мог
                # отправить пакет ЧАСТИЧНО — дальше поток MQTT был бы испорчен и
                # соединение тихо умирало (звук пропадал, keepalive не проходил).
                # Рвём соединение явно: pump-цикл сразу переподключится к брокеру.
                self._drop()
                raise RuntimeError("ретранслятор потерян, переподключаемся")
            if qos and mid is not None:
                self._inflight[mid] = {"pkt": pkt, "ts": time.time(),
                                       "tries": 1}

    def pub_drops(self):
        with self._lock:
            return self._pub_drops

    def _retry_inflight(self):
        # v3.2.7: QoS 1 без PUBACK повторяется; попытки исчерпаны — честный дроп
        now = time.time()
        for mid, e in list(self._inflight.items()):
            if now - e["ts"] < PUBACK_TIMEOUT:
                continue
            if e["tries"] >= PUBACK_TRIES:
                self._inflight.pop(mid, None)
                self._pub_drops += 1
                continue
            e["ts"] = now
            try:
                if self._send_or_skip(e["pkt"], timeout=0.5):
                    e["tries"] += 1
            except Exception:
                self._inflight.pop(mid, None)
                self._pub_drops += 1
                self._drop()
                return

    def _send_or_skip(self, data, timeout=0.1):
        """Отправка с бюджетом 0.1 с: если сокет не готов — кадр выбрасывается,
        соединение и поток не блокируются (sendall на медленной сети вешал
        отправку и рвал звук секундными паузами).
        v3.5.9: частичная запись без завершения портит поток MQTT — дальше
        брокер читает мусор и рвёт соединение. Честно рвём соединение сами,
        pump переподключится, а звонок переживёт пару секунд без видео.
        v3.5.10: если кадр НАЧАЛ писаться в поток — даём до ~1 с на дозапись:
        половина PUBLISH уже в TCP, рвать соединение из-за краткого затора
        (реконнект + переподписка + пауза в звонке) дороже ожидания."""
        s = self.sock
        if s is None:
            return False
        deadline = time.time() + timeout
        view = memoryview(data)
        while view:
            left = deadline - time.time()
            if left <= 0:
                if len(view) < len(data):
                    raise OSError("mqtt: частичная запись, поток повреждён")
                return False
            _, w, _ = select.select([], [s], [], left)
            if not w:
                if len(view) < len(data):
                    raise OSError("mqtt: частичная запись, поток повреждён")
                return False
            try:
                n = s.send(view)
            except (socket.timeout, BlockingIOError):
                # частичная запись уже возможна — поток повреждён
                raise
            if n <= 0:
                raise OSError("mqtt: сокет не принимает данные")
            if len(view) > n and len(view) == len(data):
                # v3.5.10: кадр начал писаться — продлеваем бюджет до ~1 с,
                # чтобы ДОПИСАТЬ его целиком (поток важнее пары секунд)
                deadline = time.time() + 1.0
            view = view[n:]
        return True

    def _drop(self):
        self.connected = False
        sock = self.sock
        self.sock = None
        if sock is not None:
            try:
                sock.close()
            except Exception:
                pass

    def prefer_broker(self, host):
        # v3.5.10: пир рапортует другой брокер — переезжаем к нему
        # («расщепление» пиров по брокерам лечится только переездом).
        port = 8883
        for h, p in MQTT_BROKERS:
            if h == host:
                port = p
                break
        self._prefer = (host, port)
        self._drop()

    def shadow_count(self):
        # v3.5.11: сколько тени-слушателей сейчас подключено (диагностика)
        try:
            return sum(1 for v in self._shadow_on.values() if v is not None)
        except Exception:
            return 0

    def _broker_list(self):
        # v3.5.11: общий список брокеров (custom из конфига — первым),
        # используется и основной линией, и тенями
        brokers = list(MQTT_BROKERS)
        try:
            custom = str((load_json(CONFIG_PATH, {}) or {})
                         .get("mqtt_broker") or "").strip()
            if custom and ":" in custom:
                _h, _p = custom.rsplit(":", 1)
                brokers.insert(0, (_h.strip(), int(_p)))
        except Exception:
            pass
        return brokers

    def _shadow_connect(self, host, port):
        # CONNECT без will: тень не должна рассылать «bye» при обрыве
        if port == 8883:
            s = self._tls_wrap(host, port)
        else:
            s = socket.create_connection((host, port), timeout=10)
        cid = ("hy-s" + os.urandom(6).hex()).encode("utf-8")
        body = struct.pack(">H", 4) + b"MQTT" + bytes([4, 0])
        body += struct.pack(">H", 60)
        body += struct.pack(">H", len(cid)) + cid
        s.sendall(_packet(1, 0, body))
        s.settimeout(1.0)
        deadline = time.time() + 10
        while time.time() < deadline:
            try:
                t, _fl, p = self._read_packet(s)
            except socket.timeout:
                continue
            if t == 2 and len(p) >= 2 and p[1] == 0:
                return s
            if t is not None:
                raise ConnectionError("ретранслятор отклонил подключение")
        raise ConnectionError("таймаут подключения к ретранслятору")

    def _shadow_sub(self, s, topic):
        body = struct.pack(">H", 1)
        t = topic.encode("utf-8")
        body += struct.pack(">H", len(t)) + t + b"\x00"
        s.sendall(_packet(8, 2, body))

    def _shadow_worker(self, idx, host, port):
        # v3.5.11: слушатель на одном брокере. Публикуем в один канал, но
        # СЛУШАЕМ все: куда бы пир ни опубликовал пакет — он придёт. Пока
        # основная линия сидит на этом же брокере, тень здесь не нужна.
        while not self.stopped:
            if self.connected and self.host == host and self.port == port:
                time.sleep(1.0)
                continue
            s = None
            try:
                s = self._shadow_connect(host, port)
                self._shadow_on[idx] = s
                last_ver = -1
                last_ping = time.time()
                while not self.stopped:
                    if (self.connected and self.host == host
                            and self.port == port):
                        break
                    if last_ver != self._shadow_ver:
                        last_ver = self._shadow_ver
                        for topic in list(self.subs):
                            self._shadow_sub(s, topic)
                    now = time.time()
                    if now - last_ping > 15:
                        s.sendall(_packet(12, 0, b""))
                        last_ping = now
                    try:
                        t, fl, p = self._read_packet(s)
                    except socket.timeout:
                        continue
                    if t == 3:                      # PUBLISH -> общий handler
                        try:
                            tl = struct.unpack(">H", p[:2])[0]
                            topic = p[2:2 + tl].decode("utf-8", "ignore")
                            qos = (fl >> 1) & 0x03
                            off = 2 + tl + (2 if qos else 0)
                            if qos and len(p) >= 4 + tl:
                                try:
                                    s.sendall(_packet(4, 0,
                                                      p[2 + tl:4 + tl]))
                                except Exception:
                                    pass
                            self.handler(topic, p[off:])
                        except Exception:
                            traceback.print_exc()
            except Exception:
                pass
            finally:
                if self._shadow_on.get(idx) is s:
                    self._shadow_on[idx] = None
                if s is not None:
                    try:
                        s.close()
                    except Exception:
                        pass
            if not self.stopped:
                time.sleep(2.0)

    # --- внутреннее ---

    def _send_subscribe(self, topic):
        self._mid = (self._mid + 1) & 0xFFFF
        body = struct.pack(">H", self._mid)
        t = topic.encode("utf-8")
        body += struct.pack(">H", len(t)) + t + b"\x00"
        self.sock.sendall(_packet(8, 2, body))

    @staticmethod
    def _tls_wrap(host, port):
        # v3.2.5: TLS (порт 8883). Сначала с проверкой сертификата; на
        # устройствах без CA-хранилища (Pydroid) — повтор без проверки,
        # шифрование трафика сохраняется.
        last = None
        for verify in (True, False):
            try:
                s = socket.create_connection((host, port), timeout=10)
                if verify:
                    ctx = ssl.create_default_context()
                else:
                    ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
                    ctx.check_hostname = False
                    ctx.verify_mode = ssl.CERT_NONE
                return ctx.wrap_socket(s, server_hostname=host)
            except Exception as e:
                last = e
        raise last

    def _connect(self, host, port):
        if port == 8883:
            s = self._tls_wrap(host, port)
        else:
            s = socket.create_connection((host, port), timeout=10)
        cid = (("hy-v" if self.voice else "hy-")
               + os.urandom(6).hex()).encode("utf-8")
        wt = self.will_topic.encode("utf-8") if self.will_topic else None
        # имя протокола "MQTT", уровень 4, флаги (will, QoS 0, не retain), keepalive 60
        body = struct.pack(">H", 4) + b"MQTT" + bytes([4, 0x04 if wt else 0])
        body += struct.pack(">H", 60)
        body += struct.pack(">H", len(cid)) + cid
        if wt:
            # v3.4.7: will-topic/will-message в payload CONNECT (MQTT 3.1.1)
            body += struct.pack(">H", len(wt)) + wt
            body += struct.pack(">H", len(self.will_msg)) + self.will_msg
        s.sendall(_packet(1, 0, body))
        s.settimeout(1.0)
        deadline = time.time() + 10
        while time.time() < deadline:
            try:
                t, _fl, p = self._read_packet(s)
            except socket.timeout:
                continue
            if t == 2 and len(p) >= 2 and p[1] == 0:
                return s
            if t is not None:
                raise ConnectionError("ретранслятор отклонил подключение")
        raise ConnectionError("таймаут подключения к ретранслятору")

    def _read_packet(self, s):
        h = self._recv_exact(s, 1)
        t = h[0] >> 4
        flags = h[0] & 0x0F
        mult = 1
        rl = 0
        while True:
            b = self._recv_exact(s, 1)[0]
            rl += (b & 127) * mult
            if not (b & 128):
                break
            mult *= 128
        payload = self._recv_exact(s, rl) if rl else b""
        return t, flags, payload

    @staticmethod
    def _recv_exact(s, n):
        # v3.4.5: bytearray вместо b"" += — O(n) вместо O(n^2) на 48-КБ чанках
        buf = bytearray()
        while len(buf) < n:
            chunk = s.recv(n - len(buf))
            if not chunk:
                raise ConnectionError("ретранслятор закрыл соединение")
            buf += chunk
        return bytes(buf)

    def _loop(self):
        brokers = self._broker_list()
        while not self.stopped:
            # v3.5.10: брокер, на котором сидит пир звонка, — первым
            order = brokers
            _pref = self._prefer
            if _pref:
                order = [_pref] + [b for b in brokers if b != _pref]
            # v3.5.20: голосовая линия садится на брокер основной линии первым —
            # публичные брокеры не федерируются, комната работает только внутри
            # одного брокера.
            _fol = self.follow
            if self.voice and _fol is not None and _fol.host:
                _fb = None
                for _b in brokers:
                    if _b[0] == _fol.host:
                        _fb = _b
                        break
                if _fb is None:
                    _fb = (_fol.host, 8883)
                order = [_fb] + [b for b in order if b[0] != _fol.host]
            for host, port in order:
                if self.stopped:
                    return
                try:
                    s = self._connect(host, port)
                except Exception:
                    # v2.0.0 HY-FAST: 1 с вместо 3 с — дыра в голосе при сбое
                    # брокера втрое короче
                    time.sleep(1.0)
                    continue
                self.sock = s
                self.connected = True
                self.host, self.port = host, port
                self._mis_t = 0.0
                try:
                    for topic in list(self.subs):
                        self._send_subscribe(topic)
                    try:
                        if self.on_reconnect:
                            # v3.4.7: сразу публикуем presence — иначе после рекика
                            # (v3.4.6) пиры видели нас офлайн до 45 с из-за will
                            self.on_reconnect()
                    except Exception:
                        pass
                    last_ping = time.time()
                    ping_pending = False
                    ping_sent = 0.0
                    while not self.stopped:
                        now = time.time()
                        # v3.5.20: голосовая линия переезжает вслед за основной
                        # (основная ротирует брокеров — голос разрывает соединение
                        # и коннектится к тому же брокеру; гистерезис 3 с, чтобы
                        # не flap-нуть во время кратковременной ротации основной)
                        if (self.voice and self.follow is not None
                                and self.follow.host
                                and self.host != self.follow.host):
                            if self._mis_t == 0.0:
                                self._mis_t = now
                            elif now - self._mis_t > 3.0:
                                self._mis_t = 0.0
                                raise ConnectionError(
                                    "голосовая линия: основной брокер сменился")
                        else:
                            self._mis_t = 0.0
                        # v3.4.6: ping каждые 15 с, и PINGRESP больше не
                        # игнорируем — полумёртвый TCP (брокер принял, но
                        # молчит: NAT/троттлинг) раньше жил минутами, звонок
                        # слепел и рвался «Связь потеряна». Теперь рвём за 6 с.
                        if now - last_ping > 15:
                            s.sendall(_packet(12, 0, b""))
                            last_ping = now
                            ping_pending = True
                            ping_sent = now
                        if ping_pending and now - ping_sent > 6:
                            raise ConnectionError(
                                "ретранслятор не отвечает на ping")
                        if self._inflight:
                            self._retry_inflight()
                        try:
                            t, fl, p = self._read_packet(s)
                        except socket.timeout:
                            continue
                        ping_pending = False   # любой входящий — соединение живо
                        if t == 3:                      # PUBLISH
                            try:
                                tl = struct.unpack(">H", p[:2])[0]
                                topic = p[2:2 + tl].decode("utf-8", "ignore")
                                qos = (fl >> 1) & 0x03
                                off = 2 + tl + (2 if qos else 0)
                                self.handler(topic, p[off:])
                            except Exception:
                                traceback.print_exc()
                        if t == 4 and len(p) >= 2:
                            # v3.2.7: PUBACK подтверждает доставку QoS 1 брокеру
                            try:
                                am = struct.unpack(">H", p[:2])[0]
                            except Exception:
                                am = None
                            if am is not None:
                                self._inflight.pop(am, None)
                except Exception:
                    pass
                self.connected = False
                self._drop()
                if not self.stopped:
                    # v2.0.0 HY-FAST: переподключаемся через 1 с — джиттер-буфер
                    # (300 мс+) + FEC часто полностью закрывают паузу
                    time.sleep(1.0)


def _packet(type_, flags, body):
    return bytes([(type_ << 4) | flags]) + _varint(len(body)) + body

# ----------------------------------------------------------------------
# СЕССИИ И ИСТОРИЯ
# ----------------------------------------------------------------------