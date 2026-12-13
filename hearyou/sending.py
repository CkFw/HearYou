# -*- coding: utf-8 -*-
# HEARYOU — отправка сообщений (напрямую или через ретранслятор) и удаление чатов.


import base64
import hashlib
import json
import os
import threading
import time
import traceback
import zlib
from hearyou.audio import vm_marker, vm_save_wav
from hearyou.common import FILE_ACK_EVERY, FILE_AUTO_RETRY, FILE_CHUNK, FILE_CHUNK_TRIES, FILE_DEAD_T, FILE_DIR, FILE_MAX, FILE_OFFER_TIMEOUT, FILE_PACE_MQTT, FILE_PACE_P2P, FILE_RETRY_PAUSE, FILE_RX_IDLE_T, FILE_SENT_PATH, FILE_WIN_MAX, FILE_WIN_MIN, FILE_WIN_STALL, FILE_WIN_START, MSG_FAIL_TIMEOUT, PEERS_PATH, VM_RATE, VM_RELAY_LIMIT, ensure_file_dir, file_fid, file_final_path, file_marker, human_size, load_json, load_store, open_sealed, save_json, save_store, seal_bytes
from hearyou.history import delete_history_entry
class MessagingMixin:
    def _live_send(self, key, st):
        """v3.4.11: пульс живого статуса — best-effort qos 0, без очередей и ретраев."""
        try:
            self.send_peer(key, "live", {"st": str(st)}, qos=0)
        except Exception:
            pass

    def send_text(self, key, text):
        sess = self.sessions.get(key)
        if sess is None:
            return
        text = (text or "").strip()
        if not text:
            return
        mid = os.urandom(8).hex()
        payload = {"id": mid, "text": text, "ts": time.time()}
        if not sess.online:
            # v3.4.0: store-and-forward — в очередь, отправим при появлении пира
            self._outbox_add(key, "msg", payload, mid)
            sess.add_local(text, True, ts=payload["ts"], st="p", mid=mid)
            self.post(self.app.on_new_msg, key, text, True, payload["ts"])
            self.post(self.app.set_conn,
                      "Собеседник не в сети — сообщение в очереди", "warn")
            return
        try:
            self.send_peer(key, "msg", payload, qos=1)
            # v3.5.3: мультипуть — дублируем текст в ретранслятор (best-effort)
            self._mirror_msg_via_relay(key, payload)
            if key.startswith("mqtt:"):
                sess.last_mode = "relay"
                self.last_send_mode = "relay"
            else:
                sess.last_mode = "p2p"
                self.last_send_mode = "p2p"
            sess.add_local(text, True, ts=payload["ts"], mid=mid)
            # v3.5.23: следим за доставкой — нет квитанции за
            # MSG_FAIL_TIMEOUT секунд, значит сообщение не дошло
            with self._dwait_lock:
                self._dwait[mid] = [key, time.time()]
            self.post(self.app.on_new_msg, key, text, True, payload["ts"])
        except Exception:
            traceback.print_exc()
            self._outbox_add(key, "msg", payload, mid)
            sess.add_local(text, True, ts=payload["ts"], st="p", mid=mid)
            self.post(self.app.on_new_msg, key, text, True, payload["ts"])
            self.post(self.app.set_conn,
                      "Не отправлено — сообщение в очереди", "warn")

    def _dwait_loop(self):
        """v3.5.23: контроль доставки текстовых сообщений.

        Если сообщение ушло пиру «online», но квитанция «d» не пришла за
        MSG_FAIL_TIMEOUT секунд — пир на самом деле недоступен (зависший
        presence, разрыв). Помечаем сообщение статусом «f»: пузырь в чате
        становится красным с пометкой «! не доставлено». Квитанция «d»,
        пришедшая позже, возвращает пузырю обычный цвет (ранг «d» выше
        ранга «f» в _cb_rcpt)."""
        while not self.stopped:
            time.sleep(2.0)
            if self.stopped:
                return
            now = time.time()
            drop = []
            failed = []
            with self._dwait_lock:
                for mid, ent in list(self._dwait.items()):
                    st = ""
                    try:
                        sess = self.sessions.get(ent[0])
                        if sess is not None:
                            st = sess.find_state(mid)
                    except Exception:
                        st = ""
                    if st:
                        # статус уже изменён (очередь/квитанция/сбой)
                        drop.append(mid)
                    elif now - ent[1] > MSG_FAIL_TIMEOUT:
                        failed.append((ent[0], mid))
                        drop.append(mid)
                for mid in drop:
                    self._dwait.pop(mid, None)
            for key, mid in failed:
                try:
                    sess = self.sessions.get(key)
                    if sess is not None and sess.set_msg_state(mid, "f"):
                        self.post(self.app.on_msg_state, key, mid, "f")
                except Exception:
                    pass

    def send_voice_msg(self, key, pcm, dur):
        """v2.7.0: отправка голосового сообщения (8 кГц моно int16)."""
        sess = self.sessions.get(key)
        if sess is None:
            return False
        if not sess.online:
            ts0 = time.time()
            vpay = {"id": os.urandom(8).hex(), "ts": ts0,
                    "dur": round(float(dur), 1), "rate": VM_RATE, "z": 1,
                    "b": base64.b64encode(zlib.compress(pcm, 6)).decode("ascii")}
            self._outbox_add(key, "voice_msg", vpay, vpay["id"])
            vm_save_wav(pcm, ts0)
            marker0 = vm_marker(dur)
            sess.add_local(marker0, True, ts=ts0, st="p", mid=vpay["id"])
            self.post(self.app.on_new_msg, key, marker0, True, ts0)
            self.post(self.app.set_conn,
                      "Собеседник не в сети — ГС в очереди", "warn")
            return True
        if not pcm:
            return False
        ts = time.time()
        b64 = base64.b64encode(zlib.compress(pcm, 6)).decode("ascii")
        if key.startswith("mqtt:") and len(b64) > VM_RELAY_LIMIT:
            self.post(self.app.set_conn,
                      "ГС слишком длинное для реле — сократи запись", "warn")
            return False
        payload = {"id": os.urandom(8).hex(), "ts": ts,
                   "dur": round(float(dur), 1), "rate": VM_RATE,
                   "z": 1, "b": b64}
        marker = vm_marker(dur)
        try:
            self.send_peer(key, "voice_msg", payload, qos=1)
            if key.startswith("mqtt:"):
                sess.last_mode = "relay"
                self.last_send_mode = "relay"
            else:
                sess.last_mode = "p2p"
                self.last_send_mode = "p2p"
            vm_save_wav(pcm, ts)
            sess.add_local(marker, True, ts=ts, mid=payload["id"])
            self.post(self.app.on_new_msg, key, marker, True, ts)
            return True
        except Exception:
            traceback.print_exc()
            self._outbox_add(key, "voice_msg", payload, payload["id"])
            vm_save_wav(pcm, ts)
            sess.add_local(marker, True, ts=ts, st="p", mid=payload["id"])
            self.post(self.app.on_new_msg, key, marker, True, ts)
            return True

    def delete_session(self, key):
        sess = self.sessions.pop(key, None)
        if sess is not None:
            sess.messages = []
        delete_history_entry(key)
        if self.outbox:
            self.outbox = [it for it in self.outbox if it.get("key") != key]
            self._outbox_save()
        if key.startswith("mqtt:"):
            # v3.2.6: удаление чата сбрасывает TOFU-пин ника —
            # это «аварийный выход», если владелец сменил устройство
            nick = key[5:]
            self._auth_pins.pop(nick, None)
            try:
                peers = load_store(PEERS_PATH, {})
                if nick in peers:
                    peers[nick].pop("authp", None)
                    save_store(PEERS_PATH, peers)
            except Exception:
                pass
        if self.call is not None and self.call.get("key") == key:
            self.hangup()
        self.post(self.app.on_chat_removed, key)

# ----------------------------------------------------------------------
# ПЕРЕДАЧА ФАЙЛОВ (v3.2.4): offer -> accept/reject -> chunks -> ack.
# Канал 'file': {a: offer/accept/reject/cancel/chunk/ack, id: fid, ...}.
# Чанки по 48 КБ (base64), qos=1 — файл важнее задержки. Файл получателя
# пишется по смещению seq*FILE_CHUNK в заранее выделенный .part, затем
# переименовывается. Прогресс виден у обоих (пузырь в чате).
# ----------------------------------------------------------------------

def _sha256_file(path):
    """v3.2.7: контрольная сумма файла (для offer и проверки после сборки)."""
    h = hashlib.sha256()
    with open(path, "rb") as f:
        while True:
            b = f.read(1024 * 1024)
            if not b:
                break
            h.update(b)
    return h.hexdigest()


def _file_prefix_px(seqs):
    """v3.5.33: длина непрерывного префикса принятых чанков (0,1,2,...).

    Отправитель шлёт чанки последовательно, поэтому «сколько чанков подряд
    имеет приёмник» — готовая точка докачки: всё что ниже префикса, уже на
    месте (дырки ниже префикса закрывает nack-досылка watchdog'а).
    """
    px = 0
    while px in seqs:
        px += 1
    return px


def file_send_worker(st):
    """Поток отправки: читает файл чанками и шлёт их в канал 'file'.

    v3.5.33: НЕ убиваемый сетевым сбоем. Один OSError/реконнект брокера
    больше не убивает весь файл: чанк повторяется (до FILE_CHUNK_TRIES
    с паузой FILE_RETRY_PAUSE), темп держится скользящим окном по квитанциям
    приёмника ('got'): окно +1 за ack до FILE_WIN_MAX, при простое без
    квитанций FILE_WIN_STALL — окно режется вдвое, полное молчание
    FILE_DEAD_T — честный fail (пир исчез). Старт не с 0, а с px из
    accept/ack — докачка: приёмник не должен получать то, что уже имеет.
    """
    be = st.get("be")
    pace = st["pace"]
    n = max(1, st["n"])
    try:
        with open(st["path"], "rb") as f:
            seq = max(0, min(int(st.get("px") or 0), n))
            if seq:
                f.seek(seq * FILE_CHUNK)
            while seq < n:
                if st.get("stop"):
                    return
                # окно: не убегаем от приёмника дальше 'win' неподтверждённых
                while ((seq - int(st.get("acked") or 0))
                       >= int(st.get("win") or FILE_WIN_START)
                       and not st.get("stop")):
                    time.sleep(0.05)
                    _a = int(st.get("acked") or 0)
                    if _a > int(st.get("win_acked") if
                                st.get("win_acked") is not None else -1):
                        st["win_acked"] = _a
                        st["last_ack_t"] = time.time()
                    elif (time.time() - float(st.get("last_ack_t") or 0.0)
                          > FILE_WIN_STALL
                          and int(st.get("win") or FILE_WIN_START)
                          > FILE_WIN_MIN):
                        st["win"] = max(FILE_WIN_MIN, int(st["win"]) // 2)
                        st["last_ack_t"] = time.time()
                    if time.time() - float(st.get("last_ack_t") or 0.0) \
                            > FILE_DEAD_T:
                        raise RuntimeError("приёмник молчит слишком долго")
                data = f.read(FILE_CHUNK)
                if not data:
                    break
                _ok = False
                for _try in range(FILE_CHUNK_TRIES):
                    try:
                        be.send_peer(st["key"], "file", {
                            "a": "chunk", "id": st["fid"], "s": seq,
                            "b": base64.b64encode(data).decode("ascii")},
                            qos=1)
                        _ok = True
                        break
                    except Exception:
                        if st.get("stop"):
                            return
                        time.sleep(FILE_RETRY_PAUSE)
                if not _ok:
                    raise RuntimeError("чанк не отправлен: нет связи")
                if _try > 0:
                    # v3.5.34: пока чанк ретраился, связь лежала — время этого
                    # простоя не списываем dead-таймеру «пир молчит 120 с»
                    st["last_ack_t"] = time.time()
                seq += 1
                if seq % FILE_ACK_EVERY == 0 or seq == n:
                    be.post(be.app.on_file_progress, st["ts"], "tx",
                            min(99.0, seq * 100.0 / n), st["name"])
                if pace:
                    time.sleep(pace)
        if not st.get("stop"):
            st["state"] = "sent"
            be.post(be.app.on_file_progress, st["ts"], "sent",
                    100.0, st["name"])
    except Exception:
        if not st.get("stop"):
            st["state"] = "fail"
            st["fail_t"] = time.time()
            if be is not None:
                be.post(be.app.on_file_progress, st["ts"], "fail",
                        0.0, st["name"])
                be.post(be.app.set_conn,
                        "Передача файла прервана — нажми «Повторить»", "bad")


def _file_resend_worker(st, miss):
    """v3.2.7: досылка потерянных чанков по запросу получателя (nack)."""
    be = st.get("be")
    pace = st.get("pace") or 0.0
    try:
        with open(st["path"], "rb") as f:
            for seq in miss:
                if st.get("stop"):
                    return
                if seq < 0 or seq >= st["n"]:
                    continue
                f.seek(seq * FILE_CHUNK)
                data = f.read(FILE_CHUNK)
                if not data:
                    continue
                be.send_peer(st["key"], "file", {
                    "a": "chunk", "id": st["fid"], "s": seq,
                    "b": base64.b64encode(data).decode("ascii")}, qos=1)
                if pace:
                    time.sleep(pace)
    except Exception:
        pass


class FileMixin:
    """v3.2.4: передача файлов. fid = метка времени предложения (мс)."""

    # ------------------------------------------------------------ отправка
    def offer_file(self, key, path):
        sess = self.sessions.get(key)
        if sess is None or not sess.online:
            self.post(self.app.set_conn,
                      "Собеседник не подключён — файл не отправить", "warn")
            return None
        path = os.path.abspath(path)
        if not os.path.isfile(path):
            self.post(self.app.set_conn, "Файл не найден", "warn")
            return None
        size = os.path.getsize(path)
        if size <= 0:
            self.post(self.app.set_conn, "Пустой файл", "warn")
            return None
        if size > FILE_MAX:
            self.post(self.app.set_conn,
                      "Файл больше %s — не отправить" % human_size(FILE_MAX),
                      "warn")
            return None
        name = os.path.basename(path).replace("\n", " ").strip()[:120] \
            or "file"
        ts = time.time()
        fid = file_fid(ts)
        n = (size + FILE_CHUNK - 1) // FILE_CHUNK
        st = {"ts": ts, "fid": fid, "key": key, "path": path, "name": name,
              "size": size, "n": n, "state": "wait", "pct": 0.0,
              "stop": False, "acked": 0, "thr": None, "be": self,
              "sha": "", "pace": (FILE_PACE_MQTT if key.startswith("mqtt:")
                                  else FILE_PACE_P2P),
              # v3.5.33: окно/квитанции/докачка/автоповтор
              "win": FILE_WIN_START, "last_ack_t": time.time(),
              "win_acked": -1, "px": 0, "auto": 0, "fail_t": 0.0}
        self.file_tx[fid] = st
        # v3.2.7: SHA-256 большого файла считаем в фоне, offer уходит после
        threading.Thread(target=self._file_offer_worker, args=(st,),
                         name="hy-file-offer", daemon=True).start()
        try:
            sent = load_json(FILE_SENT_PATH, {})
            sent[str(fid)] = path
            save_json(FILE_SENT_PATH, sent)
        except Exception:
            pass
        tmr = threading.Timer(FILE_OFFER_TIMEOUT,
                              self._file_offer_timeout, (fid,))
        tmr.daemon = True
        st["timer"] = tmr
        tmr.start()
        marker = file_marker(name, size)
        sess.add_local(marker, True, ts=ts)
        self.post(self.app.on_new_msg, key, marker, True, ts)
        self.post(self.app.on_file_progress, ts, "wait", 0.0, name)
        return ts

    def _file_offer_worker(self, st):
        # v3.2.7: SHA-256 в фоне; offer с суммой уходит после
        be = st["be"]
        try:
            st["sha"] = _sha256_file(st["path"])
        except Exception:
            st["sha"] = ""
        if st.get("stop"):
            return
        try:
            be.send_peer(st["key"], "file",
                         {"a": "offer", "id": st["fid"], "ts": st["ts"],
                          "name": st["name"], "size": st["size"],
                          "n": st["n"], "sha": st["sha"]}, qos=1)
        except Exception:
            if not st.get("stop"):
                st["state"] = "fail"
                be.post(be.app.on_file_progress, st["ts"], "fail", 0.0,
                        st["name"])
                be.post(be.app.set_conn,
                        "Нет связи с собеседником — файл не отправить", "bad")

    # ------------------------------- v3.2.7: метаданные недокачанного .part
    def _rx_meta_path(self, part):
        return part + ".meta"

    def _rx_meta_load(self, part):
        try:
            with open(self._rx_meta_path(part), "rb") as fp:
                return json.loads(open_sealed(fp.read()).decode("utf-8"))
        except Exception:
            return {}

    def _rx_meta_save(self, st):
        try:
            with open(self._rx_meta_path(st["part"]), "wb") as fp:
                fp.write(seal_bytes(json.dumps(
                    {"ts": st["ts"], "name": st["name"], "size": st["size"],
                     "n": st["n"],
                     "seqs": sorted(st["seqs"])}).encode("utf-8")))
        except Exception:
            pass

    def _rx_meta_drop(self, part):
        try:
            os.remove(self._rx_meta_path(part))
        except Exception:
            pass

    def _file_rx_watchdog(self, st):
        # v3.2.7: пока файл недокачан — просим дослать потерянные чанки.
        # v3.5.33: 10 минут без единого нового чанка — приёмник встал (пир
        # умер): честно гасим приём; .part и .meta СОХРАНЯЕМ — «Повторить»
        # у отправителя (тот же fid) продолжит с того же места.
        st["wd_alive"] = True
        try:
            t0 = time.time()
            time.sleep(5.0)
            _last_got = -1
            _idle_t = time.time()
            while not st.get("stop") and st.get("state") == "rx":
                _got = len(st["seqs"])
                if st["n"] - _got <= 0:
                    return
                if _got != _last_got:
                    _last_got = _got
                    _idle_t = time.time()
                elif time.time() - _idle_t > FILE_RX_IDLE_T:
                    st["state"] = "cancel"
                    try:
                        st["fh"].close()
                    except Exception:
                        pass
                    self.post(self.app.on_file_progress, st["ts"], "cancel",
                              st["pct"], st["name"])
                    self.post(self.app.set_conn,
                              "Загрузка остановилась — попроси отправить "
                              "файл заново", "warn")
                    return
                if _got > 0 or time.time() - t0 > 20.0:
                    missing = [s for s in range(st["n"])
                               if s not in st["seqs"]]
                    for off in range(0, len(missing), 256):
                        try:
                            self.send_peer(st["key"], "file",
                                           {"a": "nack", "id": st["fid"],
                                            "miss": missing[off:off + 256]},
                                           qos=1)
                        except Exception:
                            return
                time.sleep(5.0)
        finally:
            st["wd_alive"] = False

    def _file_offer_timeout(self, fid):
        st = self.file_tx.get(fid)
        if st is None or st["state"] != "wait":
            return
        st["stop"] = True
        st["state"] = "cancel"
        try:
            self.send_peer(st["key"], "file",
                           {"a": "cancel", "id": fid}, qos=1)
        except Exception:
            pass
        self.post(self.app.on_file_progress, st["ts"], "cancel",
                  0.0, st["name"])
        self.post(self.app.set_conn, "Нет ответа — передача отменена", "warn")

    # ------------------------- v3.5.33: «Повторить» и автопродолжение
    def retry_file(self, fid):
        """Повтор упавшей/отменённой передачи ТЕМ ЖЕ fid/ts: приёмник, у
        которого остался .part+.meta, продолжит докачку без модалки."""
        st = self.file_tx.get(fid)
        if st is None or st["state"] not in ("fail", "cancel", "reject"):
            return False
        if st.get("thr") is not None and st["thr"].is_alive():
            return False
        if not os.path.isfile(st.get("path") or ""):
            self.post(self.app.set_conn,
                      "Файл не найден на диске — повтор невозможен", "warn")
            return False
        st["stop"] = False
        st["state"] = "wait"
        st["px"] = 0
        st["acked"] = 0
        st["win"] = FILE_WIN_START
        st["last_ack_t"] = time.time()
        st["win_acked"] = -1
        tmr = threading.Timer(FILE_OFFER_TIMEOUT,
                              self._file_offer_timeout, (fid,))
        tmr.daemon = True
        st["timer"] = tmr
        tmr.start()
        self.post(self.app.on_file_progress, st["ts"], "wait", 0.0,
                  st["name"])
        threading.Thread(target=self._file_offer_worker, args=(st,),
                         name="hy-file-offer", daemon=True).start()
        return True

    def _file_autoresume_tick(self):
        # v3.5.33: пир снова в сети — сами перезапускаем «Сбой связи»
        # (не чаще FILE_AUTO_RETRY раз на файл, не раньше 20 с после сбоя).
        now = time.time()
        for fid, st in list(self.file_tx.items()):
            if st.get("state") != "fail":
                continue
            if int(st.get("auto") or 0) >= FILE_AUTO_RETRY:
                continue
            if now - float(st.get("fail_t") or 0.0) < 20.0:
                continue
            sess = self.sessions.get(st.get("key"))
            if sess is None or not sess.online:
                continue
            if st.get("thr") is not None and st["thr"].is_alive():
                continue
            if not os.path.isfile(st.get("path") or ""):
                continue
            st["auto"] = int(st.get("auto") or 0) + 1
            self.retry_file(fid)

    # ------------------------------------------------------------ приём
    def _file_on_offer(self, pid, v):
        try:
            ts = float(v.get("ts") or 0.0)
            fid = int(v.get("id") or 0)
            name = str(v.get("name") or "").strip()[:120]
            size = int(v.get("size") or 0)
            n = int(v.get("n") or 0)
            sha = str(v.get("sha") or "")
        except Exception:
            return
        if not name or size <= 0 or n <= 0 or ts <= 0 or fid <= 0:
            return
        name = os.path.basename(name.replace("\n", " "))
        if fid in self.file_tx or fid in self.file_offers:
            return  # дубль (qos=1) или чужой эхо-пакет
        # v3.5.33: повторный offer с тем же fid (кнопка «Повторить») —
        # докачка: продолжаем приём без модального окна.
        _old = self.file_rx.get(fid)
        if _old is not None:
            if (_old.get("key") == pid and int(_old.get("size") or 0) == size
                    and int(_old.get("n") or 0) == n):
                if _old.get("state") == "done":
                    # уже скачан целиком — мгновенно подтверждаем отправителю
                    try:
                        self.send_peer(pid, "file",
                                       {"a": "ack", "id": fid, "got": n,
                                        "px": n, "done": 1}, qos=1)
                    except Exception:
                        pass
                    return
                if _old.get("state") == "rx":
                    self._file_rx_continue(_old)
                    return
            # 'cancel' или несовпадение параметров — чистим, спросим заново
            try:
                self.file_rx.pop(fid, None)
            except Exception:
                pass
        sess = self._ensure_session(pid, self._nick_from_peers(pid))
        if size > FILE_MAX:
            try:
                self.send_peer(pid, "file",
                               {"a": "reject", "id": fid}, qos=1)
            except Exception:
                pass
            self.post(self.app.set_conn,
                      "Файл больше %s — отклонён" % human_size(FILE_MAX),
                      "warn")
            return
        self.file_offers[fid] = {"ts": ts, "key": pid, "name": name,
                                 "size": size, "n": n, "sha": sha}
        self.post(self.app.on_file_offer, sess.key,
                  {"ts": ts, "fid": fid, "name": name, "size": size,
                   "n": n, "sha": sha})

    def accept_file(self, key, info):
        sess = self.sessions.get(key)
        if sess is None or not sess.online:
            self.post(self.app.set_conn, "Собеседник отключился", "warn")
            return False
        ts = float(info["ts"])
        fid = int(info["fid"])
        self.file_offers.pop(fid, None)
        name = str(info["name"])
        size = int(info["size"])
        n = int(info["n"])
        # v3.5.49: принимаем в общее хранилище (Download/HearYou/files), если доступно —
        # как в Pydroid-монолите; иначе приватная папка.
        os.makedirs(ensure_file_dir(), exist_ok=True)
        part = file_final_path(ts, name) + ".part"
        resume = set()
        meta = self._rx_meta_load(part)
        if (meta and int(meta.get("size") or 0) == size
                and int(meta.get("n") or 0) == n and os.path.isfile(part)
                and os.path.getsize(part) == size):
            # v3.2.7: .part и метаданные прошлой попытки целы — докачка
            try:
                resume = set(int(x) for x in (meta.get("seqs") or []))
            except Exception:
                resume = set()
        try:
            if resume:
                fh = open(part, "r+b")
            else:
                resume = set()
                with open(part, "wb") as f:
                    if size > 0:
                        f.truncate(size)
                fh = open(part, "r+b")
        except Exception:
            self.post(self.app.set_conn, "Не удалось создать файл", "bad")
            return False
        self.file_rx[fid] = {"ts": ts, "fid": fid, "key": key, "name": name,
                             "size": size, "n": n, "seqs": set(resume),
                             "fh": fh, "part": part, "state": "rx",
                             "pct": (len(resume) * 100.0 / n) if n else 0.0,
                             "sha": str(info.get("sha") or ""),
                             "wd_alive": False}
        self._rx_meta_save(self.file_rx[fid])
        threading.Thread(target=self._file_rx_watchdog,
                         args=(self.file_rx[fid],), name="hy-file-watchdog",
                         daemon=True).start()
        try:
            self.send_peer(key, "file",
                           {"a": "accept", "id": fid,
                            "px": _file_prefix_px(self.file_rx[fid]["seqs"])},
                           qos=1)
        except Exception:
            fh.close()
            self.file_rx.pop(fid, None)
            self.post(self.app.set_conn, "Нет связи — файл не принят", "bad")
            return False
        marker = file_marker(name, size)
        sess.add_remote(marker, ts)
        self.post(self.app.on_new_msg, key, marker, False, ts)
        self.post(self.app.on_file_progress, ts, "rx", 0.0, name)
        return True

    def _file_rx_continue(self, st):
        # v3.5.33: отправитель повторил offer с тем же fid — продолжаем приём
        # без модального окна; .part/.meta на диске целы.
        try:
            if st["fh"].closed:
                st["fh"] = open(st["part"], "r+b")
        except Exception:
            try:
                with open(st["part"], "wb") as f:
                    if st["size"] > 0:
                        f.truncate(st["size"])
                st["fh"] = open(st["part"], "r+b")
                st["seqs"] = set()
                st["pct"] = 0.0
            except Exception:
                return
        st["state"] = "rx"
        st["stop"] = False
        self._rx_meta_save(st)
        if not st.get("wd_alive"):
            threading.Thread(target=self._file_rx_watchdog,
                             args=(st,), name="hy-file-watchdog",
                             daemon=True).start()
        try:
            self.send_peer(st["key"], "file",
                           {"a": "accept", "id": st["fid"],
                            "px": _file_prefix_px(st["seqs"])}, qos=1)
        except Exception:
            pass
        self.post(self.app.on_file_progress, st["ts"], "rx",
                  st["pct"], st["name"])

    def reject_file(self, key, info):
        try:
            self.file_offers.pop(int(info["fid"]), None)
        except Exception:
            pass
        try:
            self.send_peer(key, "file",
                           {"a": "reject", "id": int(info["fid"])}, qos=1)
        except Exception:
            pass
        self.post(self.app.set_conn, "Файл отклонён", "")

    # ------------------------------------------------------------ отмена
    def file_cancel(self, fid):
        st = self.file_tx.get(fid)
        if st is not None:
            if st["state"] in ("wait", "tx", "sent"):
                st["stop"] = True
                st["state"] = "cancel"
                try:
                    self.send_peer(st["key"], "file",
                                   {"a": "cancel", "id": fid}, qos=1)
                except Exception:
                    pass
                self.post(self.app.on_file_progress, st["ts"], "cancel",
                          st["pct"], st["name"])
            return
        st = self.file_rx.get(fid)
        if st is not None and st["state"] == "rx":
            st["state"] = "cancel"
            try:
                st["fh"].close()
            except Exception:
                pass
            try:
                os.remove(st["part"])
            except Exception:
                pass
            self._rx_meta_drop(st["part"])
            try:
                self.send_peer(st["key"], "file",
                               {"a": "cancel", "id": fid}, qos=1)
            except Exception:
                pass
            self.post(self.app.on_file_progress, st["ts"], "cancel",
                      st["pct"], st["name"])

    # ------------------------------------------------------------ колбэк
    def _cb_file(self, pid, value):
        if not self._rate_ok(pid, "file"):
            return
        v = value or {}
        a = str(v.get("a") or "")
        if a == "offer":
            self._file_on_offer(pid, v)
            return
        try:
            fid = int(v.get("id") or 0)
        except Exception:
            return
        if fid <= 0:
            return
        if a == "chunk":
            self._file_on_chunk(pid, fid, v)
        elif a == "accept":
            st = self.file_tx.get(fid)
            if st is not None and st["state"] == "wait" \
                    and st["key"] == pid:
                tmr = st.get("timer")
                if tmr is not None:
                    tmr.cancel()
                # v3.5.33: px из accept — докачка: приёмник говорит, сколько
                # чанков уже имеет (непрерывный префикс), стартуем с него.
                try:
                    _px = int(v.get("px") or 0)
                except Exception:
                    _px = 0
                st["px"] = max(0, min(_px, st["n"]))
                st["acked"] = st["px"]
                st["win"] = FILE_WIN_START
                st["last_ack_t"] = time.time()
                st["win_acked"] = -1
                st["state"] = "tx"
                thr = threading.Thread(target=file_send_worker, args=(st,),
                                       name="hy-file-tx", daemon=True)
                st["thr"] = thr
                thr.start()
        elif a == "reject":
            st = self.file_tx.get(fid)
            if st is not None and st["key"] == pid \
                    and st["state"] in ("wait", "tx", "sent"):
                st["stop"] = True
                st["state"] = "reject"
                self.post(self.app.on_file_progress, st["ts"], "reject",
                          st["pct"], st["name"])
                self.post(self.app.set_conn,
                          "Собеседник отклонил файл", "warn")
        elif a == "cancel":
            self.file_offers.pop(fid, None)
            st = self.file_tx.get(fid)
            if st is not None and st["key"] == pid \
                    and st["state"] in ("wait", "tx", "sent"):
                st["stop"] = True
                st["state"] = "cancel"
                self.post(self.app.on_file_progress, st["ts"], "cancel",
                          st["pct"], st["name"])
                return
            st = self.file_rx.get(fid)
            if st is not None and st["key"] == pid and st["state"] == "rx":
                st["state"] = "cancel"
                try:
                    st["fh"].close()
                except Exception:
                    pass
                try:
                    os.remove(st["part"])
                except Exception:
                    pass
                self._rx_meta_drop(st["part"])
                self.post(self.app.on_file_progress, st["ts"], "cancel",
                          st["pct"], st["name"])
        elif a == "ack":
            st = self.file_tx.get(fid)
            if st is None or st["key"] != pid:
                return
            try:
                got = int(v.get("got") or 0)
                done = int(v.get("done") or 0)
                _px = int(v.get("px") or 0)
            except Exception:
                return
            # v3.5.33: квитанция — окно шире, таймер «живости» тикает
            st["acked"] = max(st.get("acked", 0), got)
            if _px > int(st.get("px") or 0):
                st["px"] = _px
            st["win"] = min(FILE_WIN_MAX, int(st.get("win") or
                                              FILE_WIN_START) + 1)
            st["last_ack_t"] = time.time()
            if done and st["state"] != "done":
                st["stop"] = True
                st["state"] = "done"
                self.post(self.app.on_file_progress, st["ts"], "done",
                          100.0, st["name"])
            elif st["state"] in ("tx", "sent"):
                pct = min(99.0, st["acked"] * 100.0 / max(1, st["n"]))
                st["pct"] = pct
                self.post(self.app.on_file_progress, st["ts"], "tx",
                          pct, st["name"])
        elif a == "nack":
            # v3.2.7: получатель просит дослать потерянные чанки
            st = self.file_tx.get(fid)
            if st is None or st["key"] != pid \
                    or st["state"] not in ("tx", "sent"):
                return
            try:
                miss = [int(x) for x in (v.get("miss") or [])]
            except Exception:
                return
            if miss:
                threading.Thread(target=_file_resend_worker, name="hy-file-resend",
                                 args=(st, miss), daemon=True).start()

    def _file_rx_repair(self, st):
        """v3.5.44: авто-починка принятого файла: контрольная сумма не сошлась —
        запрашиваем ВСЕ чанки заново и перезаписываем .part целиком (одна попытка
        на файл; вторая неудача = честный «файл повреждён»)."""
        try:
            st["fh"] = open(st["part"], "r+b")
        except Exception:
            return False
        st["seqs"] = set()
        st["pct"] = 0.0
        st["fix_tries"] = st.get("fix_tries", 0) + 1
        st["state"] = "rx"
        self.post(self.app.on_file_progress, st["ts"], "rx", 0.0, st["name"])
        self.post(self.app.set_conn,
                  "Файл дошёл с ошибками — дозапрашиваю целиком…", "warn")
        missing = list(range(st["n"]))
        for off in range(0, len(missing), 256):
            try:
                self.send_peer(st["key"], "file",
                               {"a": "nack", "id": st["fid"],
                                "miss": missing[off:off + 256]}, qos=1)
            except Exception:
                pass
        # старый сторож скорее всего ещё жив (видит state="rx" и продолжит сам);
        # если уже вышел — поднимаем нового
        if not st.get("wd_alive"):
            threading.Thread(target=self._file_rx_watchdog,
                             args=(st,), daemon=True).start()
        return True

    def _file_on_chunk(self, pid, fid, v):
        st = self.file_rx.get(fid)
        if st is None or st["key"] != pid or st["state"] != "rx":
            return
        try:
            seq = int(v.get("s") if v.get("s") is not None else -1)
            data = base64.b64decode(str(v.get("b") or ""))
        except Exception:
            return
        if seq < 0 or seq >= st["n"] or not data:
            return
        if seq in st["seqs"]:
            return  # дубль qos=1
        try:
            st["fh"].seek(seq * FILE_CHUNK)
            st["fh"].write(data)
        except Exception:
            return
        st["seqs"].add(seq)
        st["pct"] = len(st["seqs"]) * 100.0 / st["n"]
        got = len(st["seqs"])
        if seq % FILE_ACK_EVERY == 0 or got >= st["n"]:
            try:
                self.send_peer(st["key"], "file",
                               {"a": "ack", "id": fid, "got": got,
                                "px": _file_prefix_px(st["seqs"]),
                                "done": 1 if got >= st["n"] else 0}, qos=1)
            except Exception:
                pass
            self._rx_meta_save(st)
            # v3.5.34: прогресс приёмника на UI — раньше полоска у получателя
            # висела на 0% всю передачу и прыгала на 100% только в конце
            self.post(self.app.on_file_progress, st["ts"], "rx",
                      st["pct"], st["name"])
        if got >= st["n"]:
            st["state"] = "done"
            try:
                st["fh"].close()
            except Exception:
                pass
            ok = True
            if st.get("sha"):
                try:
                    ok = (_sha256_file(st["part"]) == st["sha"])
                except Exception:
                    ok = False
            if not ok:
                # v3.5.44: сначала одна авто-починка — перезапрашиваем файл целиком;
                # только если и она не помогла — честный «файл повреждён»
                if st.get("fix_tries", 0) < 1 and self._file_rx_repair(st):
                    return
                # v3.2.7: сумма не сошлась — файл битый, честно сообщаем
                try:
                    os.remove(st["part"])
                except Exception:
                    pass
                self._rx_meta_drop(st["part"])
                st["state"] = "bad"
                self.post(self.app.on_file_progress, st["ts"], "bad",
                          100.0, st["name"])
                self.post(self.app.set_conn,
                          "Файл повреждён при передаче — попроси отправить "
                          "заново", "bad")
                return
            if not st.get("sha"):
                # v3.5.44: отправитель не дал контрольную сумму — сохранено БЕЗ
                # проверки; предупреждаем, чтобы не списывать битые файлы на канал
                self.post(self.app.set_conn,
                          "Файл принят без проверки целостности (у отправителя "
                          "старая версия — обнови её)", "warn")
            self._rx_meta_drop(st["part"])
            try:
                os.replace(st["part"],
                           file_final_path(st["ts"], st["name"]))
            except Exception:
                pass
            self.post(self.app.on_file_progress, st["ts"], "done",
                      100.0, st["name"])


# ----------------------------------------------------------------------
# СЕТЬ: WebRTC-транспорт звука (aiortc: Opus + DTLS-SRTP)
# ----------------------------------------------------------------------