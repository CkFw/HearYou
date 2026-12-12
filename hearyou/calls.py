# -*- coding: utf-8 -*-
# HEARYOU — голосовые звонки (сигналинг + звук) поверх прямого P2P и ретранслятора.
# Сигналинг: JSON-канал "call" {a: invite/accept/reject/end, id: cid}.
# Звук: JSON-канал "voice" {b: base64(PCM/zlib)} или {ka: 1} (контроль живости).
# WebRTC: JSON-канал "webrtc" {a: offer/answer/candidate, id, sdp} — сигналинг aiortc.
# Надёжность:
#   * end/reject/accept дублируются через 1 с (потеря пакета больше не вешает карточку);
#   * сторожевой поток: гудок дольше RING_TIMEOUT — «Нет ответа», в активном звонке
#     нет пакетов дольше LOST_TIMEOUT — «Связь потеряна»;
#   * keepalive шлёт СТОРОЖ (каждые 3 с), а не только микрофонный цикл: даже если
#     звук вообще не открылся (нет разрешения/нет sounddevice), звонок не рвётся;
#   * если звук не открылся — авто-повтор каждые 5 с: дал разрешение посреди звонка
#     (или поставил sounddevice) — звук подключится сам, без перезвона.


from kivy.uix.image import Image
import base64
import collections
import io
import os
import threading
import time
import traceback
import zlib
from hearyou.compat import _OPUS_OK, opuslib
from hearyou.audio import AGC, AudioError, CHUNK, DTX_PERIOD, FRAME, HighPassFilter, RATE, VAD_HOLD, VAD_RMS, VID_FPS_MQTT, VID_FPS_P2P, VID_H, VID_Q, VID_Q_MQTT, VID_W, _OPUS_BITRATE, _OPUS_BITRATE_LOW, _down2, _opus_fec_on, _opus_pack, _opus_unpack, _rms_int16, _up2, _ver_ge, get_audio, soft_clip, voice_rx_plan
from hearyou.common import CONFIG_PATH, DATA_HOME, VERSION, load_json
from hearyou.webrtc import MQTT_VID_BPS, MQTT_VID_BURST, SCREEN_FPS, SCREEN_FPS_MQTT, SCREEN_JPEG_Q, SCREEN_JPEG_Q_MQTT, SCREEN_MAX_W, SCREEN_MAX_W_MQTT, _WebRTCSession, _android_scr_release, _android_screen_grab, _android_screen_request, _screen_grab, _screen_jpeg, _screen_track_cls, _wrtc_available
RING_TIMEOUT = 45.0     # сколько секунд ждём ответа на гудок
LOST_TIMEOUT = 15.0     # тишина от пира в активном звонке => связь потеряна


class CallMixin:
    # ---------------------------------------------------------------- исходящий
    def call_peer(self, key):
        sess = self.sessions.get(key)
        if sess is None:
            return
        if self.call is not None:
            self.post(self.app.on_call_status, "Уже идёт звонок", "warn")
            return
        if key.startswith("mqtt:"):
            # звонок через ретранслятор — нужен только брокер
            if self.mqtt is None or not self.mqtt.connected:
                self.post(self.app.on_call_status,
                          "Нет связи с ретранслятором", "bad")
                return
        elif self.node is None or not self.ready:
            self.post(self.app.on_call_status, "Сеть ещё не готова", "bad")
            return
        if not sess.online:
            self.post(self.app.on_call_status,
                      "Собеседник не в сети", "bad")
            return
        cid = os.urandom(6).hex()
        wrtc_cap = _wrtc_available()
        self.call = {"key": key, "id": cid, "state": "out", "audio": None,
                     "mute": False, "started": 0.0, "stop": False,
                     "created": time.time(), "last_rx": time.time(),
                     "wrtc_cap": wrtc_cap, "wrtc_on": False,
                     "diag": {}}
        try:
            self._signal(key, {"a": "invite", "id": cid, "rate": RATE,
                               "ver": VERSION,
                               "opus": 1 if _OPUS_OK else 0,
                               "wrtc": 1 if wrtc_cap else 0})
        except Exception as e:
            self.call = None
            self.post(self.app.on_call_status,
                      "Не удалось отправить вызов: " + str(e), "bad")
            return
        self._start_watch(cid)
        self.post(self.app.on_call_outgoing, key, cid)

    # ---------------------------------------------------------------- ответы
    def _signal(self, key, payload):
        """Сигналинг с автоповтором: конец/отказ/приём не должны теряться."""
        def attempt(n):
            try:
                self.send_peer(key, "call", payload)
            except Exception:
                if n + 1 < 3:
                    t = threading.Timer(1.0, attempt, (n + 1,))
                    t.daemon = True
                    t.start()
        attempt(0)

    def accept_call(self):
        call = self.call
        if call is None or call["state"] != "in":
            return
        try:
            self._signal(call["key"], {"a": "accept", "id": call["id"],
                                       "ver": VERSION,
                                       "opus": 1 if _OPUS_OK else 0,
                                       "wrtc": 1 if _wrtc_available() else 0})
        except Exception:
            key = call["key"]
            self._cleanup_call()
            self.post(self.app.on_call_ended, key, "Ошибка соединения")
            return
        call["state"] = "active"
        call["started"] = time.time()
        call["last_rx"] = time.time()
        self._start_audio()
        self.post(self.app.on_call_active, call["key"], call["id"])

    def reject_call(self, busy=False):
        call = self.call
        if call is None:
            return
        try:
            self._signal(call["key"], {"a": "reject", "id": call["id"],
                                       "busy": bool(busy)})
        except Exception:
            pass
        key = call["key"]
        self._cleanup_call()
        self.post(self.app.on_call_ended, key, "Отклонено")

    def hangup(self):
        call = self.call
        if call is None:
            return
        try:
            self._signal(call["key"], {"a": "end", "id": call["id"]})
        except Exception:
            pass
        key = call["key"]
        self._cleanup_call()
        self.post(self.app.on_call_ended, key, "Вызов завершён")

    def toggle_mute(self):
        call = self.call
        if call is None:
            return False
        call["mute"] = not call["mute"]
        return call["mute"]

    # ---------------------------------------------------------------- сторож
    def _start_watch(self, cid):
        threading.Thread(target=self._watch_loop, args=(cid,),
                         name="hy-call-watch", daemon=True).start()

    def _watch_loop(self, cid):
        ka_t = 0.0
        while True:
            call = self.call
            if call is None or call.get("id") != cid:
                return
            st = call.get("state")
            now = time.time()
            # keepalive независимо от аудио: даже если микрофон не открылся,
            # пир должен видеть живой звонок, иначе его сторож убьёт звонок
            if st == "active" and now >= ka_t:
                ka_t = now + 3.0
                # v1.8.0: раз в 3 с снимаем метрики пути librats (только прямой
                # P2P) — в диагностике видно, где затыкается сеть
                if not call["key"].startswith("mqtt:"):
                    try:
                        ps = self.node.path_stats(call["key"])
                        if ps is not None:
                            d = call.setdefault("diag", {})
                            d["srtt_ms"] = round(ps.srtt_us / 1000.0, 1)
                            d["queued_bytes"] = ps.queued_bytes
                            d["live_expired"] = ps.live_expired
                            d["loss"] = round(ps.loss, 3)
                    except Exception:
                        pass
                try:
                    _pl = {"ka": 1}
                    _m = self.mqtt
                    if _m is not None and call["key"].startswith("mqtt:") \
                            and getattr(_m, "host", None):
                        # v3.5.10: сообщаем пиру свой брокер — после риконнектов
                        # пиры расходятся по брокерам и не слышат друг друга
                        _pl["br"] = _m.host
                    self.send_peer(call["key"], "voice", _pl, qos=0)
                except Exception:
                    pass
                # v3.4.6: звонок через ретранслятор, а вход молчит > 5 с (или
                # брокер массово душит отправку) — соединение, похоже,
                # полу-живое. Рвём его: pump переедет на следующий брокер и
                # переподпишется — вместо «Связь потеряна» через 15 с голос
                # часто оживает через ~2 с.
                if call["key"].startswith("mqtt:"):
                    try:
                        _m = self.mqtt
                        # v3.5.9: рикек только по настоящему молчанию пира.
                        # Дропы qos=0 (pub_drops) — штатное сжатие потока,
                        # когда сокет переполнен видео: рвать из-за них
                        # брокера посреди звонка нельзя (пир уезжает на
                        # другой брокер — звонок умирает).
                        if _m is not None and \
                                now - call.get("last_rx", now) > 5.0:
                            self._mqtt_rekick(call.setdefault("diag", {}))
                    except Exception:
                        pass
            if st == "out" and now - call["created"] > RING_TIMEOUT:
                try:
                    self._signal(call["key"], {"a": "end", "id": cid})
                except Exception:
                    pass
                key = call["key"]
                self._cleanup_call()
                self.post(self.app.on_call_ended, key, "Нет ответа")
                return
            if st == "in" and now - call["created"] > RING_TIMEOUT:
                try:
                    self._signal(call["key"], {"a": "reject", "id": cid})
                except Exception:
                    pass
                key = call["key"]
                self._cleanup_call()
                self.post(self.app.on_call_ended, key, "Пропущенный вызов")
                return
            if st == "active":
                # v3.5.10: релею — 20 с вместо 15: при заторе брокера кадры
                # доходят с задержкой, раньше времени звонок не убиваем
                _lost = (20.0 if str(call.get("key", "")).startswith("mqtt:")
                         else LOST_TIMEOUT)
                if now - call.get("last_rx", now) > _lost:
                    key = call["key"]
                    self._cleanup_call()
                    self.post(self.app.on_call_ended, key, "Связь потеряна")
                    return
            time.sleep(1.0)

    # ---------------------------------------------------------------- звук
    def _start_audio(self):
        call = self.call
        if call is None or call.get("audio") is not None:
            return
        try:
            audio = get_audio()
        except AudioError as e:
            self.post(self.app.on_call_status, str(e), "bad")
            threading.Thread(target=self._audio_retry_loop,
                             name="hy-audio-retry", daemon=True).start()
            return
        except Exception as e:
            self.post(self.app.on_call_status, "Аудио: " + repr(e), "bad")
            threading.Thread(target=self._audio_retry_loop,
                             name="hy-audio-retry", daemon=True).start()
            return
        call["audio"] = audio
        call.setdefault("tx_q", collections.deque())
        threading.Thread(target=self._sender_loop, args=(call,),
                         name="hy-call-tx", daemon=True).start()
        threading.Thread(target=self._mic_loop, args=(audio,),
                         name="hy-mic", daemon=True).start()

    def _audio_retry_loop(self):
        """Пока звонок жив, а звука нет — пробуем открыть аудио каждые 5 с.

        Так звонок не умирает из-за микрофона: дал разрешение посреди звонка
        или доустановил sounddevice — звук подключится сам."""
        n = 0
        while True:
            call = self.call
            if call is None or call.get("audio") is not None \
                    or call.get("stop"):
                return
            time.sleep(5.0)
            call = self.call
            if call is None or call.get("audio") is not None \
                    or call.get("stop"):
                return
            try:
                audio = get_audio()
            except Exception as e:
                n += 1
                if n % 3 == 0:   # напоминаем раз в ~15 с, не мельтим
                    self.post(self.app.on_call_status, str(e)[:160], "bad")
                continue
            call = self.call
            if call is None or call.get("audio") is not None \
                    or call.get("stop"):
                try:
                    audio.close()
                except Exception:
                    pass
                return
            call["audio"] = audio
            call.setdefault("tx_q", collections.deque())
            self.post(self.app.on_call_status, "Звук подключился", "ok")
            threading.Thread(target=self._sender_loop, args=(call,),
                             name="hy-call-tx", daemon=True).start()
            threading.Thread(target=self._mic_loop, args=(audio,),
                             name="hy-mic", daemon=True).start()
            return

    def _send_voice(self, call, kind, payload):
        """v1.8.0: отправка голоса с учётом транспорта.

        Прямой P2P: перед каждым пакетом спрашиваем librats peer_writable() —
        если очередь пира переполнена (SLOW_CONSUMER на пороге), кадр
        выбрасываем: лучше дыра в 50 мс, чем растущая очередь из
        устаревших кадров (эффект «одной секунды с опозданием»).

        Ретранслятор (MQTT): голос всегда QoS 0. QoS 1 ждёт PUBACK от брокера —
        TCP-сокет блокируется, звук отстаёт и рвётся; голосовые кадры дешевле
        выбросить, чем подтверждать. Подписка на комнату остаётся QoS 0,
        поэтому дублей и так не будет."""
        key = call["key"]
        voice = "b" in (payload or {})
        if voice and not key.startswith("mqtt:"):
            node = self.node
            if node is not None:
                try:
                    if not node.peer_writable(key):
                        d = call.setdefault("diag", {})
                        d["not_writable"] = d.get("not_writable", 0) + 1
                        return
                except Exception:
                    pass
        self.send_peer(key, "voice", payload, qos=0)

    def _tx(self, call, kind, payload):
        """Отправка голосового пакета БЕЗ блокировки микрофонного цикла.

        Сеть (особенно ретранслятор MQTT) иногда притормаживает: если слать
        прямо из цикла захвата, отправка блокирует чтение микрофона, чанки
        пропадают и слова «съедаются» (привет -> ивет). Поэтому кладём пакет
        в очередь, а отдельный поток-отправитель шлёт их неспеша.
        """
        q = call.get("tx_q")
        if q is None:
            return
        while len(q) > 10:      # 10 кадров = 500 мс: при заторе сети выбрасываем
            q.popleft()         # старые кадры сразу, не копим секунды задержки
        q.append((kind, payload))

    def _sender_loop(self, call):
        # отдельный поток: забирает пакеты из tx_q и шлёт пиру.
        # v1.8.0: меряем время отправки и сбои — попадает в hearyou_diag.txt
        d = call.setdefault("diag", {})
        while True:
            c = self.call
            if c is None or c.get("stop") or c is not call:
                return
            try:
                kind, payload = call["tx_q"].popleft()
            except (IndexError, KeyError):
                time.sleep(0.005)
                continue
            t0 = time.time()
            try:
                self._send_voice(call, kind, payload)
            except Exception:
                d["send_err"] = d.get("send_err", 0) + 1
            ms = (time.time() - t0) * 1000.0
            d["send_n"] = d.get("send_n", 0) + 1
            d["send_ms_sum"] = d.get("send_ms_sum", 0.0) + ms
            if ms > d.get("send_ms_max", 0.0):
                d["send_ms_max"] = round(ms, 1)
            if ms > 120.0:
                # v3.5.10: отправка буксует (сокет/брокер застоялся) — сигнал
                # микрофонному циклу снизить битрейт и разгрузить канал
                call["tx_slow_t"] = time.time()
                d["send_slow"] = d.get("send_slow", 0) + 1

    def _mic_loop(self, audio):
        # Такт строго 50 мс на чанк; отправка идёт через отдельный поток
        # (_sender_loop), поэтому блокировка сети не рвёт захват микрофона.
        # v2.0.0 «РЕЖИМ ТЕЛЕФОННОЙ ЛИНИИ»:
        #   HY-DTX: детектор тишины (VAD). Пока собеседник молчит — голос НЕ
        #           передаём, только пульс каждые DTX_PERIOD. Публичные брокеры
        #           перестают душить постоянный поток, паузы почти бесплатны.
        #   HY-FEC: каждый пакет несёт кадры текущего такта ("b") и копию
        #           кадров предыдущего ("p"). Потеря одного пакета подряд
        #           восстанавливается у пира БЕЗ звука-дыры.
        chunk_time = CHUNK / float(RATE)
        next_t = time.time()
        ka_t = 0.0
        fails = 0
        # v2.6.0: DSP-обработка голоса (ФВЧ + AGC + soft-clip)
        hpf = HighPassFilter()
        agc = AGC()
        while True:
            call = self.call
            if call is None or call.get("stop"):
                return
            d = call.setdefault("diag", {})
            pcm = None
            err = None
            try:
                pcm = audio.read()
                fails = 0
            except Exception as e:
                err = e
            now = time.time()
            if now > next_t + 0.06:
                d["late_ticks"] = d.get("late_ticks", 0) + 1
            n_chunks = 1
            if pcm is not None:
                chunks = [pcm]
                while len(chunks) < 4:
                    try:
                        extra = audio.try_read()
                    except Exception:
                        break
                    if extra is None:
                        break
                    chunks.append(extra)
                n_chunks = len(chunks)
                # v3.4.4: голос через публичный брокер собираем в кадры
                # ~60-80 мс — 50 пакетов/с брокер душит (потери -> «то 8 кГц,
                # то 16 кГц», обрывы). Прямой P2P и WebRTC не трогаем.
                _w0 = call.get("wrtc")
                if str(call.get("key", "")).startswith("mqtt:") and \
                        (_w0 is None or not _w0.active()):
                    # v3.5.10: канал буксует — копим кадры до 90 мс (меньше
                    # пакетов брокеру, сокет быстрее разгружается)
                    _dl = next_t + (0.09 if time.time()
                                    - call.get("tx_slow_t", 0.0) < 8.0
                                    else 0.045)
                    while len(chunks) < 4 and time.time() < _dl:
                        try:
                            extra = audio.try_read()
                        except Exception:
                            break
                        if extra is None:
                            time.sleep(0.004)
                            continue
                        chunks.append(extra)
                    n_chunks = len(chunks)
                w = call.get("wrtc")
                if not call.get("mute") and w is not None and w.active():
                    # WebRTC-транспорт: кадры уходят в Opus-энкодер aiortc
                    w.feed(b"".join(chunks))
                    d["wrtc_sent"] = d.get("wrtc_sent", 0) + 1
                    if n_chunks > d.get("batch_max", 0):
                        d["batch_max"] = n_chunks
                elif not call.get("mute"):
                    joined = b"".join(chunks)
                    # --- HY-DTX: говорим или тишина? ---
                    rms = _rms_int16(joined)
                    _floor = call.get("vad_floor", 0.0)
                    _thr = max(VAD_RMS, min(_floor * 4.0, 300.0))
                    hold = now < call.get("vad_until", 0.0)
                    if rms >= _thr or hold:
                        if not hold:
                            call["vad_until"] = now + VAD_HOLD
                        # v2.6.0: DSP ПОСЛЕ VAD-решения (до AGC шум тихий —
                        # HY-DTX работает; в пакет уходит чистый голос)
                        joined = hpf.process(joined)
                        joined = agc.process(joined)
                        joined = soft_clip(joined)
                        # --- HY-FEC: текущий такт + копия предыдущего ---
                        seq = call.setdefault("tx_seq", 0)
                        call["tx_seq"] = seq + 1
                        _low = ((bool(call.get("lowrate"))
                                 or time.time()
                                 - call.get("tx_slow_t", 0.0) < 8.0)
                                and _ver_ge(call.get("peer_ver"), "2.3"))
                        # v3.4.14 HY-OPUS: по MQTT шлём Opus (24 кбит/с), если
                        # кодек есть у нас И у пира (флаг "opus" в invite/accept);
                        # иначе прежний путь base64-PCM+zlib.
                        _opus = (call["key"].startswith("mqtt:") and _OPUS_OK
                                 and bool(call.get("peer_opus")))
                        if _opus:
                            _pcm = joined
                        else:
                            _pcm = _down2(joined) if _low else joined
                        if _opus:
                            enc = call.get("opus_enc")
                            if enc is None:
                                enc = opuslib.Encoder(RATE, 1,
                                                      opuslib.APPLICATION_VOIP)
                                call["opus_enc"] = enc
                                # v3.5.20: inband FEC внутри самого Opus
                                call["opus_fec"] = _opus_fec_on(enc)
                            enc.bitrate = (_OPUS_BITRATE_LOW if _low
                                           else _OPUS_BITRATE)
                            # v3.5.20: динамический packet_loss_perc по измеренным
                            # потерям (окно _net_adapt ~10 с, loss_pct — прокси
                            # потерь на сетевом пути); раз в 2 с, диапазон 2-30%
                            if call.get("opus_fec") and now - call.get(
                                    "fec_l_t", 0.0) > 2.0:
                                call["fec_l_t"] = now
                                try:
                                    enc.packet_loss_perc = max(2, min(
                                        30, int(round(float(
                                            call.get("diag", {})
                                            .get("loss_pct", 0.0))))))
                                except Exception:
                                    pass
                            # Opus принимает кадры 2.5-60 мс; наш такт FRAME
                            # (640 байт) = ровно 20 мс при 16 кГц.
                            _ops = []
                            _i = 0
                            while _i + FRAME <= len(_pcm):
                                _ops.append(enc.encode(_pcm[_i:_i + FRAME],
                                                       FRAME // 2))
                                _i += FRAME
                            if _i < len(_pcm):
                                _tail = _pcm[_i:] + \
                                    b"\x00" * (FRAME - (len(_pcm) - _i))
                                _ops.append(enc.encode(_tail, FRAME // 2))
                            pkt = {"s": seq, "c": 1,
                                   "b": base64.b64encode(
                                       _opus_pack(_ops)).decode("ascii")}
                            d["opus_pkts"] = d.get("opus_pkts", 0) + 1
                        elif call["key"].startswith("mqtt:"):
                            # HD Voice: сырой 16 кГц PCM (~43 КБ/с base64)
                            # душит публичный брокер — сжимаем zlib (level=1).
                            pkt = {"s": seq, "z": 1,
                                   "b": base64.b64encode(
                                       zlib.compress(_pcm, 1)).decode("ascii")}
                        else:
                            pkt = {"s": seq,
                                   "b": base64.b64encode(_pcm).decode("ascii")}
                        if _low and not _opus:
                            pkt["r"] = 8000
                        # HY-FEC только для прямого P2P: в TCP (MQTT) пакеты не
                        # теряются и идут по порядку, а копия удваивает пакет
                        # и забивает публичный брокер.
                        if not call["key"].startswith("mqtt:"):
                            prev = call.get("prev_b")
                            if prev:
                                pkt["p"] = prev
                        call["prev_b"] = pkt["b"]
                        d["sent_packets"] = d.get("sent_packets", 0) + 1
                        d["sent_chunks"] = d.get("sent_chunks", 0) + n_chunks
                        if n_chunks > d.get("batch_max", 0):
                            d["batch_max"] = n_chunks
                        self._tx(call, "voice", pkt)
                    elif now >= call.get("dtx_next", 0.0):
                        # пауза: пульс тишины вместо голосового пакета;
                        # заодно обновляем оценку шума (адаптивный VAD)
                        _nf = _floor * 0.85 + rms * 0.15 if _floor else float(rms)
                        call["vad_floor"] = min(_nf, 150.0)
                        call["dtx_next"] = now + DTX_PERIOD
                        seq = call.setdefault("tx_seq", 0)
                        call["tx_seq"] = seq + 1
                        call["prev_b"] = None   # копию молчания не шлём
                        d["dtx_pings"] = d.get("dtx_pings", 0) + 1
                        self._tx(call, "voice", {"v": 0, "s": seq})
                elif now >= ka_t:
                    # микрофон выключен (mute) — keepalive, чтобы у пира не
                    # сработал сторож «Связь потеряна»
                    ka_t = now + 1.0
                    call["prev_b"] = None
                    self._tx(call, "voice", {"ka": 1})
            elif now >= ka_t:
                # микрофон молчит/читается с ошибкой — keepalive
                ka_t = now + 1.0
                self._tx(call, "voice", {"ka": 1})
            if err is not None:
                fails += 1
                # показываем проблему один раз сразу и потом раз в ~8 секунд
                if fails == 8 or fails % 160 == 0:
                    self.post(self.app.on_call_status,
                              "Микрофон не работает: " + repr(err)[:120],
                              "bad")
            next_t += chunk_time * n_chunks
            delay = next_t - time.time()
            if delay > 0:
                time.sleep(delay)
            else:
                next_t = time.time()  # не успеваем — начинаем такт заново


    # ---------------------------------------------------------------- приём
    def _cb_call(self, pid, value):
        if not self._rate_ok(pid, "voice"):
            return
        try:
            act = str((value or {}).get("a") or "")
            cid = str((value or {}).get("id") or "")
        except Exception:
            return
        call = self.call
        if act == "invite":
            if call is not None:
                if call.get("id") == cid:
                    # v1.8.0: дубль invite уже идущего звонка — игнорируем,
                    # иначе авто-"занят" на свой же звонок обрывает его
                    return
                # занят — авто-отказ
                try:
                    self._signal(pid, {"a": "reject", "id": cid, "busy": True})
                except Exception:
                    pass
                return
            sess = self._ensure_session(pid, self._nick_from_peers(pid))
            sess.online = True
            self.call = {"key": pid, "id": cid, "state": "in", "audio": None,
                         "mute": False, "started": 0.0, "stop": False,
                         "created": time.time(), "last_rx": time.time(),
                         "wrtc_cap": _wrtc_available(), "wrtc_on": False,
                         "diag": {}}
            self.call["peer_ver"] = str((value or {}).get("ver") or "")
            self.call["peer_opus"] = bool((value or {}).get("opus"))
            self._start_watch(cid)
            self.post(self.app.on_call_incoming, pid, cid)
        elif act == "accept":
            if call and call.get("id") == cid and call.get("state") == "out":
                call["peer_ver"] = str((value or {}).get("ver") or "")
                call["peer_opus"] = bool((value or {}).get("opus"))
                call["state"] = "active"
                call["started"] = time.time()
                call["last_rx"] = time.time()
                self._start_audio()
                if call.get("wrtc_cap") and (value or {}).get("wrtc"):
                    self._wrtc_start(call, True)
                self.post(self.app.on_call_active, call["key"], cid)
        elif act == "reject":
            if call and call.get("id") == cid:
                busy = bool((value or {}).get("busy"))
                key = call["key"]
                self._cleanup_call()
                self.post(self.app.on_call_ended, key,
                          "Абонент занят" if busy else "Вызов отклонён")
        elif act == "video":
            # v2.6.7: собеседник включил/выключил свою камеру
            if call and call.get("id") == cid:
                self.post(self.app.on_peer_video,
                          bool((value or {}).get("on")))
        elif act == "end":
            # закрываем даже если id не совпал — карточка не должна виснуть
            if call and (call.get("id") == cid or call.get("key") == pid):
                key = call["key"]
                self._cleanup_call()
                self.post(self.app.on_call_ended, key, "Вызов завершён")

    def _net_adapt(self, call, seq):
        # v2.3.0: адаптивное качество — доля потерь по номерам пакетов;
        # >12% потерь и пир v2.3+ -> 8 кГц, <3% -> обратно 16 кГц
        gap = seq - call.get("adapt_seq", -1) - 1
        call["adapt_seq"] = seq
        now = time.time()
        if gap > 0:
            call["loss_n"] = call.get("loss_n", 0) + gap
        call["rx_n"] = call.get("rx_n", 0) + 1
        t0 = call.get("adapt_t")
        if t0 is None:
            call["adapt_t"] = now
            return
        if now - t0 < 10.0:
            return
        got = call.get("rx_n", 0)
        lost = call.get("loss_n", 0)
        ratio = lost / float(lost + got) if (lost + got) else 0.0
        call["loss_n"] = 0
        call["rx_n"] = 0
        call["adapt_t"] = now
        call.setdefault("diag", {})["loss_pct"] = round(ratio * 100.0, 1)
        # v3.4.4: гистерезис — 8 кГц только после 2 плохих окон подряд,
        # обратно 16 кГц только после 2 хороших; без этого оценка прыгала
        # через порог и звук метался «то 8 кГц, то 16 кГц»
        low = bool(call.get("lowrate"))
        if low:
            call["adapt_good"] = (call.get("adapt_good", 0) + 1
                                  if ratio < 0.03 else 0)
            if call["adapt_good"] >= 2:
                call["lowrate"] = False
                call["adapt_good"] = 0
                self.post(self.app.on_call_status,
                          "Сеть ок: обратно 16 кГц", "ok")
        elif ratio > 0.12 and _ver_ge(call.get("peer_ver"), "2.3"):
            call["adapt_bad"] = call.get("adapt_bad", 0) + 1
            if call["adapt_bad"] >= 2:
                call["lowrate"] = True
                call["adapt_bad"] = 0
                self.post(self.app.on_call_status,
                          "Сеть слабая: 8 кГц для стабильности", "warn")
        else:
            call["adapt_bad"] = 0

    def _call_pid_match(self, pid):
        """Совпадает ли отправитель пакета с текущим звонком (P2P id или mqtt:ник)."""
        call = self.call
        if call is None:
            return False
        c_key = str(call.get("key", ""))
        if c_key == pid:
            return True
        if c_key.startswith("mqtt:"):
            return c_key[5:] == self._nick_from_peers(pid)
        if str(pid).startswith("mqtt:"):
            return str(pid)[5:] == self._nick_from_peers(c_key)
        return False

    def _mqtt_follow_peer(self, call, br):
        # v3.5.10: «следование за пиром» — пиры расходятся по разным брокерам
        # после риконнектов. Если пир стабильно (> 4 с, 3+ пакетов) рапортует
        # брокер, отличный от нашего, — переезжаем к нему, иначе звонок глохнет
        # у обоих («Связь потеряна», лечится только перезаходом).
        if not br or self.mqtt is None:
            return
        m = self.mqtt
        if getattr(m, "host", None) == br:
            return
        now = time.time()
        if call.get("peer_br") != br:
            call["peer_br"] = br
            call["peer_br_t"] = now
            call["peer_br_n"] = 1
            return
        call["peer_br_n"] = call.get("peer_br_n", 0) + 1
        if call["peer_br_n"] < 3 or now - call.get("peer_br_t", now) < 4.0:
            return
        call.setdefault("diag", {})["peer_br"] = br
        if now - getattr(self, "_mqtt_br_switch_t", 0.0) < 15.0:
            return
        self._mqtt_br_switch_t = now
        d = call.setdefault("diag", {})
        d["br_switch"] = d.get("br_switch", 0) + 1
        try:
            m.prefer_broker(br)
        except Exception:
            pass

    def _cb_voice(self, pid, value):
        if not self._rate_ok(pid, "voice"):
            return
        call = self.call
        if call is None or not self._call_pid_match(pid):
            return
        # любой пакет от пира (в т.ч. keepalive и пульс тишины HY-DTX) —
        # признак живого звонка
        call["last_rx"] = time.time()
        if call["key"].startswith("mqtt:"):
            self._mqtt_follow_peer(call, (value or {}).get("br"))
        if call.get("wrtc_on") and (value or {}).get("b"):
            # WebRTC уже несёт голос — старые PCM-дубли подавляем,
            # keepalive/DTX-пульсы продолжают обновлять last_rx
            return
        if call["state"] != "active":
            return
        audio = call.get("audio")
        if audio is None:
            return
        # v2.0.0: порядок кадров, FEC-восстановление и дедупликацию QoS1
        # считает чистая функция voice_rx_plan (проверяется тестами)
        rate8 = (value or {}).get("r") == 8000   # v2.3.0: адаптивное 8 кГц
        new_seq, blobs = voice_rx_plan(call.get("rx_seq", -1), value)
        call["rx_seq"] = new_seq
        self._net_adapt(call, new_seq)
        if not blobs:
            return
        if (value or {}).get("c") == 1:
            # v3.4.14 HY-OPUS: раскодируем Opus-склейку в PCM перед проигрыванием
            if not _OPUS_OK:
                return
            dec = call.get("opus_dec")
            if dec is None:
                dec = opuslib.Decoder(RATE, 1)
                call["opus_dec"] = dec
            _nb = []
            for bl in blobs:
                try:
                    _pcm = b"".join(dec.decode(op, FRAME // 2)
                                    for op in _opus_unpack(bl))
                except Exception:
                    continue
                if _pcm:
                    _nb.append(_pcm)
            blobs = _nb
            if not blobs:
                return
        try:
            if len(blobs) > 1:
                # HY-FEC: пакет потерялся, но его кадры приехали копией в
                # следующем пакете — дыры в звуке НЕ БУДЕТ
                d = call.setdefault("diag", {})
                d["fec_recovered"] = d.get("fec_recovered", 0) + 1
            for bl in blobs:
                if bl:
                    if rate8:
                        bl = _up2(bl)
                    audio.play(bl)   # bl — уже сырой PCM int16 (HD Voice)
        except Exception:
            pass

    # ------------------------------------------------------------- v2.4.0 видео
    def _vid_relay_allowed(self):
        """v2.6.3: видео через MQTT-реле разрешено только явной настройкой."""
        try:
            return bool(load_json(CONFIG_PATH, {}).get("vid_relay"))
        except Exception:
            return False

    def toggle_camera(self):
        """Вкл/выкл вебку в активном звонке. True — камера запущена."""
        call = self.call
        if call is None or call.get("state") != "active":
            return False
        if str(call.get("key", "")).startswith("mqtt:") \
                and not self._vid_relay_allowed():
            self.post(self.app.on_call_status,
                      "Видео через реле выключено — включи в настройках связи",
                      "warn")
            return False
        if str(call.get("key", "")).startswith("mqtt:"):
            self.post(self.app.on_call_status,
                      "Реле-видео: 5 кадров/с — на свой риск", "warn")
        th = call.get("cam_thread")
        if th is not None and th.is_alive():
            self._stop_camera()
            try:   # v2.6.7: сообщить собеседнику, что камера выключена
                self._signal(call["key"], {"a": "video",
                                           "id": call.get("id"), "on": 0})
            except Exception:
                pass
            return False
        call["cam_stop"] = False
        th = threading.Thread(target=self._cam_loop, args=(call,),
                              name="hy-cam", daemon=True)
        call["cam_thread"] = th
        th.start()
        try:   # v2.6.7: сообщить собеседнику, что камера включена
            self._signal(call["key"], {"a": "video",
                                       "id": call.get("id"), "on": 1})
        except Exception:
            pass
        return True

    def _stop_camera(self):
        call = self.call
        if call is not None:
            call["cam_stop"] = True
        self.post(self.app.on_video_state, False)

    def toggle_screen(self):
        """v3.5.4/v3.5.8: вкл/выкл демонстрацию экрана в активном звонке.

        WebRTC (обе стороны с aiortc) — замена трека без ренеготиации.
        Иначе (релей, телефон) — JPEG-кадры каналом video, как у камеры
        (Android — MediaProjection, ПК — ImageGrab). True — транслируется.
        """
        call = self.call
        if call is None:
            return False
        w = call.get("wrtc")
        if call.get("scr_on"):
            call["scr_on"] = False
            if w is not None:
                try:
                    w.set_screen_track(None)
                except Exception:
                    pass
            return False
        if call.get("scr_tx") is not None:
            call["scr_on"] = False
            return False
        try:
            from kivy.utils import platform as _plat
        except Exception:
            _plat = ""
        if _plat == "android":
            return self._scr_android_start(call)
        if w is not None and w.active() \
                and getattr(w, "vid_sender", None) is not None:
            try:
                trk = _screen_track_cls()(call, self)
            except Exception:
                self.post(self.app.on_call_status,
                          "Экран: aiortc недоступен", "bad")
                return False
            call["scr_on"] = True
            try:
                w.set_screen_track(trk)
            except Exception:
                call["scr_on"] = False
                return False
            return True
        return self._scr_relay_start(call)

    def _scr_android_start(self, call):
        """v3.5.8: демо экрана с телефона: диалог MediaProjection,
        затем JPEG-кадры каналом video (как у камеры)."""
        if call.get("scr_tx") is not None:
            return True
        st = {"ready": threading.Event(), "err": None}
        call["scr_android"] = st
        try:
            _android_screen_request(st)
        except Exception:
            traceback.print_exc()
            st["err"] = "Экран: не удалось запустить трансляцию"
            st["ready"].set()
        th = threading.Thread(target=self._scr_tx_loop,
                              args=(call, st, _android_screen_grab),
                              name="hy-scr-tx", daemon=True)
        call["scr_tx"] = th
        th.start()
        return True

    def _scr_relay_start(self, call):
        """v3.5.8: демо экрана на ПК без WebRTC — JPEG каналом video."""
        if call.get("scr_tx") is not None:
            return True
        st = {"ready": threading.Event(), "err": None}
        st["ready"].set()
        th = threading.Thread(target=self._scr_tx_loop,
                              args=(call, st, _screen_grab),
                              name="hy-scr-tx", daemon=True)
        call["scr_tx"] = th
        th.start()
        return True

    def _scr_tx_loop(self, call, st, grab):
        """v3.5.8: отправка кадров демки каналом video (релей/P2P)."""
        st["ready"].wait(120)
        try:
            if st.get("err"):
                self.post(self.app.on_call_status, st["err"], "bad")
                return
            call["scr_on"] = True
            self.post(self.app.on_screen_state, True)
            mqtt = str(call.get("key", "")).startswith("mqtt:")
            interval = 1.0 / (SCREEN_FPS_MQTT if mqtt else SCREEN_FPS)
            max_w = SCREEN_MAX_W_MQTT if mqtt else SCREEN_MAX_W
            q = SCREEN_JPEG_Q_MQTT if mqtt else SCREEN_JPEG_Q
            seq = 0
            t0 = 0.0
            while (call is self.call and not call.get("stop")
                   and call.get("scr_on")):
                if time.time() - t0 < interval:
                    time.sleep(0.01)
                    continue
                t0 = time.time()
                try:
                    img = grab()
                except Exception:
                    img = None
                if img is None:
                    # v3.5.42: молча продолжать нельзя — у получателя «демка не
                    # показывается», а у отправителя даже статуса нет. На ПК это
                    # почти всегда отсутствие Pillow (ImageGrab недоступен).
                    d = call.setdefault("diag", {})
                    d["scr_grab_none"] = d.get("scr_grab_none", 0) + 1
                    if d["scr_grab_none"] == 10:
                        self.post(self.app.on_call_status,
                                  "Экран: кадры не захватываются "
                                  "(на ПК нужен пакет Pillow)", "warn")
                    continue
                jpeg = _screen_jpeg(img, max_w=max_w, quality=q)
                if not jpeg:
                    continue
                seq += 1
                self._send_video(call, seq, jpeg, mqtt)
        finally:
            call["scr_tx"] = None
            if grab is _android_screen_grab:
                _android_scr_release()
            if call is self.call and not call.get("stop") \
                    and not st.get("err"):
                self.post(self.app.on_screen_state, False)

    def _cam_loop(self, call):
        try:
            from kivy.utils import platform as _plat
        except Exception:
            _plat = ""
        try:
            if _plat == "android":
                self._cam_loop_android(call)
            else:
                self._cam_loop_cv2(call)
        finally:
            call["cam_on"] = False
            self.post(self.app.on_video_state, False)

    def _send_video(self, call, seq, jpeg, mqtt):
        if mqtt and not self._vid_relay_allowed():
            d = call.setdefault("diag", {})
            d["vid_tx_blocked"] = d.get("vid_tx_blocked", 0) + 1
            if d["vid_tx_blocked"] == 1:
                self.post(self.app.on_call_status,
                          "Видео не уходит: включи «Видео через ретранслятор» "
                          "в настройках", "warn")
            return
        if mqtt:
            # v3.5.9: токен-бакет исходящего видео по релею (общий для
            # камеры и демки). Без бюджета камера+демка выдавали до
            # 300-500 КБ/с, доели аплинк телефона до частичной записи в
            # сокет — поток MQTT портился и брокер рвал соединение
            # («работало 5 с и зависло»). Кадры сверх бюджета честно
            # выбрасываются, голосу и keepalive остаётся место в канале.
            tb = self._vid_tb
            now = time.monotonic()
            tb[0] = min(MQTT_VID_BURST, tb[0] + (now - tb[1]) * MQTT_VID_BPS)
            tb[1] = now
            need = len(jpeg) * 4 // 3 + 128
            if tb[0] < need:
                d = call.setdefault("diag", {})
                d["vid_tx_skipped"] = d.get("vid_tx_skipped", 0) + 1
                return
            tb[0] -= need
        if not mqtt:
            node = self.node
            if node is not None:
                try:
                    if not node.peer_writable(call["key"]):
                        return
                except Exception:
                    pass
        try:
            self.send_peer(call["key"], "video",
                           {"s": seq,
                            "b": base64.b64encode(jpeg).decode("ascii")},
                           qos=0)
        except Exception:
            d = call.setdefault("diag", {})
            d["vid_send_err"] = d.get("vid_send_err", 0) + 1

    def _cam_loop_cv2(self, call):
        try:
            import cv2
        except Exception:
            self.post(self.app.on_call_status,
                      "Нет OpenCV: pip install opencv-python", "bad")
            return
        cap = None
        try:
            for idx in (0, 1, -1):
                for be_name, be in (
                        ("DSHOW", getattr(cv2, "CAP_DSHOW", 700)),
                        ("MSMF", getattr(cv2, "CAP_MSMF", 1400)),
                        ("ANY", getattr(cv2, "CAP_ANY", 0))):
                    try:
                        cap = cv2.VideoCapture(idx, be)
                        opened = cap.isOpened()
                        got = opened and cap.read()[0]
                        print("[CAM] idx=%d %s: open=%s frame=%s"
                              % (idx, be_name, opened, got))
                        if got:
                            break
                        cap.release()
                        cap = None
                    except Exception as e:
                        print("[CAM] idx=%d %s: исключение %r"
                              % (idx, be_name, e))
                        cap = None
                if cap is not None:
                    break
            if cap is None:
                print("[CAM] НЕ УДАЛОСЬ ОТКРЫТЬ НИ ОДНУ КОМБИНАЦИЮ.")
                print("[CAM] 1) Параметры Windows > Конфиденциальность > Камера > доступ для классических приложений")
                print("[CAM] 2) закрой приложения с камерой (Zoom/Discord/браузер)")
                print("[CAM] 3) пришли мне все строки [CAM] из консоли")
                try:
                    backs = cv2.videoio_registry.getCameraBackends()
                    print("[CAM] бэкенды камеры в сборке OpenCV: %s"
                          % [str(b) for b in backs])
                except Exception as _e:
                    print("[CAM] registry недоступен: %r" % _e)
                try:
                    info = cv2.getBuildInformation()
                    for ln in info.splitlines():
                        s = ln.strip()
                        if s.startswith("Video I/O:") or "FFMPEG" in s:
                            print("[CAM] сборка:", s)
                except Exception:
                    pass
                self.post(self.app.on_call_status,
                          "Камера не открылась (занята или нет доступа)",
                          "bad")
                return
            mqtt = str(call.get("key", "")).startswith("mqtt:")
            interval = 1.0 / (VID_FPS_MQTT if mqtt else VID_FPS_P2P)
            q = VID_Q_MQTT if mqtt else VID_Q
            seq = 0
            t0 = 0.0
            while (call is self.call and not call.get("stop")
                   and not call.get("cam_stop")):
                if time.time() - t0 < interval or call.get("scr_on"):
                    time.sleep(0.01)
                    continue
                t0 = time.time()
                ok, frame = cap.read()
                if not ok:
                    time.sleep(0.05)
                    continue
                try:
                    frame = cv2.resize(frame, (VID_W, VID_H))
                    ok2, enc = cv2.imencode(
                        ".jpg", frame, [int(cv2.IMWRITE_JPEG_QUALITY), q])
                    if ok2:
                        seq += 1
                        self._send_video(call, seq, enc.tobytes(), mqtt)
                except Exception:
                    time.sleep(0.05)
        except Exception:
            d = call.setdefault("diag", {})
            d["cam_err"] = d.get("cam_err", 0) + 1
        finally:
            try:
                if cap is not None:
                    cap.release()
            except Exception:
                pass

    def _cam_loop_android(self, call):
        """Захват камеры Android (pyjnius, Camera1): NV21 -> JPEG -> канал video."""
        cam = None
        try:
            from jnius import autoclass, PythonJavaClass, java_method

            class _PrevCb(PythonJavaClass):
                __javainterfaces__ = ["android/hardware/Camera$PreviewCallback"]
                __javacontext__ = "app"

                def __init__(self):
                    super(_PrevCb, self).__init__()
                    self.frames = collections.deque(maxlen=2)

                @java_method("([BLandroid/hardware/Camera;)V")
                def onPreviewFrame(self, data, camera):
                    self.frames.append(data)

            Camera = autoclass("android.hardware.Camera")
            CameraInfo = autoclass("android.hardware.Camera$CameraInfo")
            ImageFormat = autoclass("android.graphics.ImageFormat")
            YuvImage = autoclass("android.graphics.YuvImage")
            Rect = autoclass("android.graphics.Rect")
            SurfaceTexture = autoclass("android.graphics.SurfaceTexture")
            Baos = autoclass("java.io.ByteArrayOutputStream")
            PILImage = None
            try:
                import PIL.Image as PILImage
            except Exception:
                pass
            cam_id = 0
            front = False
            # v3.5.46: orientation выбранной камеры — на его основе считаем поворот.
            # Жёсткий ROTATE_270 давал «верх тормашкой» на устройствах, где у
            # фронталки orientation = 270 (требуется ROTATE_90).
            orient = 90
            try:
                n = Camera.getNumberOfCameras()
                for i in range(n):
                    info = CameraInfo()
                    Camera.getCameraInfo(i, info)
                    if info.facing == CameraInfo.CAMERA_FACING_FRONT:
                        cam_id = i
                        front = True
                        try:
                            orient = int(info.orientation)
                        except Exception:
                            pass
                        break
            except Exception:
                pass
            best = None
            try:
                pc = Camera.open(cam_id)
                try:
                    for s in pc.getParameters().getSupportedPreviewSizes():
                        w, h = s.width, s.height
                        if best is None or abs(w * h - VID_W * VID_H) < \
                                abs(best[0] * best[1] - VID_W * VID_H):
                            best = (w, h)
                finally:
                    pc.release()
            except Exception:
                pass
            buf_sz = (best[0] * best[1] * 3 // 2) if best \
                else (VID_W * VID_H * 3 // 2)
            cb = _PrevCb()

            # v3.5.48: SurfaceTexture создаём ОДИН раз и держим ссылку до конца
            # захвата. Раньше он создавался inline внутри setPreviewTexture —
            # pyjnius-обёртку прибирал GC, java-объект финализировался, BufferQueue
            # «abandoned» — и камера замолкала через 1-3 с (классический баг
            # «keep a reference to your SurfaceTexture» по гайдам).
            stex = None
            try:
                stex = SurfaceTexture(0)
            except Exception:
                stex = None

            # v3.5.44: открытие/настройка камеры вынесена в функцию — её же использует
            # сторожевой таймер при зависании превью (повторное открытие).
            def _open_cam():
                c = Camera.open(cam_id)
                pr = c.getParameters()
                if best:
                    pr.setPreviewSize(best[0], best[1])
                try:
                    pr.setPreviewFormat(ImageFormat.NV21)
                except Exception:
                    pass
                c.setParameters(pr)
                try:
                    if stex is not None:
                        c.setPreviewTexture(stex)
                except Exception:
                    pass
                c.setPreviewCallbackWithBuffer(cb)
                # v3.5.44: НЕСКОЛЬКО буферов в пуле камеры. С одним буфером прошивка
                # на части телефонов после первых кадров перестаёт вызывать callback
                # (буфер всё время «занят») — отсюда зависание через ~3 секунды.
                for _ in range(3):
                    c.addCallbackBuffer(bytearray(buf_sz))
                c.startPreview()
                return c

            cam = _open_cam()
            mqtt = str(call.get("key", "")).startswith("mqtt:")
            interval = 1.0 / (VID_FPS_MQTT if mqtt else VID_FPS_P2P)
            q = VID_Q_MQTT if mqtt else VID_Q
            seq = 0
            t0 = 0.0
            # v3.5.44: сторожевой таймер — если кадры прекратились дольше чем на 4 с,
            # перезапускаем превью (а при повторном сбое — переоткрываем камеру).
            last_frame = time.time()
            restarts = 0
            while (call is self.call and not call.get("stop")
                   and not call.get("cam_stop")):
                if time.time() - t0 < interval or not cb.frames \
                        or call.get("scr_on"):
                    if cb.frames:
                        last_frame = time.time()
                    elif time.time() - last_frame > 4.0:
                        last_frame = time.time()
                        restarts += 1
                        okr = False
                        try:
                            cam.stopPreview()
                        except Exception:
                            pass
                        try:
                            cam.setPreviewCallbackWithBuffer(cb)
                            for _ in range(3):
                                cam.addCallbackBuffer(bytearray(buf_sz))
                            cam.startPreview()
                            okr = True
                        except Exception:
                            okr = False
                        if not okr:
                            # мягкий перезапуск не помог — переоткрываем камеру целиком
                            try:
                                cam.release()
                            except Exception:
                                pass
                            for _try in range(3):
                                try:
                                    cam = _open_cam()
                                    okr = True
                                    break
                                except Exception:
                                    time.sleep(0.5)
                            if not okr:
                                self.post(self.app.on_call_status,
                                          "Камера Android перестала отвечать", "bad")
                                break
                        if restarts <= 2:
                            self.post(self.app.on_call_status,
                                      "Камера подвисла — перезапущена автоматически",
                                      "ok")
                    time.sleep(0.01)
                    continue
                t0 = time.time()
                last_frame = time.time()
                data = cb.frames.popleft()
                try:
                    cam.addCallbackBuffer(data)
                except Exception:
                    pass
                if not best:
                    continue
                w, h = best
                try:
                    yuv = YuvImage(data, ImageFormat.NV21, w, h, None)
                    baos = Baos()
                    yuv.compressToJpeg(Rect(0, 0, w, h), q, baos)
                    jpeg = bytes(baos.toByteArray())
                    if len(jpeg) < 100:
                        continue
                    if PILImage is not None:
                        try:
                            im = PILImage.open(io.BytesIO(jpeg))
                            # v3.5.46: поворот по orientation камеры (90->270 CW,
                            # 180->180, 270->90 CW), а не жёсткий ROTATE_270.
                            _ro = orient % 360
                            if _ro == 180:
                                im = im.transpose(PILImage.ROTATE_180)
                            elif _ro == 270:
                                im = im.transpose(PILImage.ROTATE_90)
                            elif _ro != 0:
                                im = im.transpose(PILImage.ROTATE_270)
                            if front:
                                im = im.transpose(PILImage.FLIP_LEFT_RIGHT)
                            ob = io.BytesIO()
                            im.save(ob, "JPEG", quality=q)
                            jpeg = ob.getvalue()
                        except Exception:
                            pass
                    seq += 1
                    self._send_video(call, seq, jpeg, mqtt)
                except Exception:
                    time.sleep(0.05)
        except Exception:
            self.post(self.app.on_call_status,
                      "Камера Android не открылась (нет доступа?)", "bad")
            d = call.setdefault("diag", {})
            d["cam_err"] = d.get("cam_err", 0) + 1
        finally:
            try:
                if cam is not None:
                    cam.stopPreview()
                    cam.release()
            except Exception:
                pass

    def _cb_video(self, pid, value):
        if not self._rate_ok(pid, "voice"):
            return
        if not self._call_pid_match(pid):
            return
        call = self.call
        if call is None or call.get("state") != "active":
            return
        b = str((value or {}).get("b") or "")
        if not b:
            return
        try:
            jpeg = base64.b64decode(b)
        except Exception:
            return
        if not jpeg:
            return
        call["last_rx"] = time.time()
        d = call.setdefault("diag", {})
        d["vid_rx"] = d.get("vid_rx", 0) + 1
        if d["vid_rx"] == 1:
            print("[VID] первый кадр от собеседника: %d байт" % len(jpeg))
            self.post(self.app.on_call_status,
                      "Собеседник включил видео", "ok")
        elif d["vid_rx"] % 100 == 0:
            print("[VID] принято кадров: %d" % d["vid_rx"])
        # v3.5.4: пока идёт демонстрация экрана, кадры камеры не мигают поверх
        if time.time() - call.get("scr_rx", 0.0) < 1.5:
            return
        self.post(self.app.on_video_frame, jpeg)


    # ---------------------------------------------------------------- WebRTC
    def _signal_wrtc(self, call, payload):
        """Сигналинг WebRTC по каналу "webrtc" с автоповтором (как _signal)."""
        def attempt(n):
            c = self.call
            if c is None or c.get("id") != call.get("id"):
                return
            try:
                self.send_peer(c["key"], "webrtc", payload, qos=1)
            except Exception:
                if n + 1 < 3:
                    t = threading.Timer(1.0, attempt, (n + 1,))
                    t.daemon = True
                    t.start()
        attempt(0)

    def _wrtc_start(self, call, initiator):
        """Создать RTCPeerConnection; при неудаче звонок продолжается по PCM."""
        if call.get("wrtc") is not None or not _wrtc_available():
            return
        try:
            w = _WebRTCSession(self, call, initiator)
            call["wrtc"] = w
            call.setdefault("diag", {})["wrtc"] = "starting"
            if initiator:
                w.connect()
        except Exception as e:
            call["wrtc"] = None
            call.setdefault("diag", {})["wrtc_err"] = repr(e)[:80]

    def _cb_webrtc(self, pid, value):
        if not self._rate_ok(pid, "voice"):
            return
        call = self.call
        if call is None:
            return
        c_key = str(call.get("key", ""))
        if c_key != pid:
            # мягкая проверка ключа (P2P <-> MQTT-релей), как в _cb_voice
            if c_key.startswith("mqtt:"):
                if c_key[5:] != self._nick_from_peers(pid):
                    return
            elif str(pid).startswith("mqtt:"):
                if str(pid)[5:] != self._nick_from_peers(c_key):
                    return
            else:
                return
        value = value or {}
        call["last_rx"] = time.time()
        a = str(value.get("a") or "")
        if a == "offer":
            if call.get("wrtc") is None:
                self._wrtc_start(call, False)
            w = call.get("wrtc")
            if w is not None:
                w.accept_offer(str(value.get("sdp") or ""))
        elif a == "answer":
            w = call.get("wrtc")
            if w is not None:
                w.accept_answer(str(value.get("sdp") or ""))
        elif a == "candidate":
            w = call.get("wrtc")
            if w is not None:
                w.add_candidate(str(value.get("candidate") or ""))

    # ---------------------------------------------------------------- очистка
    def _write_diag(self, call):
        """v1.8.0: по окончании звонка дописываем счётчики в ~/hearyou_diag.txt.

        По этому файлу видно, ГДЕ рвётся голос: неуспевающие такты (late_ticks),
        переполненный пир (not_writable), сбои отправки (send_err/send_ms_max),
        дыры воспроизведения (underruns/max_gap_ms) и метрики сети (srtt/loss)."""
        try:
            d = call.get("diag") or {}
            if str(call.get("key", "")).startswith("mqtt:"):
                # v3.5.11: видно, на каком брокере была основная линия и
                # сколько тени-слушателей было подключено
                _m = getattr(self, "mqtt", None)
                d["broker"] = (str(getattr(_m, "host", None)) + " / тени:"
                               + str(_m.shadow_count() if _m else 0))
                # v3.5.20: на каком брокере голосовая линия (или "нет")
                _mv = getattr(self, "mqtt_voice", None)
                d["voice_br"] = (str(getattr(_mv, "host", None))
                                 if _mv is not None and _mv.connected
                                 else "нет")
            lines = ["=== звонок " + time.strftime("%Y-%m-%d %H:%M:%S") + " ===",
                     "версия: " + VERSION,
                     "транспорт: " + ("ретранслятор"
                                      if str(call.get("key", "")).startswith("mqtt:")
                                      else "прямой P2P")]
            for k in sorted(d):
                v = d[k]
                if k == "send_ms_sum" and d.get("send_n"):
                    v = "%s (avg %.1f ms)" % (round(v, 1), v / d["send_n"])
                lines.append("  %s: %s" % (k, v))
            ad = getattr(call.get("audio"), "diag", None)
            if ad:
                lines.append("  -- аудио --")
                for k in sorted(ad):
                    lines.append("  %s: %s" % (k, ad[k]))
            dp_ = os.path.join(DATA_HOME, "hearyou_diag.txt")
            try:
                # v3.4.5: ротация — диагностический файл больше не растёт вечно
                if os.path.getsize(dp_) > 262144:
                    with open(dp_, "rb") as f:
                        f.seek(-131072, 2)
                        tail = f.read()
                    tmp = dp_ + ".tmp"
                    with open(tmp, "wb") as f:
                        f.write("... старая половина обрезана ...\n"
                                .encode("utf-8") + tail)
                    os.replace(tmp, dp_)
            except OSError:
                pass
            with open(dp_, "a", encoding="utf-8") as f:
                f.write("\n".join(lines) + "\n")
        except Exception:
            pass

    def _cleanup_call(self):
        call = self.call
        self.call = None
        if call is not None:
            call["stop"] = True
            self._stop_camera()
            w = call.get("wrtc")
            if w is not None:
                try:
                    w.close()
                except Exception:
                    pass
            self._write_diag(call)
            audio = call.get("audio")
            if audio is not None:
                try:
                    audio.close()
                except Exception:
                    pass

    def on_call_peer_gone(self, pid):
        call = self.call
        if call is not None and call.get("key") == pid:
            self._cleanup_call()
            self.post(self.app.on_call_ended, pid, "Соединение потеряно")

# ----------------------------------------------------------------------
# СЕТЬ: сборка Backend
# ----------------------------------------------------------------------