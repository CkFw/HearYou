# -*- coding: utf-8 -*-
# HEARYOU — узел librats: старт, колбэки, hello/msg. Здесь же IMPORT_ERROR.


import base64
import os
import socket
import threading
import time
import traceback
import zlib
from hearyou.audio import vm_marker, vm_save_wav
from hearyou.common import BASE_PORT, DATA_HOME, IDENT_DIR, IP_RE, PROTO, VM_RATE, WARN, _row_ts, short_path
from hearyou.history import save_history_entry
try:
    from librats_py import RatsNode, LogLevel, set_log_level
    IMPORT_ERROR = ""
except Exception as _e:
    IMPORT_ERROR = repr(_e)


class NodeMixin:
    # ---------------------------------------------------------------- запуск
    def start(self):
        threading.Thread(target=self._node_thread, name="hy-node", daemon=True).start()
        threading.Thread(target=self._public_ip_loop, name="hy-public-ip",
                          daemon=True).start()
        threading.Thread(target=self._mqtt_pump_loop, name="hy-mqtt-pump",
                          daemon=True).start()
        threading.Thread(target=self._presence_loop, name="hy-presence",
                          daemon=True).start()
        # v3.5.23: контроль доставки текстовых сообщений
        threading.Thread(target=self._dwait_loop, name="hy-dwait",
                          daemon=True).start()

    def _node_thread(self):
        try:
            os.makedirs(IDENT_DIR, exist_ok=True)
            data_dir = short_path(IDENT_DIR)
            self.node = RatsNode(listen_port=BASE_PORT, protocol=PROTO,
                                 data_dir=data_dir, max_peers=64)
            set_log_level(LogLevel.WARN)
            node = self.node
            node.enable_json()
            node.enable_peer_exchange()
            node.enable_reconnect_lost(30000)
            node.on_peer_connected(self._cb_connected)
            node.on_peer_disconnected(self._cb_disconnected)
            node.on_dial_failed(self._cb_dial_failed)
            node.on_json("hello", self._cb_hello)
            node.on_json("msg", self._cb_msg)
            node.on_json("voice_msg", self._cb_voice_msg)
            node.on_json("call", self._cb_call)
            node.on_json("voice", self._cb_voice)
            node.on_json("video", self._cb_video)
            node.on_json("webrtc", self._cb_webrtc)
            node.on_json("prof", self._cb_prof)
            node.on_json("file", self._cb_file)
            node.on_json("addr", self._cb_addr)
            node.on_json("enc", self._cb_p2p_enc)
            node.on_json("kx", self._cb_p2p_kx)
            _t_node = time.time()
            node.start()
            self.my_port = node.listen_port
            # v3.5.15: если после ленивой истории старт всё ещё тормозит —
            # эта строка покажет, виноват ли сам librats.
            try:
                with open(os.path.join(DATA_HOME, "hearyou_diag.txt"), "a",
                          encoding="utf-8") as _f:
                    _f.write("boot: librats start=%.2fs\n"
                             % (time.time() - _t_node))
            except OSError:
                pass
            self.ready = True
            self.post(self.app.on_node_ready)
            self._hello_retry_loop()
        except Exception:
            err = traceback.format_exc()
            print(err)
            self.post(self.app.on_node_failed, err)

    def _public_ip_loop(self):
        import urllib.request
        while not self.stopped:
            ip = ""
            for url in ("https://api.ipify.org", "https://ifconfig.me"):
                try:
                    with urllib.request.urlopen(url, timeout=6) as r:
                        cand = r.read(64).decode("utf-8", "ignore").strip()
                        if IP_RE.match(cand):
                            ip = cand
                            break
                except Exception:
                    ip = ""
            if ip and ip != self.public_ip:
                self.public_ip = ip
                self.post(self.app._refresh_addr)
            time.sleep(60.0 if ip else 5.0)

    def _hello_retry_loop(self):
        # первые ~30 секунд дублируем hello всем подключенным пирам,
        # чтобы точно обменялись адресами/никами
        for _ in range(10):
            if self.stopped:
                return
            try:
                if self.node is not None:
                    hello = {"nick": self.my_nick, "id": self.own_id(),
                             "addr": self.my_addr()}
                    for pid in list(self.node.peer_ids):
                        try:
                            self.node.send_json(pid, "hello", hello)
                        except Exception:
                            pass
            except Exception:
                pass
            time.sleep(3.0)

    # ---------------------------------------------------------------- данные
    def own_id(self):
        try:
            return self.node.local_id
        except Exception:
            return ""

    def my_addr(self):
        port = self.my_port or BASE_PORT
        if self.public_ip:
            return self.public_ip + ":" + str(port)
        try:
            import socket
            s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
            try:
                s.connect(("8.8.8.8", 80))
                ip = s.getsockname()[0]
            finally:
                s.close()
            if ip:
                return ip + ":" + str(port)
        except Exception:
            pass
        return "127.0.0.1:" + str(port)

    def nat_line(self):
        try:
            nm = self.node.nat_mapping
        except Exception:
            nm = None
        if nm:
            return "NAT: порт проброшен"
        if self.public_ip:
            return "NAT: внешний IP найден"
        return "NAT: без проброса — поможет ретранслятор"

    # ---------------------------------------------------------------- колбэки
    def _send_hello(self, pid):
        try:
            self.node.send_json(pid, "hello", {
                "nick": self.my_nick, "id": self.own_id(),
                "addr": self.my_addr()})
        except Exception:
            pass

    def _cb_connected(self, pid):
        try:
            info = self.node.peer_info(pid)
            addr = getattr(info, "address", "") or ""
        except Exception:
            addr = ""
        self._send_hello(pid)
        sess = self._ensure_session(pid, self._nick_from_peers(pid))
        if addr and ":" in addr:
            self._remember_peer(sess.nick, addr, pid)
        if not sess.online:
            sess.online = True
            sess.last_mode = "p2p"
            self.post(self.app.on_peer_online, pid)
        self._maybe_send_prof(pid, force=True)

    def _cb_disconnected(self, pid, reason=None):
        self.on_call_peer_gone(pid)
        sess = self.sessions.get(pid)
        if sess is not None and sess.online:
            sess.online = False
            self.post(self.app.on_peer_offline, pid)

    def _cb_dial_failed(self, address):
        self.post(self.app.on_dial_failed, str(address))

    def _cb_hello(self, pid, value):
        if not self._rate_ok(pid, "msg"):
            return
        try:
            nick = str((value or {}).get("nick") or "").strip().lower()[:32]
            addr = str((value or {}).get("addr") or "")
        except Exception:
            nick, addr = "", ""
        # v3.5.42: эхо собственного hello (свой pid/ник) — не создаю чат с самим собой
        if nick and str(self.my_nick or "").strip().lower() == nick:
            return
        try:
            if pid and str(pid) == str(self.own_id() or ""):
                return
        except Exception:
            pass
        if nick:
            self._remember_peer(nick, addr, pid)
        sess = self._ensure_session(pid, nick)
        # прямой контакт вместо релея: объединяем чаты
        if nick:
            rk = "mqtt:" + nick
            if rk in self.sessions and rk != pid:
                merged = self.sessions.pop(rk)
                # v3.1.9: склейка сессий была источником "каши" в ленте —
                # старые сообщения релея дописывались В КОНЕЦ прямых (беспорядок
                # + лишние разделители дат), а одно и то же ГС, доставленное
                # двумя транспортами, задваивалось: у дубля чуть другой ts и
                # точный tuple-дедуп его пропускал.
                # v3.5.15: обе сессии должны быть загружены — иначе склейка
                # потеряет строки ещё не открытых чатов
                sess.ensure_loaded()
                merged.ensure_loaded()
                seen = set(map(tuple, sess.messages))
                fuzzy = [(str(m[0]) if m else "",
                          bool(m[1]) if len(m) > 1 else False,
                          _row_ts(m)) for m in sess.messages]
                for m in merged.messages:
                    mt = str(m[0]) if m else ""
                    mm = bool(m[1]) if len(m) > 1 else False
                    mts = _row_ts(m)
                    if tuple(m) in seen:
                        continue
                    if any(mt == ft and mm == fm and abs(mts - fts) < 120
                           for ft, fm, fts in fuzzy):
                        continue
                    sess.messages.append(m)
                    fuzzy.append((mt, mm, mts))
                # v3.1.9: лента всегда по времени
                sess.messages.sort(key=_row_ts)
                trim = False
                if len(sess.messages) > 500:
                    del sess.messages[:len(sess.messages) - 500]
                    trim = True
                if trim or merged.messages:
                    save_history_entry(pid, sess.messages)
                self.post(self.app.on_chat_merged, rk, pid)
        if not sess.online:
            sess.online = True
            sess.last_mode = "p2p"
            self.post(self.app.on_peer_online, pid)
        self._helloed = True
        self._maybe_send_prof(pid, force=True)
        self._outbox_flush(pid)

    def _cb_msg(self, pid, value):
        if not self._rate_ok(pid, "msg"):
            return
        try:
            mid = str((value or {}).get("id") or "")
            text = str((value or {}).get("text") or "")
            ts = float((value or {}).get("ts") or time.time())
        except Exception:
            return
        if not text:
            return
        if not self._seen_once(mid):
            return
        sess = self._ensure_session(pid, self._nick_from_peers(pid))
        sess.add_remote(text, ts, mid=mid)
        self.post(self.app.on_new_msg, sess.key, text, False, ts)
        if mid:
            self.send_rcpt(pid, mid, "d")

    def _cb_voice_msg(self, pid, value):
        """v2.7.0: приём голосового сообщения."""
        if not self._rate_ok(pid, "msg"):
            return
        try:
            mid = str((value or {}).get("id") or "")
            ts = float((value or {}).get("ts") or time.time())
            dur = float((value or {}).get("dur") or 0.0)
        except Exception:
            return
        if not self._seen_once(mid):
            return
        try:
            pcm = base64.b64decode(str((value or {}).get("b") or ""))
        except Exception:
            return
        if not pcm:
            return
        if (value or {}).get("z") == 1:
            try:
                pcm = zlib.decompress(pcm)
            except Exception:
                pass
        if not pcm:
            return
        sess = self._ensure_session(pid, self._nick_from_peers(pid))
        vm_save_wav(pcm, ts)
        if dur <= 0:
            dur = len(pcm) / float(VM_RATE)
        marker = vm_marker(dur)
        sess.add_remote(marker, ts, mid=mid)
        self.post(self.app.on_new_msg, sess.key, marker, False, ts)
        if mid:
            self.send_rcpt(pid, mid, "d")

# ----------------------------------------------------------------------
# СЕТЬ: ретранслятор
# ----------------------------------------------------------------------