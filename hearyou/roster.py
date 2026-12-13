# -*- coding: utf-8 -*-
# HEARYOU — сессии чатов: поиск по нику, память о пирах, статус сети.


import json
import os
import time
import traceback
from hearyou.common import HISTORY_DIR, HISTORY_PATH, PEERS_PATH, load_store, my_prof_payload, read_enc_file, save_store
from hearyou.history import Session, _hist_migrate_key, hist_all_chats, hist_flush, load_history_tail
class SessionsMixin:
    def _nick_from_peers(self, pid):
        peers = load_store(PEERS_PATH, {})
        for nick, e in peers.items():
            try:
                if str((e or {}).get("id") or "") == pid:
                    return nick
            except Exception:
                continue
        return ""

    def _remember_peer(self, nick, addr, pid):
        if not nick:
            return
        peers = load_store(PEERS_PATH, {})
        e = peers.get(nick) or {}
        if pid:
            e["id"] = pid
        if addr:
            e["addr"] = addr
        e["ts"] = time.time()
        peers[nick] = e
        save_store(PEERS_PATH, peers)

    # ------------------ v3.1.0: синхронизация профиля (фото + описание)
    def _prof_nick_for(self, pid):
        nick = self._nick_from_peers(pid)
        if not nick and pid.startswith("mqtt:"):
            nick = pid[5:]
        if not nick and pid in self.sessions:
            sn = self.sessions[pid].nick
            if sn and not sn.startswith("id:"):
                nick = sn
        return nick

    def _maybe_send_prof(self, key, force=False):
        """Отправить свой профиль пиру, если он ещё не с нашей версией.
        v3.1.9: force=True — на подключении шлём всегда (пир мог быть оффлайн
        в момент смены профиля). ph_out сохраняется ТОЛЬКО после успешной
        отправки — раньше помечался до send_peer и при сбое профиль больше
        никогда не уходил."""
        try:
            if getattr(self, "node", None) is None and not key.startswith("mqtt:"):
                return
            pl = my_prof_payload()
            nick = self._prof_nick_for(key)
            if not nick:
                return
            peers = load_store(PEERS_PATH, {})
            e = peers.get(nick) or {}
            if not force and e.get("ph_out") == pl["h"]:
                return
            self.send_peer(key, "prof", pl, qos=0)
            e["ph_out"] = pl["h"]
            peers[nick] = e
            save_store(PEERS_PATH, peers)
        except Exception:
            pass

    def _cb_prof(self, pid, value):
        if not self._rate_ok(pid, "voice"):
            return
        """Принят профиль пира: фото + описание. Сохраняем, если изменились."""
        try:
            h = str((value or {}).get("h") or "")
            bio = str((value or {}).get("bio") or "")[:600]
            av = str((value or {}).get("av") or "")
        except Exception:
            return
        if not h or not pid:
            return
        nick = self._prof_nick_for(pid)
        if not nick:
            return
        peers = load_store(PEERS_PATH, {})
        e = peers.get(nick) or {}
        if e.get("ph") == h and e.get("pbio") == bio and e.get("pav") == av:
            return
        e["ph"] = h
        e["pbio"] = bio
        e["pav"] = av
        peers[nick] = e
        save_store(PEERS_PATH, peers)
        # v3.1.9: встречная синхронизация — раз пир прислал свой профиль,
        # отправляем и свой (если у него ещё не наша версия)
        self._maybe_send_prof(pid)
        self.post(self.app.on_prof_updated, pid)

    def push_my_prof(self):
        """Профиль изменился — сразу выслать всем подключённым пирам."""
        try:
            for k, s in list(self.sessions.items()):
                if getattr(s, "online", False):
                    self._maybe_send_prof(k)
        except Exception:
            pass

    def _ensure_session(self, key, nick=None):
        sess = self.sessions.get(key)
        if sess is None:
            sess = Session(self, key, nick)
            if nick and key.startswith("mqtt:"):
                # relay-сессия может узнать ник позже — ключ уже mqtt:<nick>
                pass
            self.sessions[key] = sess
            self.post(self.app.on_chat_added, key)
        elif nick and sess.nick != nick and not sess.nick.startswith("id:"):
            sess.nick = nick
            self.post(self.app.on_chat_renamed, key)
        elif nick and sess.nick.startswith("id:"):
            sess.nick = nick
            self.post(self.app.on_chat_renamed, key)
        return sess

    def _sessions_prune(self):
        # v3.4.5: выселяем из памяти сессии, неактивные > 30 дней (история
        # остаётся на диске; restore_sessions вернёт чат при следующем запуске).
        try:
            hist_flush()
            ck = str(self.call.get("key", "")) if self.call else ""
            active = getattr(self.app, "active_key", None)
            now = time.time()
            for key in list(self.sessions.keys()):
                if key == active or (ck and key == ck):
                    continue
                s = self.sessions[key]
                if (s.unread or not s.last_active
                        or now - s.last_active < 30 * 86400):
                    continue
                self.sessions.pop(key, None)
                self.post(self.app.on_chat_removed, key)
        except Exception:
            traceback.print_exc()

    def restore_sessions(self):
        """Восстановить чаты в боковой панели из сохранённой истории.
        v3.5.51: счётчики источников пишутся в hearyou_diag.txt (boot: chats ...)
        — по ним видно, на каком слое пропали чаты (файлы/БД/legacy)."""
        _n_bin = [0]

        def _restore(key, rows):
            # v3.5.51: каждый чат восстанавливается изолированно — битый ключ
            # больше не убивает весь restore, а результат учитывается в диаг.
            try:
                if (not key or key in self.sessions
                        or not isinstance(rows, list) or not rows):
                    return False
                nick = key[5:] if key.startswith("mqtt:") \
                    else self._nick_from_peers(key)
                try:
                    sess = Session(self, key, nick or None)
                except Exception:
                    return False
                try:
                    last = rows[-1]
                    # v3.5.51: было len(last) == 4, а строки истории 6-элементные
                    # [text, mine, system, ts, st, mid] — last_active всегда
                    # оставался 0, сортировка списка чатов сбивалась.
                    if isinstance(last, list) and len(last) >= 4:
                        sess.last_active = float(last[3]) or sess.last_active
                except Exception:
                    pass
                self.sessions[key] = sess
                _n_bin[0] += 1
                return True
            except Exception:
                return False

        # v3.2.6: по файлу на чат
        try:
            os.makedirs(HISTORY_DIR, exist_ok=True)
            names = os.listdir(HISTORY_DIR)
        except Exception:
            names = []
        for name in names:
            if not name.endswith(".bin"):
                continue
            try:
                data = json.loads(read_enc_file(
                    os.path.join(HISTORY_DIR, name)).decode("utf-8"))
            except Exception:
                continue
            if not isinstance(data, dict):
                continue
            key = str(data.get("k") or "")
            rows = data.get("rows")
            # v3.5.5: миграция файла чата в SQLite, после успешной записи
            # .bin больше не нужен
            if _hist_migrate_key(key, rows):
                try:
                    os.remove(os.path.join(HISTORY_DIR, name))
                except OSError:
                    pass
            _restore(key, rows)
        _n_restored = _n_bin[0]
        _n_db = 0
        # v3.5.5: чаты, живущие в БД (включая уже мигрировавшие)
        # v3.5.15: на старте читаем только ХВОСТ (1 строку) — раньше здесь
        # расшифровывалась вся история каждого чата (плюс ещё раз в
        # Session.__init__ = двойная расшифровка всего в UI-потоке).
        # Хвоста достаточно: _restore берёт из него last_active для сортировки
        # списка чатов; полная история догрузится при открытии чата.
        _before = len(self.sessions)
        for db_key in hist_all_chats():
            if db_key and db_key not in self.sessions:
                _restore(db_key, load_history_tail(db_key, 1))
        _n_db = len(self.sessions) - _before
        # старый общий файл — чаты, ещё не мигрировавшие по одному
        for key, rows in list(load_store(HISTORY_PATH, {}).items()):
            if key not in self.sessions:
                _restore(key, rows)
        # v3.5.51: диагностика восстановления — в hearyou_diag.txt строка
        # "boot: chats ..." показывает, сколько чатов нашёл каждый источник.
        # Если чаты пропадут и после этого — по строке сразу видно слой.
        try:
            from hearyou.common import DATA_HOME
            with open(os.path.join(DATA_HOME, "hearyou_diag.txt"), "a",
                      encoding="utf-8") as _f:
                _f.write("boot: chats bin=%d db=%d legacy=%d total=%d\n"
                         % (_n_restored, _n_db,
                            len(self.sessions) - _n_restored - _n_db,
                            len(self.sessions)))
        except Exception:
            pass

    def find_by_nick(self, nick):
        nick = (nick or "").strip().lower()
        for sess in self.sessions.values():
            if sess.nick == nick:
                return sess
        return None

    def net_line(self):
        direct = sum(1 for k, s in self.sessions.items()
                     if s.online and not k.startswith("mqtt:"))
        relay = sum(1 for k, s in self.sessions.items()
                    if s.online and k.startswith("mqtt:"))
        parts = []
        if direct:
            parts.append("прямых: " + str(direct))
        if relay:
            parts.append("через ретранслятор: " + str(relay))
        return "Соединения: " + (", ".join(parts) if parts else "нет активных")

# ----------------------------------------------------------------------
# СЕТЬ: поиск пиров
# ----------------------------------------------------------------------