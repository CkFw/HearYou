# -*- coding: utf-8 -*-
# HEARYOU — сессии чатов и хранение истории.


# ---------------------------------------------------------------- сессия чата


import hashlib
import os
import threading
import time
from hearyou.common import HISTORY_DIR, VM_PREFIX, clean_text, short_id
class Session:
    def __init__(self, backend, peer_id, nick=None):
        self.backend = backend
        self.peer_id = peer_id
        self.nick = nick or ("id:" + short_id(peer_id))
        self.online = False
        self.last_mode = ""
        self.last_seen = 0.0     # v3.4.7: когда пир в последний раз проявлялся через реле
        self.unread = 0
        self.last_active = 0.0
        # v3.5.15: история грузится ЛЕНИВО. restore_sessions создаёт сессии
        # для всех чатов сразу, и раньше каждое открытие приложения
        # расшифровывало ВСЮ историю ВСЕХ чатов в UI-потоке (первые 10-15 c
        # под 100% CPU: HMAC-SHA256 на каждые 32 байта каждой строки).
        self.messages = []
        self._hist_loaded = False
        # v3.5.16: кэш превью списка чатов — не расшифровывать хвост на
        # каждый refresh_chat_list, а только при изменении истории
        self._pv_key = None
        self._pv_text = "нет сообщений"

    @property
    def key(self):
        return self.peer_id

    def ensure_loaded(self):
        # v3.5.15: полная история — только когда чат реально нужен
        # (открыт, слияние сессий, отметки «прочитано», поиск пути файла).
        if not self._hist_loaded:
            self.messages = load_history_entry(self.peer_id)
            self._hist_loaded = True
        return self.messages

    def preview(self):
        # v3.5.15: для превью в списке чатов не грузим всю историю —
        # достаточно последних строк (хвост из SQLite).
        # v3.5.16: кэш превью — хвост расшифровывается только когда история
        # реально изменилась (новая строка). refresh_chat_list зовёт preview
        # для каждого чата при каждом событии (онлайн/оффлайн пира, сообщение,
        # галочки) — без кэша это десятки лишних расшифровок в секунду.
        last = self.messages[-1] if self.messages else None
        _lt = (float(last[3]) if last is not None and len(last) > 3 else 0.0)
        _lm = (str(last[5]) if last is not None and len(last) > 5 else "")
        if self._hist_loaded:
            key = ("mem", len(self.messages), _lt, _lm)
            if key == self._pv_key:
                return self._pv_text
            self._pv_key = key
            self._pv_text = self._preview_from(self.messages)
            return self._pv_text
        # db-версия: последний ord в БД (дёшево, без расшифровки) + число
        # и последняя локальная строка, добавленные в этом запуске
        key = ("db", hist_top_ord(self.peer_id), len(self.messages), _lt, _lm)
        if key == self._pv_key:
            return self._pv_text
        self._pv_key = key
        rows = load_history_tail(self.peer_id, 3)
        if self.messages:
            # локальные строки этого запуска ещё не в БД (отложенный
            # flush) — склеиваем, чтобы превью не отставало от отправки
            rows = sorted(rows + self.messages, key=_row_ts)[-3:]
        self._pv_text = self._preview_from(rows)
        return self._pv_text

    def _preview_from(self, rows):
        for row in reversed(rows):
            try:
                text = row[0]
            except Exception:
                continue
            text = clean_text(text).replace("\n", " ")[:40]
            # v3.1.6: маркер ГС — эмодзи, которого нет в шрифте Kivy
            # (в превью рисуется tofu) — заменяем на «ГС»
            if text.startswith(VM_PREFIX):
                text = ("ГС " + text[len(VM_PREFIX):].strip())[:40]
            return text
        return "нет сообщений"

    def add_local(self, text, mine, system=False, ts=None, st="", mid=""):
        self.messages.append([text, mine, system,
                              ts if ts is not None else time.time(), st, mid])
        self.last_active = time.time()
        trim_history(self.messages)
        hist_mark_dirty(self.peer_id, self.messages)

    def add_remote(self, text, ts=None, mid=""):
        self.messages.append([text, False, False,
                              ts if ts is not None else time.time(), "", mid])
        self.last_active = time.time()
        trim_history(self.messages)
        hist_mark_dirty(self.peer_id, self.messages)

    def find_state(self, mid):
        if not mid:
            return ""
        for row in reversed(self.messages):
            if len(row) > 5 and row[5] == mid:
                return str(row[4] or "")
        return ""

    def set_msg_state(self, mid, st):
        """v3.4.0: статус сообщения (p/…/d/r/f) по mid."""
        if not mid:
            return False
        for row in reversed(self.messages):
            if len(row) > 5 and row[5] == mid:
                if str(row[4] or "") != st:
                    row[4] = st
                    hist_mark_dirty(self.peer_id, self.messages)
                return True
        return False


def _hist_path(key):
    h = hashlib.sha256(("hyh1|" + str(key or "")).encode("utf-8")).hexdigest()[:24]
    return os.path.join(HISTORY_DIR, h + ".bin")


def _rows_valid(rows):
    out = []
    try:
        for row in rows:
            if (isinstance(row, list) and 3 <= len(row) <= 6
                    and isinstance(row[0], str) and isinstance(row[1], bool)
                    and isinstance(row[2], bool)):
                ts = float(row[3]) if len(row) > 3 else 0.0
                st = str(row[4]) if len(row) > 4 else ""
                mid = str(row[5]) if len(row) > 5 else ""
                out.append([row[0], row[1], row[2], ts, st, mid])
    except Exception:
        pass
    return out


def _hist_id(key):
    # v3.5.5: идентификатор чата в БД (тот же хеш, что в имени .bin)
    return hashlib.sha256(("hyh1|" + str(key or "")).encode("utf-8")).hexdigest()[:24]


_HIST_CONN = [None]
_HIST_LOCK = threading.RLock()
_HIST_MEM = {}

