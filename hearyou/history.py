# -*- coding: utf-8 -*-
# HEARYOU — сессии чатов и хранение истории.


# ---------------------------------------------------------------- сессия чата


import hashlib
import hmac
import json
import os
import threading
import time
from hearyou.common import HISTORY_DB, HISTORY_DIR, HISTORY_PATH, VM_PREFIX, _row_ts, clean_text, load_store, open_sealed, read_enc_file, save_store, seal_bytes, short_id, store_key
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


def _hist_conn():
    """v3.5.5: соединение SQLite истории; None — работаем по-старому, файлами."""
    if _HIST_CONN[0] is not None:
        return _HIST_CONN[0]
    try:
        import sqlite3
        conn = sqlite3.connect(HISTORY_DB, check_same_thread=False)
        conn.execute("PRAGMA journal_mode=WAL")
        conn.execute("PRAGMA synchronous=NORMAL")
        conn.execute("""CREATE TABLE IF NOT EXISTS hist (
            chat TEXT NOT NULL,
            ord INTEGER NOT NULL,
            ukey TEXT NOT NULL,
            enc BLOB NOT NULL,
            PRIMARY KEY (chat, ord))""")
        conn.execute(
            "CREATE UNIQUE INDEX IF NOT EXISTS hist_ukey ON hist(chat, ukey)")
        conn.execute("""CREATE TABLE IF NOT EXISTS hist_meta (
            cid TEXT PRIMARY KEY,
            ord INTEGER NOT NULL)""")
        conn.execute("""CREATE TABLE IF NOT EXISTS hist_chats (
            cid TEXT PRIMARY KEY,
            kenc BLOB NOT NULL)""")
        conn.commit()
        _HIST_CONN[0] = conn
        return conn
    except Exception:
        return None


def _hist_ukey(cid, row):
    # v3.5.5: отпечаток строки для дедупа — HMAC локальным ключом, чтобы
    # в БД не было открытых mid/ts/текстов (метаданные не светятся)
    mid = str(row[5]) if len(row) > 5 else ""
    ts = float(row[3]) if len(row) > 3 else 0.0
    txt = str(row[0]) if row else ""
    raw = ("%s|%s|%s|%s" % (
        cid, mid, repr(ts),
        hashlib.sha256(txt.encode("utf-8")).hexdigest()[:16])).encode("utf-8")
    return hmac.new(store_key(), raw, hashlib.sha256).hexdigest()[:32]


def _hist_put(key, rows):
    """v3.5.5: инкрементально добавить/обновить строки чата в БД. True — записано."""
    conn = _hist_conn()
    if conn is None or not key or not isinstance(rows, list):
        return False
    cid = _hist_id(key)
    kenc = seal_bytes(json.dumps({"k": key}, ensure_ascii=False).encode("utf-8"))
    with _HIST_LOCK:
        try:
            cur = conn.cursor()
            cur.execute("INSERT OR REPLACE INTO hist_chats(cid, kenc) "
                        "VALUES (?, ?)", (cid, kenc))
            row = cur.execute("SELECT ord FROM hist_meta WHERE cid=?",
                              (cid,)).fetchone()
            nxt = int(row[0]) if row else 0
            mem = _HIST_MEM.get(cid)
            if mem is None:
                mem = {}
                for uk, od, enc in cur.execute(
                        "SELECT ukey, ord, enc FROM hist WHERE chat=?", (cid,)):
                    mem[uk] = (od, enc)
                _HIST_MEM[cid] = mem
            for row in rows:
                if not isinstance(row, list):
                    continue
                enc = seal_bytes(json.dumps(
                    row, ensure_ascii=False).encode("utf-8"))
                uk = _hist_ukey(cid, row)
                old = mem.get(uk)
                if old is not None:
                    if old[1] == enc:
                        continue
                    mem[uk] = (old[0], enc)
                    cur.execute("UPDATE hist SET enc=? WHERE chat=? AND ord=?",
                                (enc, cid, old[0]))
                else:
                    nxt += 1
                    mem[uk] = (nxt, enc)
                    cur.execute("INSERT OR IGNORE INTO hist(chat, ord, ukey, enc)"
                                " VALUES (?, ?, ?, ?)", (cid, nxt, uk, enc))
            cur.execute("INSERT OR REPLACE INTO hist_meta(cid, ord) "
                        "VALUES (?, ?)", (cid, nxt))
            if nxt > 500:
                cut = nxt - 500
                cur.execute("DELETE FROM hist WHERE chat=? AND ord<=?",
                            (cid, cut))
                for uk in [uk for uk, (od, _e) in mem.items() if od <= cut]:
                    mem.pop(uk, None)
            conn.commit()
            return True
        except Exception:
            try:
                conn.rollback()
            except Exception:
                pass
            return False


def _hist_migrate_key(key, rows):
    # v3.5.5: миграция старых строк (из .bin или общего JSON) в БД
    try:
        if isinstance(rows, list) and rows:
            return _hist_put(key, _rows_valid(rows))
    except Exception:
        pass
    return False


def load_history_entry(key):
    # v3.5.5: история в SQLite (построчное шифрование + инкрементальная запись);
    # .bin-файлы (v3.2.6) и старый общий JSON мигрируют при первом чтении.
    conn = _hist_conn()
    if conn is not None:
        try:
            with _HIST_LOCK:
                encs = conn.execute(
                    "SELECT enc FROM hist WHERE chat=? ORDER BY ord",
                    (_hist_id(key),)).fetchall()
            if encs:
                data = []
                for (enc,) in encs:
                    try:
                        data.append(json.loads(
                            open_sealed(enc).decode("utf-8")))
                    except Exception:
                        continue
                rows = _rows_valid(data)
                if rows:
                    return rows
        except Exception:
            pass
    rows = []
    try:
        raw = read_enc_file(_hist_path(key))
        if raw:
            data = json.loads(raw.decode("utf-8"))
            if isinstance(data, dict):
                rows = _rows_valid(data.get("rows"))
            elif isinstance(data, list):
                rows = _rows_valid(data)
            if rows and _hist_migrate_key(key, rows):
                try:
                    os.remove(_hist_path(key))
                except OSError:
                    pass
    except Exception:
        rows = []
    if rows:
        return rows
    try:
        legacy = load_store(HISTORY_PATH, {}).get(key)
    except Exception:
        legacy = None
    rows = _rows_valid(legacy or [])
    if rows:
        save_history_entry(key, rows)
    return rows


def hist_top_ord(key):
    """v3.5.16: последний ord истории чата в БД без расшифровки (ключ кэша превью)."""
    conn = _hist_conn()
    if conn is None:
        return -1
    try:
        with _HIST_LOCK:
            row = conn.execute(
                "SELECT ord FROM hist WHERE chat=? ORDER BY ord DESC LIMIT 1",
                (_hist_id(key),)).fetchone()
        return int(row[0]) if row else 0
    except Exception:
        return -1


def load_history_tail(key, n=3):
    """v3.5.15: последние n строк истории без полной расшифровки (превью чата)."""
    conn = _hist_conn()
    data = []
    if conn is not None:
        try:
            with _HIST_LOCK:
                encs = conn.execute(
                    "SELECT enc FROM hist WHERE chat=? ORDER BY ord DESC LIMIT ?",
                    (_hist_id(key), int(n))).fetchall()
            for (enc,) in reversed(encs):
                try:
                    data.append(json.loads(open_sealed(enc).decode("utf-8")))
                except Exception:
                    continue
        except Exception:
            data = []
    rows = _rows_valid(data)
    if rows:
        return rows
    # старые .bin/JSON-хранилища — читаем целиком (файлов немного и это legacy)
    return load_history_entry(key)


def save_history_entry(key, messages):
    os.makedirs(HISTORY_DIR, exist_ok=True)
    conn = _hist_conn()
    if conn is not None:
        try:
            _hist_put(key, list(messages[-500:]))
        except Exception:
            pass
        try:
            hist = load_store(HISTORY_PATH, {})
            if key in hist:
                hist.pop(key, None)
                save_store(HISTORY_PATH, hist)
        except Exception:
            pass
        return
    try:
        rows = list(messages[-500:])
        tmp = _hist_path(key) + ".tmp"
        with open(tmp, "wb") as fp:
            fp.write(seal_bytes(json.dumps(
                {"k": key, "rows": rows},
                ensure_ascii=False).encode("utf-8")))
        os.replace(tmp, _hist_path(key))
        hist = load_store(HISTORY_PATH, {})
        if key in hist:
            hist.pop(key, None)
            save_store(HISTORY_PATH, hist)
    except Exception:
        pass


def hist_all_chats():
    """v3.5.5: ключи всех чатов, сохранённых в SQLite-истории."""
    conn = _hist_conn()
    if conn is None:
        return []
    out = []
    try:
        with _HIST_LOCK:
            for (kenc,) in conn.execute("SELECT kenc FROM hist_chats"):
                try:
                    data = json.loads(open_sealed(kenc).decode("utf-8"))
                    if isinstance(data, dict) and data.get("k"):
                        out.append(str(data["k"]))
                except Exception:
                    continue
    except Exception:
        pass
    return out


# v3.4.5: дебаунс записи истории — вместо перезаписи файла чата на каждое
# сообщение (сериализация+шифрование+запись до 500 строк) копим грязные чаты
# в памяти и сбрасываем раз в HIST_DEBOUNCE секунд, на presence-тике и при выходе.
_HIST_PENDING = {}
_HIST_FLUSH_AT = [0.0]
HIST_DEBOUNCE = 5.0


def hist_mark_dirty(key, messages):
    # v3.5.13: pending и гейт flush под _HIST_LOCK — hist_mark_dirty зовут и
    # сетевые потоки, и UI-тик. Раньше flush мог забрать ключ между items=list()
    # и clear() в другом потоке (потеря записи) и двое писали в один conn
    # одновременно ("database is locked" на телефоне).
    with _HIST_LOCK:
        _HIST_PENDING[key] = messages
        due = time.time() - _HIST_FLUSH_AT[0] >= HIST_DEBOUNCE
    if due:
        hist_flush()


def hist_flush():
    # v3.5.13: срез pending под блокировкой, сами записи — уже после её
    # отпускания (_hist_put внутри берёт тот же RLock — дедлока нет).
    with _HIST_LOCK:
        _HIST_FLUSH_AT[0] = time.time()
        if not _HIST_PENDING:
            return
        items = list(_HIST_PENDING.items())
        _HIST_PENDING.clear()
    for key, messages in items:
        save_history_entry(key, messages)


def delete_history_entry(key):
    # v3.5.13: pop из pending — под _HIST_LOCK (может прийти из любого потока)
    with _HIST_LOCK:
        _HIST_PENDING.pop(key, None)
    conn = _hist_conn()
    if conn is not None:
        try:
            cid = _hist_id(key)
            with _HIST_LOCK:
                conn.execute("DELETE FROM hist WHERE chat=?", (cid,))
                conn.execute("DELETE FROM hist_meta WHERE cid=?", (cid,))
                conn.execute("DELETE FROM hist_chats WHERE cid=?", (cid,))
                conn.commit()
                # v3.5.13: и выселение памяти чата — под тем же замком
                _HIST_MEM.pop(cid, None)
        except Exception:
            pass
    try:
        os.remove(_hist_path(key))
    except OSError:
        pass
    try:
        hist = load_store(HISTORY_PATH, {})
        if key in hist:
            hist.pop(key, None)
            save_store(HISTORY_PATH, hist)
    except Exception:
        pass


def trim_history(messages):
    if len(messages) > 500:
        del messages[:len(messages) - 500]

# ----------------------------------------------------------------------
# ЗВУК: захват/воспроизведение + HD Voice (16 кГц PCM)
# ----------------------------------------------------------------------