# -*- coding: utf-8 -*-
# HEARYOU — ретранслятор MQTT (путь как у Linda): presence / want / room.


import base64
import json
import os
import threading
import time
import traceback
from hearyou.common import ADDR_RE, CONFIG_PATH, DATA_HOME, DEDUPE_SEC, OUTBOX_PATH, PEERS_PATH, PRESENCE_TTL, RATE_LIMITS, REKEY_SEC, SECRET_PATH, load_json, load_store, packet_mac, prune_seen, read_enc_file, replay_ok, save_json, save_store, stream_xor, write_enc_file
from hearyou.crypto import _KX_P, auth_proof, kx_pack, kx_pub, room_id, room_key, session_key
from hearyou.history import hist_flush, hist_mark_dirty
from hearyou.mqtt import MQTT_PREFIX, MiniMqtt
class RelayMixin:
    # ---------------------------------------------------------------- статус
    def mqtt_line(self):
        if self.mqtt is not None and self.mqtt.connected:
            return "Ретранслятор: подключен"
        return "Ретранслятор: подключение…"

    # ---------------------------------------------------------------- поток
    def _mqtt_pump_loop(self):
        try:
            self.mqtt = MiniMqtt(self._mqtt_handler)
            self.mqtt.on_reconnect = self._mqtt_publish_presence
            # v3.5.20: отдельное MQTT-соединение только для голоса — видеопачки
            # (MQTT_VID_BPS 128 КБ/с) не блокируют голосовой сокет. Без теней,
            # без will; брокер следует за основной линией (follow).
            self.mqtt_voice = MiniMqtt(self._mqtt_handler, voice=True)
            self.mqtt_voice.follow = self.mqtt
        except Exception:
            traceback.print_exc()

    def _mqtt_rekick(self, diag=None):
        # v3.4.6: полу-живое соединение с брокером рвём принудительно (не чаще
        # раза в 15 с) — pump сразу переподключится к следующему брокеру и
        # переподпишется; звонок через ретранслятор оживает через ~2 с.
        now = time.time()
        if now - getattr(self, "_mqtt_rekick_t", 0.0) < 15.0:
            return
        self._mqtt_rekick_t = now
        m = self.mqtt
        if m is None:
            return
        if diag is not None:
            try:
                diag["relay_rekick"] = diag.get("relay_rekick", 0) + 1
            except Exception:
                pass
        try:
            m._drop()
        except Exception:
            pass

    def _presence_loop(self):
        # публикуем presence регулярно: пиры, которые подключились к
        # ретранслятору позже, всё равно нас увидят
        while not self.stopped:
            time.sleep(45.0)
            if self.stopped:
                return
            try:
                self._mqtt_publish_presence()
            except Exception:
                traceback.print_exc()
            try:
                # v3.5.53: пока окно спрятано в трей — не чаще раза в 10 минут
                # подтверждаем в hearyou_diag.txt, что процесс жив и presence
                # (значит и приём сообщений) продолжает работать. Если юзер
                # снова пожалуется «закрыл в трей — мне не могут отправить»,
                # отсутствие строк «tray: alive» покажет, что процесс умер.
                if getattr(self.app, "_win_hidden", False):
                    _tn = time.time()
                    if _tn - getattr(self, "_tray_diag_t", 0.0) >= 600.0:
                        self._tray_diag_t = _tn
                        with open(os.path.join(DATA_HOME,
                                               "hearyou_diag.txt"), "a",
                                  encoding="utf-8") as _f:
                            _f.write(time.strftime("%H:%M:%S ")
                                     + "tray: alive (сеть работает)\n")
            except Exception:
                pass
            try:
                # v3.4.7: пиры через реле, молчащие дольше PRESENCE_TTL, — офлайн.
                # Раньше статус «в сети» висел вечно (пир вышел — а у тебя онлайн).
                _now0 = time.time()
                for _k, _s in list(self.sessions.items()):
                    if (_s.online and _k.startswith("mqtt:")
                            and _s.last_seen > 0.0
                            and _now0 - _s.last_seen > PRESENCE_TTL):
                        _s.online = False
                        self.post(self.app.on_peer_offline, _k)
            except Exception:
                traceback.print_exc()
            try:
                self._rekey_tick()
            except Exception:
                traceback.print_exc()
            try:
                self._outbox_flush()
            except Exception:
                traceback.print_exc()
            try:
                self._seq_flush()
            except Exception:
                traceback.print_exc()
            try:
                hist_flush()
            except Exception:
                traceback.print_exc()
            try:
                self._sessions_prune()
            except Exception:
                traceback.print_exc()
            try:
                # v3.5.33: пир снова онлайн — продолжаем упавшие передачи
                self._file_autoresume_tick()
            except Exception:
                traceback.print_exc()

    def _rekey_tick(self):
        # v3.3.0: ротация ключей — раз в REKEY_SEC поднимаем новое DH-рукопожатие.
        # У ника появляется собственное эфемерное priv; обе стороны сходятся к
        # новому ключу через обычный обмен kx (prev != pub -> ответ автоматом).
        now = time.time()
        busy = {st.get("key", "")[5:] for st in
                list(self.file_tx.values()) + list(self.file_rx.values())
                if st.get("state") in ("tx", "rx", "sent")}
        # v3.4.4: активный звонок не рвём ротацией ключей посреди разговора
        try:
            _c = self.call
            if _c is not None and _c.get("state") == "active":
                _ck = str(_c.get("key", ""))
                _cn = _ck[5:] if _ck.startswith("mqtt:") \
                    else self._nick_from_peers(_ck)
                if _cn:
                    busy.add(_cn)
        except Exception:
            pass
        for nick, t0 in list(self._kx_time.items()):
            if nick not in self._kx_keys or nick in busy:
                continue
            if now - t0 < REKEY_SEC:
                continue
            self._kx_priv_n[nick] = int.from_bytes(os.urandom(256), "big")
            self._kx_keys.pop(nick, None)
            self._kx_time.pop(nick, None)
            self._kx_sent.discard(nick)
            self._kx_start(nick)

    # ---------------------------------------------------------------- топики
    def _mqtt_publish_presence(self):
        if self.mqtt is None or not self.my_nick:
            return
        topic = MQTT_PREFIX + "/who/" + self.my_nick
        if topic not in self._rooms_sub:
            self._rooms_sub.add(topic)
            self.mqtt.subscribe(topic)
        # слушаем и «меня ищут»
        wtopic = MQTT_PREFIX + "/want/" + self.my_nick
        if wtopic not in self._rooms_sub:
            self._rooms_sub.add(wtopic)
            self.mqtt.subscribe(wtopic)
        # v3.2.7: публичный presence больше НЕ несёт addr (твой IP) — адрес
        # уходит только TOFU-проверённому пир, E2E-пакетом канала "addr"
        if getattr(self.mqtt, "will_topic", None) != topic:
            # v3.4.7: will = подписанный «bye» — при закрытии/падении приложения
            # брокер сам разошлёт его подписчикам /who/<ник>, пиры сразу увидят офлайн
            self.mqtt.will_topic = topic
            self.mqtt.will_msg = json.dumps(
                {"nick": self.my_nick, "bye": 1,
                 "p": auth_proof(self.my_nick)}).encode("utf-8")
        payload = json.dumps({"nick": self.my_nick, "id": self.own_id(),
                              "p": auth_proof(self.my_nick)}).encode("utf-8")
        try:
            self.mqtt.publish(topic, payload, qos=0)
        except Exception:
            pass

    def _mqtt_ensure_room(self, other_nick):
        if self.mqtt is None or not self.my_nick or not other_nick:
            return
        topic = MQTT_PREFIX + "/room/" + room_id(self.my_nick, other_nick)
        if topic not in self._rooms_sub:
            self._rooms_sub.add(topic)
            self.mqtt.subscribe(topic)
            # v3.5.20: голосовая линия слушает те же комнаты (двойная доставка
            # входящих конвертов гасится дедупом _relay_once)
            _v = getattr(self, "mqtt_voice", None)
            if _v is not None:
                try:
                    _v.subscribe(topic)
                except Exception:
                    pass

    # ---------------------------------------------------------------- обработка
    def _mqtt_handler(self, topic, payload):
        try:
            if topic.startswith(MQTT_PREFIX + "/who/"):
                nick = topic.rsplit("/", 1)[1]
                self._cb_mqtt_presence(nick, json.loads(payload.decode("utf-8")))
            elif topic.startswith(MQTT_PREFIX + "/want/"):
                nick = topic.rsplit("/", 1)[1]
                self._cb_mqtt_want(nick, json.loads(payload.decode("utf-8")))
            elif topic.startswith(MQTT_PREFIX + "/room/"):
                self._cb_mqtt_relay(json.loads(payload.decode("utf-8")))
        except Exception:
            traceback.print_exc()

    def _cb_mqtt_presence(self, nick, data):
        if not self._rate_ok(nick, "msg"):
            return
        try:
            pid = str((data or {}).get("id") or "")
            addr = str((data or {}).get("addr") or "")
        except Exception:
            return
        if not nick:
            return
        # v3.4.7: Last Will «bye» — пир закрыл/потерял соединение, гасим статус сразу.
        # Подпись проверяем: чужой «bye» на нас не подействует.
        if (data or {}).get("bye"):
            if not self._auth_ok(nick, str((data or {}).get("p") or "")):
                return
            _s = self.sessions.get("mqtt:" + nick)
            if _s is not None and _s.online:
                # v3.5.34: анти-флап. Под тяжёлой передачей файлов соединение
                # пира с брокером рвётся регулярно, но он переподключается за
                # секунду — мгновенное гашение статуса давало «Пир отключился/
                # в сети» по кругу каждые несколько секунд. Даём 20 с на то,
                # чтобы пир «проявился»: любой его пакет обновляет last_seen.
                # Не проявился — гасим честно (плюс страховка PRESENCE_TTL).
                _prev = getattr(_s, "_bye_tmo", None)
                if _prev is not None:
                    _prev.cancel()
                _bye_sess = _s

                def _bye_offline():
                    try:
                        if (_bye_sess.online
                                and time.time() - _bye_sess.last_seen > 18.0):
                            _bye_sess.online = False
                            _bye_sess.last_seen = 0.0
                            self.post(self.app.on_peer_offline, _bye_sess.key)
                    except Exception:
                        traceback.print_exc()

                _tmo = threading.Timer(20.0, _bye_offline)
                _tmo.daemon = True
                _tmo.start()
                _s._bye_tmo = _tmo
            return
        # v3.2.6: проверяем подтверждение владения ником до всех веток;
        # при провайде во время регистрации считаем ник занятым
        if not self._auth_ok(nick, str((data or {}).get("p") or "")):
            st = getattr(self.app, "_nick_state", None)
            if st and st.get("nick") == nick and not st.get("done"):
                st["done"] = True
                self.post(self.app.set_nick_status,
                          "Ник «" + nick + "» уже занят", "bad")
            return
        # проверка ника на экране регистрации
        st = getattr(self.app, "_nick_state", None)
        if st and st.get("nick") == nick and not st.get("done"):
            st["done"] = True
            if pid and pid == self.own_id():
                self.post(self.app.set_nick_status,
                          "Ник «" + nick + "» — это ты", "warn")
            else:
                self.post(self.app.set_nick_status,
                          "Ник «" + nick + "» уже занят", "bad")
            return
        if pid and pid == self.own_id():
            return
        # v3.5.42: брокер возвращает нашу же публикацию в who/<мой ник> (мы
        # подписаны на собственную тему) — с пустым pid гвард выше не срабатывает
        # и создавался чат с самим собой. Сравниваю и по нику.
        if nick == str(self.my_nick or "").strip().lower():
            return
        # интересен ли нам этот пир?
        want = bool(self.hunt and self.hunt.get("nick") == nick)
        known = nick in load_store(PEERS_PATH, {})
        have = ("mqtt:" + nick) in self.sessions
        if not (want or known or have):
            return
        self._remember_peer(nick, addr if ADDR_RE.match(addr) else "", "")
        if not ADDR_RE.match(addr):
            # v3.2.7: адрес в presence больше не ходит — просим по E2E
            self._addr_query(nick)
        self._mqtt_ensure_room(nick)
        sess = self._ensure_session("mqtt:" + nick, nick)
        sess.last_seen = time.time()
        if not sess.online:
            sess.online = True
            sess.last_mode = "relay"
            self.post(self.app.on_hunt_found, nick, True)
            # v3.1.9: пир пришёл онлайн — сразу шлём свой профиль (фото/
            # описание). Раньше профиль уезжал только после первого пакета
            # от пира, и смена авы на ПК не доходила до телефона.
            self._maybe_send_prof("mqtt:" + nick, force=True)

    def _cb_mqtt_want(self, nick, data):
        if not self._rate_ok(nick, "msg"):
            return
        try:
            f = str((data or {}).get("f") or "")
        except Exception:
            f = ""
        if not f or f == self.my_nick:
            return
        if nick != self.my_nick:
            return
        # нас ищут — отвечаем presence и открываем комнату
        self._mqtt_publish_presence()
        self._remember_peer(f, "", "")
        self._mqtt_ensure_room(f)
        sess = self._ensure_session("mqtt:" + f, f)
        sess.last_seen = time.time()
        if not sess.online:
            sess.online = True
            sess.last_mode = "relay"
            self.post(self.app.on_hunt_found, f, True)
            # v3.1.9: встречного (нас нашли) тоже сразу знакомим с профилем
            self._maybe_send_prof("mqtt:" + f, force=True)

    def _relay_once(self, env):
        """v3.5.20: дедуп relay-конвертов ДО расшифровки.

        Комнаты теперь слушают ОДНОВРЕМЕННО несколько соединений (основная
        линия + голосовая + тени) — один и тот же конверт приходит дважды.
        Ключ: (отправитель, "n") для E2E-пакетов (номер уникален), для legacy —
        (отправитель, хэш начала шифротекста). TTL 30 с, ёмкость 512.
        Потокобезопасно: пакеты приходят из нескольких сетевых потоков."""
        f = str((env or {}).get("f") or "")
        if not f:
            return True
        n = (env or {}).get("n")
        if n is not None:
            k = (f, str(n))
        else:
            k = (f, str((env or {}).get("b") or "")[:64])
        now = time.time()
        d = getattr(self, "_relay_dedup", None)
        if d is None:
            d = self._relay_dedup = {}
            self._relay_dedup_lock = threading.Lock()
        with self._relay_dedup_lock:
            if d.get(k):
                return False
            d[k] = now
            if len(d) > 512:
                _old = now - 30.0
                for _k in [_kk for _kk, _tt in d.items() if _tt < _old]:
                    d.pop(_k, None)
                while len(d) > 512:
                    d.pop(next(iter(d)))
        return True

    def _cb_mqtt_relay(self, env):
        try:
            f = str((env or {}).get("f") or "")
            t = str((env or {}).get("t") or "")
            mid = str((env or {}).get("id") or "")
            raw = base64.b64decode(str((env or {}).get("b") or ""))
        except Exception:
            return
        if not f or t != self.my_nick or f == self.my_nick:
            return
        # v3.5.20: дедуп — тот же конверт может прийти из двух соединений
        if not self._relay_once(env):
            return
        # v3.2.7: защита CPU — лимит ещё ДО расшифровки конверта
        if not self._rate_ok(f, "raw"):
            return
        if not self._auth_ok(f, str(env.get("p") or "")):
            return
        # v3.4.7: любой подписанный пакет через реле — пир жив, обновляем last_seen
        _ls = self.sessions.get("mqtt:" + f)
        if _ls is not None:
            _ls.last_seen = time.time()
        if "kx" in env:
            self._cb_kx(f, env)
            return
        sk = self._kx_keys.get(f)
        payload = None
        if env.get("ev") == 2:
            if sk is None:
                self._kx_sent.discard(f)
                self._kx_start(f)
                return
            sig = str(env.get("s") or "")
            if sig and sig != packet_mac(sk, str(env.get("b") or ""),
                                         env.get("n")):
                # v3.3.0: EtM — битый/подменённый пакет отбрасываем до расшифровки
                self.post(self.app.set_conn,
                          "Пакет от «" + f + "» повреждён или подменён — "
                          "отброшен", "warn")
                return
            # replay-проверка строго ПОСЛЕ MAC: подделать "n" без ключа нельзя,
            # значит окно (_rx_seq) никто не отравит ложным большим номером
            if not replay_ok(self._rx_seq, f, env.get("n")):
                return
            try:
                payload = json.loads(stream_xor(sk, raw).decode("utf-8"))
            except Exception:
                traceback.print_exc()
                return
        else:
            # старый формат (совместимость со старыми версиями) или наш
            # пакет, отправленный до завершения рукопожатия
            try:
                payload = json.loads(
                    stream_xor(room_key(self.my_nick, f),
                               raw).decode("utf-8"))
            except Exception:
                if sk is None:
                    return
                try:
                    payload = json.loads(
                        stream_xor(sk, raw).decode("utf-8"))
                except Exception:
                    traceback.print_exc()
                    return
        kind = str((payload or {}).get("kind") or "msg")
        # v3.2.7: лимит по фактическому классу пакета
        cls = ("file" if kind == "file"
               else "voice" if kind in ("voice", "video", "webrtc", "call",
                                        "live")
               else "msg")
        if not self._rate_ok(f, cls):
            return
        # звонки и голос идут тем же E2E-каналом, что и сообщения
        if kind in ("addr", "call", "voice", "webrtc", "video", "voice_msg",
                    "prof", "file", "rcpt", "live"):
            self._remember_peer(f, "", "")
            self._mqtt_ensure_room(f)
            sess = self._ensure_session("mqtt:" + f, f)
            if not sess.online:
                sess.online = True
                sess.last_mode = "relay"
            self._maybe_send_prof("mqtt:" + f)
            if kind == "call":
                self._cb_call("mqtt:" + f, payload)
            elif kind == "webrtc":
                self._cb_webrtc("mqtt:" + f, payload)
            elif kind == "video":
                self._cb_video("mqtt:" + f, payload)
            elif kind == "prof":
                self._cb_prof("mqtt:" + f, payload)
            elif kind == "voice_msg":
                self._cb_voice_msg("mqtt:" + f, payload)
            elif kind == "addr":
                self._cb_addr("mqtt:" + f, payload)
            elif kind == "file":
                self._cb_file("mqtt:" + f, payload)
            elif kind == "rcpt":
                self._cb_rcpt(f, payload)
            elif kind == "live":
                self._cb_live("mqtt:" + f, payload)
            else:
                self._cb_voice("mqtt:" + f, payload)
            return
        # сообщение (kind=="msg" или поле kind отсутствует — старые версии)
        text = str((payload or {}).get("text") or "")
        if not text:
            return
        ts = float((payload or {}).get("ts") or time.time())
        # v3.5.3: дедуп по id ПАКЕТА — env.id всегда пуст, поэтому QoS1-дубли
        # и мультипуть-копии из P2P раньше не отсеивались
        pmid = str((payload or {}).get("id") or "")
        if not self._seen_once(pmid):
            return
        self._remember_peer(f, "", "")
        self._mqtt_ensure_room(f)
        # v3.5.3: если с этим ником уже есть прямой P2P-чат — доставляем
        # сообщение в него, а не в отдельную mqtt-сессию (иначе чат дублируется)
        pk = self._sess_key_for_nick(f)
        sess = self.sessions[pk] if pk is not None \
            else self._ensure_session("mqtt:" + f, f)
        if not sess.online:
            sess.online = True
            sess.last_mode = "relay"
        self._maybe_send_prof("mqtt:" + f)
        sess.add_remote(text, ts, mid=pmid)
        self.post(self.app.on_new_msg, sess.key, text, False, ts)
        if pmid:
            self.send_rcpt("mqtt:" + f, pmid, "d")

    # ------------------------------------------- аутентификация ника (TOFU)
    def _auth_pin_get(self, nick):
        p = self._auth_pins.get(nick)
        if p:
            return p
        try:
            e = load_store(PEERS_PATH, {}).get(nick) or {}
        except Exception:
            e = {}
        p = str(e.get("authp") or "")
        if p:
            self._auth_pins[nick] = p
        return p

    def _auth_pin_set(self, nick, p):
        self._auth_pins[nick] = p
        try:
            peers = load_store(PEERS_PATH, {})
            e = peers.get(nick) or {}
            e["authp"] = p
            peers[nick] = e
            save_store(PEERS_PATH, peers)
        except Exception:
            pass

    def _auth_ok(self, nick, p):
        p = str(p or "")
        pinned = self._auth_pin_get(nick)
        if not pinned:
            if p:
                self._auth_pin_set(nick, p)
            return True
        if p == pinned:
            return True
        if nick not in self._auth_warned:
            self._auth_warned.add(nick)
            self.post(self.app.set_conn,
                      "Ник «" + nick + "» перехвачен другим устройством — "
                      "сообщения от него блокируются (удали чат, чтобы "
                      "разблокировать)", "bad")
        return False

    # --------------------------------- v3.2.7: rate-limit входящих пакетов
    def _rate_ok(self, who, cls="msg"):
        """Токен-бакет на (пир, класс): msg/voice/file/raw. Защита от флуда
        чанками/пакетами — частично ещё до расшифровки."""
        lim, burst = RATE_LIMITS.get(cls, RATE_LIMITS["msg"])
        now = time.monotonic()
        k = (who, cls)
        b = self._rate.get(k)
        if b is None:
            if len(self._rate) > 512:
                self._rate.clear()
            self._rate[k] = [float(burst), now]
            return True
        b[0] = min(float(burst), b[0] + (now - b[1]) * lim)
        b[1] = now
        if b[0] < 1.0:
            if who not in self._rate_warned:
                self._rate_warned.add(who)
                self.post(self.app.set_conn,
                          "Собеседник «" + str(who) + "» шлёт слишком много "
                          "пакетов — часть отброшена", "warn")
            return False
        b[0] -= 1.0
        return True

    # ------------------- v3.2.7: секрет в store + адрес TOFU-пирам
    def _load_chat_secret(self):
        # секрет чата — в зашифрованном store; из открытого конфига
        # переносим и стираем
        try:
            raw = read_enc_file(SECRET_PATH)
            s = raw.decode("utf-8", "ignore").strip() if raw else ""
        except Exception:
            s = ""
        if s:
            return s
        try:
            cfg = load_json(CONFIG_PATH, {})
            s = str(cfg.get("chat_secret") or "")
            if s:
                write_enc_file(SECRET_PATH, s.encode("utf-8"))
                cfg.pop("chat_secret", None)
                save_json(CONFIG_PATH, cfg)
        except Exception:
            pass
        return s

    def _addr_query(self, nick):
        # просим адрес напрямую: канал E2E, доступен только пирам,
        # прошедшим TOFU-проверку (и с установленным DH-ключом)
        now = time.time()
        if now - self._addr_asked.get(nick, 0.0) < 60.0:
            return
        if nick not in self._kx_keys:
            return
        self._addr_asked[nick] = now
        try:
            self.send_peer("mqtt:" + nick, "addr", {"a": "addrq"}, qos=0)
        except Exception:
            pass

    def _cb_addr(self, pid, value):
        v = value or {}
        a = str(v.get("a") or "")
        if a == "addrq":
            try:
                self.send_peer(pid, "addr",
                               {"a": "addr", "addr": self.my_addr()}, qos=0)
            except Exception:
                pass
            return
        if a != "addr":
            return
        addr = str(v.get("addr") or "")
        if not ADDR_RE.match(addr):
            return
        nick = self._prof_nick_for(pid)
        if not nick:
            return
        self._remember_peer(nick, addr, "" if pid.startswith("mqtt:") else pid)
        sess = self.sessions.get(pid)
        if sess is not None and sess.last_mode == "relay":
            # есть прямой путь — пробуем подняться с реле на P2P
            self.post(self._dial_from_addr, addr)

    def _dial_from_addr(self, addr):
        m = ADDR_RE.match(str(addr or ""))
        if m and self.node is not None:
            self._dial(m.group(1), int(m.group(2)))

    # ------------------------------------------------- E2E-ключи (DH-2048)
    def _kx_start(self, nick, pid=None):
        if not self.my_nick:
            return
        if nick in self._kx_sent:
            return
        self._kx_sent.add(nick)
        env = {"f": self.my_nick, "t": nick,
               "p": auth_proof(self.my_nick),
               "kx": base64.b64encode(
                   kx_pack(kx_pub(self._kx_priv))).decode("ascii")}
        sent = False
        if self.mqtt is not None:
            try:
                self.mqtt.publish(
                    MQTT_PREFIX + "/room/" + room_id(self.my_nick, nick),
                    json.dumps(env).encode("utf-8"), qos=0)
                sent = True
            except Exception:
                traceback.print_exc()
        node = self.node
        if node is not None:
            # v3.4.0: рукопожатие и по прямому каналу (pid от _send_p2p либо из peers)
            pids = [pid] if pid else []
            if not pids:
                try:
                    e = (load_store(PEERS_PATH, {}).get(nick) or {})
                except Exception:
                    e = {}
                if e.get("id"):
                    pids.append(e["id"])
            try:
                online = set(node.peer_ids)
            except Exception:
                online = set()
            for p in pids:
                if p not in online:
                    # устаревший pid из peers-store (пир уже отключён) —
                    # только шум; рукопожатие уйдёт по ретранслятору
                    continue
                try:
                    node.send_json(p, "kx", env)
                    sent = True
                except Exception:
                    traceback.print_exc()
        if not sent:
            self._kx_sent.discard(nick)

    def _cb_kx(self, nick, env):
        try:
            peer_pub = int.from_bytes(
                base64.b64decode(str(env.get("kx") or "")), "big")
        except Exception:
            return
        if peer_pub <= 1 or peer_pub >= _KX_P:
            return
        prev = self._kx_peer_pub.get(nick)
        self._kx_peer_pub[nick] = peer_pub
        # v3.3.0: при ре-рукопожатии у ника своё эфемерное priv (_kx_priv_n)
        priv = self._kx_priv_n.get(nick, self._kx_priv)
        shared = pow(peer_pub, priv, _KX_P)
        k = session_key(shared, self.my_nick, nick, self.chat_secret)
        # v3.5.54: ключ сессии сменился (новое рукопожатие: перезаход, rekey,
        # переустановка APK) — обнуляем replay-счётчики этого ника на ОБОИХ
        # сторонах симметрично: оба вычисляют один и тот же новый ключ в
        # одном и том же шаге handshake, значит оба видят смену. Раньше
        # tx/rx-окна жили отдельно от ключей: после перезахода одной стороны
        # сохранённые счётчики расходились, и ВСЕ пакеты в обе стороны
        # отбрасывались как replay (MAC сходился, а n <= rx-окна) —
        # «переписка не идёт, пока оба не перезапустятся». Теперь каждая
        # новая сессия начинает окна с нуля; защита от replay не слабеет —
        # пакеты старого ключа всё равно отбрасываются по MAC.
        prev_k = self._kx_keyid.get(nick)
        self._kx_keyid[nick] = k
        if prev_k != k:
            self._tx_seq[nick] = 0
            self._rx_seq[nick] = 0
            self._tx_seq_p[nick] = 0
            self._rx_seq["p:" + nick] = 0
            self._seq_dirty.add((nick, "m", "t"))
            self._seq_dirty.add((nick, "m", "r"))
            self._seq_dirty.add((nick, "p", "t"))
            self._seq_dirty.add((nick, "p", "r"))
        self._kx_keys[nick] = k
        self._kx_time[nick] = time.time()
        if prev != peer_pub:
            self._kx_sent.discard(nick)
            self._kx_start(nick)

    # ---------------------------------------------------------------- отправка
    def send_peer(self, key, channel, payload, qos=1):
        """Отправка JSON пиру: напрямую (librats) или через ретранслятор (E2E).

        Для ретранслятора channel превращается в поле kind внутри зашифрованного
        пакета — получатель маршрутизирует его в msg/call/voice/webrtc.
        """
        if key.startswith("mqtt:"):
            if self.mqtt is None:
                raise RuntimeError("нет связи с ретранслятором")
            nick = key[5:]
            body = dict(payload)
            body["kind"] = channel
            data = json.dumps(body).encode("utf-8")
            rk = self._kx_keys.get(nick)
            if rk is None:
                # v3.2.5: рукопожатие DH — до 2 с ждём ключ сессии; если пир
                # на старой версии (kx не пришёл), откат на старый ключ.
                # v3.4.4: голос НЕ ждёт — иначе поток-отправитель встаёт на 2 с
                # за пакет и звонок захлёбывается; кадр выбрасывается сразу,
                # ключ поднимется фоном (kx уже отправлен).
                self._kx_start(nick)
                if channel not in ("voice", "live"):
                    deadline = time.time() + 2.0
                    while rk is None and time.time() < deadline:
                        time.sleep(0.05)
                        rk = self._kx_keys.get(nick)
                    if rk is None:
                        # v3.4.3: рукопожатие не сошлось — разрешаем повторную
                        # отправку kx при следующей попытке
                        self._kx_sent.discard(nick)
            if rk is not None:
                # v3.3.0: Encrypt-then-MAC + монотонный номер пакета
                ct = stream_xor(rk, data)
                b64b = base64.b64encode(ct).decode("ascii")
                self._tx_seq[nick] = seq = self._tx_seq.get(nick, 0) + 1
                self._seq_dirty.add((nick, "m", "t"))
                env = {"f": self.my_nick, "t": nick, "ev": 2,
                       "p": auth_proof(self.my_nick),
                       "b": b64b, "n": seq,
                       "s": packet_mac(rk, b64b, seq)}
            elif self._auth_pin_get(nick):
                # v3.4.3: анти-даунгрейд без плашки «подозрение на подмену» —
                # кидаем исключение, send_text/send_voice_msg поставят пакет
                # в очередь («…») с авторетраем. Легаси-ключ из ников
                # по-прежнему не отдаётся.
                raise RuntimeError(
                    "E2E-рукопожатие недоступно — сообщение в очереди")
            else:
                rk = room_key(self.my_nick, nick)
                env = {"f": self.my_nick, "t": nick,
                       "p": auth_proof(self.my_nick),
                       "b": base64.b64encode(
                           stream_xor(rk, data)).decode("ascii")}
                if nick not in self._legacy_warned:
                    self._legacy_warned.add(nick)
                    self.post(self.app.set_conn,
                              "Собеседник «" + nick + "» на старой версии — "
                              "канал без полноценного E2E", "warn")
            # v3.5.20: голос уходит через ОТДЕЛЬНОЕ голосовое соединение —
            # видеопачки не задерживают голосовые кадры (head-of-line на
            # общем сокете давал send_ms_max 91.6 мс). Нет голосовой линии
            # или она ещё коннектится — прежний путь через основную.
            _conn = self.mqtt
            # v3.5.45: видео тоже уходит через ОТДЕЛЬНОЕ соединение. Кадры камеры (qos=0,
            # до десятков КБ) в общем потоке с файлами/сообщениями забивали сокет —
            # брокер рвал линию через ~3 с («вебка 3 секунды при 2 fps и зависла»),
            # а передача файлов во время звонка шла с дырами. Голосовая линия слушает
            # те же room-темы (_mqtt_ensure_room), двойная доставка гасится _relay_once.
            if channel in ("voice", "video"):
                _v = getattr(self, "mqtt_voice", None)
                if _v is not None and _v.connected:
                    _conn = _v
                elif channel == "video":
                    # v3.5.47: кадры видео НЕ фолбэкают на основную линию, пока
                    # голосовая переподключается. Фолбэк снова забивал основной
                    # сокет видеопачками — брокер рвал ОСНОВНУЮ линию, замирало
                    # всё (и вебка «поработала 3 с и зависла», и файлы с дырами).
                    # Кадры честно выбрасываются на 1-2 с реконнекта голосовой
                    # линии (pump переподключается за ~1 с), а голос/тексты живут.
                    raise RuntimeError("голосовая линия не готова")
            _conn.publish(
                MQTT_PREFIX + "/room/" + room_id(self.my_nick, nick),
                json.dumps(env).encode("utf-8"), qos=qos)
        else:
            self._send_p2p(key, channel, payload)

    # ------------------------------- v3.5.3: мультипуть-доставка текста

    def _seen_once(self, mid):
        """Потокобезопасный дедуп по id пакета (MQTT и librats приходят из
        разных потоков — при мультипути обе копии могут прийти одновременно)."""
        if not mid:
            return True
        now = time.time()
        with self._seen_lock:
            if mid in self._seen_ids and now - self._seen_ids[mid] \
                    < DEDUPE_SEC:
                return False
            self._seen_ids[mid] = now
            if len(self._seen_ids) > 2000:
                self._seen_ids = prune_seen(self._seen_ids, now)
        return True

    def _sess_key_for_nick(self, nick):
        """Ключ существующей прямой P2P-сессии для ника, если есть."""
        if not nick:
            return None
        for k2 in self.sessions:
            if not k2.startswith("mqtt:") \
                    and self._nick_from_peers(k2) == nick:
                return k2
        return None

    def _mirror_msg_via_relay(self, key, payload):
        """v3.5.3: мультипуть для текста P2P-чата — дублируем пакет в
        ретранслятор, если для ника уже поднят E2E и есть связь с брокером.
        Получатель дедуплицирует по id. Best-effort: ошибки глотаются."""
        if key.startswith("mqtt:") or self.mqtt is None:
            return
        nick = self._p2p_nick(key)
        if not nick or self._kx_keys.get(nick) is None:
            return
        try:
            self.send_peer("mqtt:" + nick, "msg", payload, qos=1)
        except Exception:
            traceback.print_exc()

    # ------------------------------- v3.4.0: шифрование прямого P2P-канала
    def _p2p_nick(self, pid):
        nick = self._nick_from_peers(pid)
        if not nick:
            sess = self.sessions.get(pid)
            if sess is not None:
                sn = sess.nick
                if sn and not sn.startswith("id:"):
                    nick = sn
        return nick

    def _send_p2p(self, pid, channel, payload):
        """Прямой канал librats с тем же E2E, что и ретранслятор:
        DH-ключ по нику + stream_xor + Encrypt-then-MAC + replay-номер."""
        node = self.node
        if node is None:
            raise RuntimeError("нет P2P-узла")
        nick = self._p2p_nick(pid)
        if not nick:
            # hello ещё не дошёл — ника нет, шифровать нечем (старое поведение)
            node.send_json(pid, channel, payload)
            return
        rk = self._kx_keys.get(nick)
        if rk is None:
            # v3.4.4: голос не ждёт рукопожатие (см. send_peer) — иначе
            # поток-отправитель встаёт на 2 с за кадр и звонок захлёбывается
            self._kx_start(nick, pid=pid)
            if channel not in ("voice", "live"):
                deadline = time.time() + 2.0
                while rk is None and time.time() < deadline:
                    time.sleep(0.05)
                    rk = self._kx_keys.get(nick)
                if rk is None:
                    self._kx_sent.discard(nick)
        if rk is not None:
            body = dict(payload)
            body["kind"] = channel
            data = json.dumps(body).encode("utf-8")
            ct = stream_xor(rk, data)
            b64b = base64.b64encode(ct).decode("ascii")
            seq = self._seq_tx_next(nick, p2p=True)
            env = {"v": 1, "k": channel, "b": b64b, "n": seq,
                   "s": packet_mac(rk, b64b, seq),
                   "p": auth_proof(self.my_nick)}
            node.send_json(pid, "enc", env)
        elif self._auth_pin_get(nick):
            # анти-даунгрейд: у пира есть TOFU-пин, а E2E «вдруг» не поднялся
            raise RuntimeError("E2E-рукопожатие не удалось — отправка отменена")
        else:
            if nick not in self._legacy_warned:
                self._legacy_warned.add(nick)
                self.post(self.app.set_conn,
                          "Собеседник «" + nick + "» на старой версии — "
                          "прямой канал без полноценного E2E", "warn")
            node.send_json(pid, channel, payload)

    def _cb_p2p_kx(self, pid, env):
        nick = self._p2p_nick(pid)
        if not nick or not self._rate_ok(pid, "raw"):
            return
        if not self._auth_ok(nick, str((env or {}).get("p") or "")):
            return
        self._cb_kx(nick, env)

    def _cb_p2p_enc(self, pid, env):
        env = env or {}
        try:
            nick = self._p2p_nick(pid)
            chan = str(env.get("k") or "")
            b64b = str(env.get("b") or "")
        except Exception:
            return
        if not nick or not chan or chan in ("hello", "kx", "enc"):
            return
        if not self._rate_ok(pid, "raw"):
            return
        if not self._auth_ok(nick, str(env.get("p") or "")):
            return
        rk = self._kx_keys.get(nick)
        if rk is None:
            self._kx_sent.discard(nick)
            self._kx_start(nick, pid=pid)
            return
        # MAC строго до replay и до расшифровки
        sig = str(env.get("s") or "")
        if sig and sig != packet_mac(rk, b64b, env.get("n")):
            self.post(self.app.set_conn,
                      "Пакет от «" + nick + "» повреждён или подменён — "
                      "отброшен", "warn")
            return
        if not replay_ok(self._rx_seq, "p:" + nick, env.get("n")):
            return
        self._seq_rx_save(nick, p2p=True)
        try:
            payload = json.loads(
                stream_xor(rk, base64.b64decode(b64b)).decode("utf-8"))
        except Exception:
            traceback.print_exc()
            return
        if chan == "rcpt":
            if not self._rate_ok(nick, "msg"):
                return
            self._cb_rcpt(nick, payload)
            return
        cls = ("file" if chan == "file"
               else "voice" if chan in ("voice", "video", "webrtc", "call",
                                        "live")
               else "msg")
        if not self._rate_ok(nick, cls):
            return
        h = {"msg": self._cb_msg, "voice_msg": self._cb_voice_msg,
             "call": self._cb_call, "voice": self._cb_voice,
             "video": self._cb_video, "webrtc": self._cb_webrtc,
             "prof": self._cb_prof, "file": self._cb_file,
             "addr": self._cb_addr, "live": self._cb_live}.get(chan)
        if h is not None:
            h(pid, payload)

    # ------------------------------- v3.4.0: персистентные replay-номера
    def _seq_restore(self):
        """Счётчики живут в зашифрованном peers-store: после перезапуска
        окно replay не обнуляется — старые перехваченные пакеты не проходят."""
        try:
            peers = load_store(PEERS_PATH, {})
        except Exception:
            return
        for nick, e in peers.items():
            e = e or {}
            try:
                self._rx_seq[nick] = int(e.get("rxq") or 0)
                self._rx_seq["p:" + nick] = int(e.get("rxqp") or 0)
                self._tx_seq[nick] = int(e.get("txq") or 0)
                self._tx_seq_p[nick] = int(e.get("txqp") or 0)
            except Exception:
                continue

    def _seq_tx_next(self, nick, p2p=False):
        # v3.4.3: только память; на диск — пачкой в _seq_flush (звонок больше
        # не пишет на диск 25-50 раз в секунду)
        store = self._tx_seq_p if p2p else self._tx_seq
        seq = int(store.get(nick, 0)) + 1
        store[nick] = seq
        self._seq_dirty.add((nick, "p" if p2p else "m", "t"))
        return seq

    def _seq_rx_save(self, nick, p2p=False):
        self._seq_dirty.add((nick, "p" if p2p else "m", "r"))

    def _seq_flush(self):
        """Сброс грязных replay-счётчиков на диск (одна запись на тик)."""
        if not self._seq_dirty:
            return
        try:
            peers = load_store(PEERS_PATH, {})
        except Exception:
            peers = {}
        changed = False
        for nick, tr, kind in list(self._seq_dirty):
            e = peers.get(nick) or {}
            if tr == "p":
                if kind == "r":
                    key, val = "rxqp", self._rx_seq.get("p:" + nick, 0)
                else:
                    key, val = "txqp", self._tx_seq_p.get(nick, 0)
            else:
                if kind == "r":
                    key, val = "rxq", self._rx_seq.get(nick, 0)
                else:
                    key, val = "txq", self._tx_seq.get(nick, 0)
            if int(e.get(key) or 0) != val:
                e[key] = val
                peers[nick] = e
                changed = True
        self._seq_dirty.clear()
        if changed:
            save_store(PEERS_PATH, peers)

    # ------------------------------- v3.4.0: квитанции d/r
    def send_rcpt(self, key, mid, st):
        if not mid or st not in ("d", "r"):
            return
        try:
            self.send_peer(key, "rcpt", {"id": mid, "st": st}, qos=1)
        except Exception:
            pass

    def _cb_live(self, key, payload):
        """v3.4.11: живой статус собеседника — печатает/записывает ГС/выбирает файл."""
        st = str((payload or {}).get("st") or "")
        if st in ("typing", "rec", "file"):
            self.post(self.app.on_peer_live, key, st)

    def _cb_rcpt(self, nick, payload):
        mid = str((payload or {}).get("id") or "")
        st = str((payload or {}).get("st") or "")
        if not mid or st not in ("d", "r"):
            return
        key = "mqtt:" + nick
        sess = self.sessions.get(key)
        if sess is None:
            for k2, s2 in self.sessions.items():
                if not k2.startswith("mqtt:") \
                        and self._nick_from_peers(k2) == nick:
                    sess = s2
                    key = k2
                    break
        if sess is None:
            return
        ranks = {"": 0, "p": 0, "d": 1, "r": 2, "f": 0}
        if ranks.get(sess.find_state(mid), 0) >= ranks[st]:
            return
        if sess.set_msg_state(mid, st):
            self.post(self.app.on_msg_state, key, mid, st)

    def mark_read(self, key):
        """Отметить все входящие в чате прочитанными и отправить «r»."""
        sess = self.sessions.get(key)
        if sess is None:
            return
        sess.ensure_loaded()
        changed = False
        for row in reversed(sess.messages):
            if (len(row) > 5 and row[5] and not row[1]
                    and str(row[4] or "") != "r"):
                row[4] = "r"
                changed = True
                self.send_rcpt(key, row[5], "r")
        if changed:
            hist_mark_dirty(key, sess.messages)

    # ------------------------------- v3.4.0: очередь неотправленных
    def _outbox_load(self):
        try:
            raw = read_enc_file(OUTBOX_PATH)
            data = json.loads(raw.decode("utf-8")) if raw else []
            self.outbox = [x for x in data
                           if isinstance(x, dict) and x.get("key")]
        except Exception:
            self.outbox = []

    def _outbox_save(self):
        try:
            write_enc_file(OUTBOX_PATH, json.dumps(
                self.outbox, ensure_ascii=False).encode("utf-8"))
        except Exception:
            traceback.print_exc()

    def _outbox_add(self, key, channel, payload, mid):
        self.outbox.append({"key": key, "channel": channel,
                            "payload": payload, "mid": mid,
                            "ts": time.time(), "tries": 0})
        self._outbox_save()

    def _outbox_flush(self, key=None):
        """Авто-retry: при появлении пира в сети / тике presence (45 с).
        Дубликаты невозможны: в очередь попадают только НЕотправленные."""
        if not self.outbox:
            return
        now = time.time()
        left = []
        for item in self.outbox:
            k = str(item.get("key") or "")
            mid = str(item.get("mid") or "")
            if (int(item.get("tries") or 0) > 20
                    or now - float(item.get("ts") or now) > 86400.0):
                sess = self.sessions.get(k)
                if sess is not None and sess.set_msg_state(mid, "f"):
                    self.post(self.app.on_msg_state, k, mid, "f")
                continue
            if key is not None and k != key:
                left.append(item)
                continue
            sess = self.sessions.get(k)
            if sess is None or not sess.online:
                left.append(item)
                continue
            try:
                self.send_peer(k, str(item.get("channel") or "msg"),
                               item.get("payload") or {}, qos=1)
                if sess.set_msg_state(mid, ""):
                    self.post(self.app.on_msg_state, k, mid, "")
            except Exception:
                item["tries"] = int(item.get("tries") or 0) + 1
                left.append(item)
        self.outbox = left
        self._outbox_save()

# ----------------------------------------------------------------------
# СЕТЬ: сессии
# ----------------------------------------------------------------------