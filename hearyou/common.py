# КОНСТАНТЫ И УТИЛИТЫ
# ----------------------------------------------------------------------
# -*- coding: utf-8 -*-
# HEARYOU — общие константы, пути и утилиты. Обновляется редко.


from hashlib import md5
from kivy.clock import Clock
import base64
import hashlib
import hmac
import json
import os
import re
import struct
import sys
import threading
import time
VERSION = "3.5.85"

PROTO = "hearyou/v1"
NICK_RE = re.compile(r"^[a-z0-9_-]{3,20}$")
BASE_PORT = 48160
IP_RE = re.compile(r"^\d{1,3}(?:\.\d{1,3}){3}$")
HUNT_TIMEOUT = 300.0
HUNT_POLL = 2.0
HUNT_DIAL_EVERY = 15.0
def stream_xor(key, data):
    # v3.3.0: XOR крупными int вместо побайтового цикла — ~x2 на мегабайтах
    # (файлы, ГС; дальше упирается в HMAC блоков). Результат байт-в-байт
    # идентичен старой реализации.
    out = bytearray()
    ctr = 0
    i = 0
    n = len(data)
    while i < n:
        block = hmac.new(key, struct.pack(">Q", ctr), hashlib.sha256).digest()
        chunk = data[i:i + 32]
        m = len(chunk)
        out += (int.from_bytes(chunk, "big")
                ^ int.from_bytes(block[:m], "big")).to_bytes(m, "big")
        i += 32
        ctr += 1
    return bytes(out)
DEDUPE_SEC = 120.0
PRESENCE_TTL = 150.0          # v3.4.7: >3 пропущенных presence-тика (45 с) = офлайн
ADDR_RE = re.compile(r"^([A-Za-z0-9._-]+):(\d{1,5})$")

# v3.4.18: все данные хранятся рядом с исполняемым файлом (портативный режим);
# если папка скрипта недоступна для записи (Program Files и т.п.) — фолбэк на домашнюю
# v3.4.19: в сборке PyInstaller (onefile) __file__ указывает на временный
# каталог распаковки — данные должны лежать рядом с самим exe
if getattr(sys, "frozen", False):
    _SCRIPT_DIR = os.path.dirname(os.path.abspath(sys.executable))
    # v3.5.39: read-only ресурсы (call.png, icon.ico), вшитые в exe через --add-data,
    # лежат во временном каталоге распаковки; данные по-прежнему рядом с exe
    _RESOURCE_DIR = getattr(sys, "_MEIPASS", _SCRIPT_DIR)
else:
    # пакетная сборка: данные лежат рядом с точкой входа (main.py / Pydroid)
    _entry = sys.argv[0] if (sys.argv and sys.argv[0]) else __file__
    _SCRIPT_DIR = os.path.dirname(os.path.abspath(_entry)) or \
        os.path.dirname(os.path.abspath(__file__))
    _RESOURCE_DIR = _SCRIPT_DIR
_LEGACY_HOME = os.path.expanduser("~")


def _dir_writable(d):
    try:
        if not os.path.isdir(d):
            os.makedirs(d, exist_ok=True)
        probe = os.path.join(d, ".hy_write_probe")
        with open(probe, "w"):
            pass
        os.remove(probe)
        return True
    except Exception:
        return False


if _dir_writable(_SCRIPT_DIR):
    DATA_HOME = _SCRIPT_DIR
else:
    DATA_HOME = _LEGACY_HOME


def _migrate_legacy_data():
    if DATA_HOME == _LEGACY_HOME:
        return
    import shutil
    names = ("hearyou.json", "hearyou_peers.json", "hearyou_secret.bin",
             "hearyou_avatar.jpg", "hearyou_history.json", "hearyou_history",
             ".hearyou_id", "hearyou_voice", "hearyou_outbox.bin",
             "hearyou_files", "hearyou_diag.txt", "hearyou_error.txt")
    for name in names:
        src = os.path.join(_LEGACY_HOME, name)
        dst = os.path.join(DATA_HOME, name)
        try:
            if os.path.exists(src) and not os.path.exists(dst):
                shutil.move(src, dst)
        except Exception:
            pass


_migrate_legacy_data()

HOME = DATA_HOME
CONFIG_PATH = os.path.join(DATA_HOME, "hearyou.json")
# v3.5.58: сторож запуска — файл-флаг «приложение сейчас запускается». Если при
# старте флаг ещё стоит, значит прошлый запуск упал/завис — следующий старт
# идёт в аварийном режиме (битая аватарка сбрасывается, приложение открывается)
BOOT_STATE_PATH = os.path.join(DATA_HOME, "boot_state.json")
PEERS_PATH = os.path.join(DATA_HOME, "hearyou_peers.json")
SECRET_PATH = os.path.join(DATA_HOME, "hearyou_secret.bin")
AVATAR_PATH = os.path.join(DATA_HOME, "hearyou_avatar.jpg")
# v3.5.59: расшифрованная копия аватарки для текстуры — Kivy грузит из файла,
# а не из BytesIO (на Android путь через память при сбое роняет приложение
# нативно, без traceback)
AVATAR_TEX_PATH = os.path.join(DATA_HOME, "hearyou_avatar_tex.jpg")
# v3.5.56: plaintext-кэш GIF-аватара рядом с данными — Kivy крутит анимацию
# только из реального файла (BytesIO для GIF-лоадера не работает)
AVATAR_GIF_PATH = os.path.join(DATA_HOME, "hearyou_avatar_anim.gif")
# v3.5.71: маркер «идёт загрузка аватарки при старте». Если приложение умерло
# ПРИ загрузке (native-краш try/except не ловит), маркер остаётся — на следующем
# старте аватарка отключается, чтобы приложение вообще запустилось.
AVATAR_LOAD_MARKER = os.path.join(DATA_HOME, "hearyou_avload.marker")
HISTORY_PATH = os.path.join(DATA_HOME, "hearyou_history.json")
HISTORY_DIR = os.path.join(DATA_HOME, "hearyou_history")
HISTORY_DB = os.path.join(DATA_HOME, "hearyou_history.db")   # v3.5.5
IDENT_DIR = os.path.join(DATA_HOME, ".hearyou_id")
VOICE_DIR = os.path.join(DATA_HOME, "hearyou_voice")
OUTBOX_PATH = os.path.join(DATA_HOME, "hearyou_outbox.bin")

# v3.2.4: передача файлов
FILE_PREFIX = "[Ф] "            # маркер файла в истории (как ГС)
FILE_DIR = os.path.join(DATA_HOME, "hearyou_files")

# v3.5.49: на Android по умолчанию принимаем файлы в ОБЩЕЕ хранилище
# (Download/HearYou/files), как это было в Pydroid-монолите: там DATA_HOME был
# рядом со скриптом на общей памяти и ЛЮБОЙ файловый менеджер/просмотрщик открывал
# принятые файлы. Приватная папка /data/data/... другим приложениям недоступна —
# отсюда «файлы битые». Разрешение WRITE_EXTERNAL_STORAGE запрашивается в main.py;
# если его нет/память недоступна — молча остаёмся в приватной папке.
_FILE_DIR_PUB = "/storage/emulated/0/Download/HearYou/files"

# v3.5.52: приватная папка, зафиксированная на момент импорта. FILE_DIR — глобальная
# ПЕРЕМЕННАЯ (ensure_file_dir() переключает её на общее хранилище), поэтому после
# перезапуска, ДО первой передачи в этой сессии, file_final_path() смотрел в приватную
# папку, а файлы лежат в Download/HearYou/files — отсюда «Не получен» в истории.
_FILE_DIR_PRIV = os.path.join(DATA_HOME, "hearyou_files")


def file_find_local(ts, name):
    """v3.5.52: найти ПРИНЯТЫЙ файл на диске независимо от того, куда указывает
    текущая FILE_DIR (общая/приватная папка). Отрисовка истории, превью и открытие
    файлов после перезапуска обязаны искать в обоих местах. Возвращает путь или "."""
    name = str(name or "")
    if not name:
        return ""
    fname = "%d_%s" % (file_fid(ts), name)
    for d in (FILE_DIR, _FILE_DIR_PRIV, _FILE_DIR_PUB):
        try:
            p = os.path.join(d, fname)
            if os.path.isfile(p):
                return p
        except Exception:
            pass
    return ""


def ensure_file_dir():
    """v3.5.49: вернуть актуальный FILE_DIR, на Android перед приемом файла
    пер-проверяем доступ к общему хранилищу (разрешение могло появиться после
    старта — тогда переключаемся на Download/HearYou/files глобально)."""
    global FILE_DIR
    if FILE_DIR != _FILE_DIR_PUB:
        try:
            os.makedirs(_FILE_DIR_PUB, exist_ok=True)
            probe = os.path.join(_FILE_DIR_PUB, ".hy_probe")
            with open(probe, "w"):
                pass
            os.remove(probe)
            FILE_DIR = _FILE_DIR_PUB
        except Exception:
            pass   # нет разрешения / scoped storage — остаёмся в приватной папке
    try:
        os.makedirs(FILE_DIR, exist_ok=True)
    except Exception:
        pass
    return FILE_DIR


FILE_SENT_PATH = os.path.join(FILE_DIR, "sent.json")
FILE_CHUNK = 32 * 1024          # байт сырых данных в одном пакете
                                # v3.5.34: 48К -> 32К — мельче пакеты: меньше
                                # нагрузка на публичный брокер за раз, меньше
                                # «радиус поражения» одного потерянного пакета
FILE_PACE_P2P = 0.02            # пауза между пакетами (прямой канал)
FILE_PACE_MQTT = 0.06           # пауза между пакетами (ретранслятор)
FILE_ACK_EVERY = 8              # подтверждение каждые N пакетов
FILE_MAX = 200 * 1024 * 1024    # предел размера файла
FILE_OFFER_TIMEOUT = 90.0       # столько ждём ответа на предложение

# v3.5.33: надёжная передача файлов — окно по квитанциям, ретраи чанков,
# докачка по тому же fid, автопродолжение упавшего при онлайне пира
FILE_WIN_START = 16             # стартовое окно неподтверждённых чанков
FILE_WIN_MIN = 8                # минимальное окно (плохая сеть)
FILE_WIN_MAX = 48               # максимальное окно (< PUBACK_INFLIGHT_MAX)
FILE_WIN_STALL = 5.0            # нет квитанций N сек — режем окно вдвое
FILE_DEAD_T = 120.0             # квитанций нет вовсе N сек — пир исчез, fail
FILE_CHUNK_TRIES = 90           # попыток отправить один чанк (90 x 2 c = 3 мин)
FILE_RETRY_PAUSE = 2.0          # пауза между попытками отправки чанка
FILE_AUTO_RETRY = 2             # автоповторов упавшего файла при онлайне пира
FILE_RX_IDLE_T = 600.0          # приёмник: 10 мин без чанков — тишина, стоп

# v3.2.7: надёжность QoS 1 и защита от флуда
PUBACK_TIMEOUT = 3.0            # сколько ждём PUBACK от брокера (QoS 1)
PUBACK_TRIES = 3                # попыток отправки до признания потери
PUBACK_INFLIGHT_MAX = 64        # максимум неподтверждённых пакетов в памяти
MSG_FAIL_TIMEOUT = 10.0         # v3.5.23: секунд без квитанции «доставлено»,
                                # прежде чем сообщение считается недоставленным
RATE_LIMITS = {                 # токен-бакет входящих пакетов на пир
    "raw": (120.0, 360.0),      # до расшифровки (защита CPU)
    "msg": (20.0, 60.0),
    "voice": (60.0, 180.0),
    "file": (100.0, 300.0),
}
FILE_IMG_EXT = (".jpg", ".jpeg", ".png", ".gif", ".webp", ".bmp")
FILE_VID_EXT = (".mp4", ".mkv", ".webm", ".avi", ".mov", ".3gp")
FILE_AUD_EXT = (".mp3", ".m4a", ".aac", ".ogg", ".flac", ".wav")
FILE_MEDIA_EXT = FILE_VID_EXT + FILE_AUD_EXT
FILE_MIME = {".mp4": "video/mp4", ".mkv": "video/x-matroska",
             ".webm": "video/webm", ".avi": "video/x-msvideo",
             ".mov": "video/quicktime", ".3gp": "video/3gpp",
             ".mp3": "audio/mpeg", ".m4a": "audio/mp4",
             ".aac": "audio/aac", ".ogg": "audio/ogg",
             ".flac": "audio/flac", ".wav": "audio/x-wav",
             ".pdf": "application/pdf", ".txt": "text/plain"}

# v2.7.0: голосовые сообщения (ГС)
VM_PREFIX = "\U0001f399"       # эмодзи-маркер ГС в истории
VM_RATE = 8000                 # ГС храним/шлём как 8 кГц моно int16
VM_MAX_SEC = 60.0              # максимум записи, сек
VM_MIN_SEC = 0.7               # короче — выбрасываем
VM_RELAY_LIMIT = 900000        # предел base64-размера для реле
VM_BARS = 28                   # столбиков в волне ГС (как в Telegram)
VM_BAR_ON = (0.2902, 0.8706, 0.5020, 1.0)   # v3.5.25: проигранная часть
                                            # волны — зелёная, как в ТГ (#4ADE80)
VM_BAR_OFF = (1, 1, 1, 0.32)   # непроигранная часть волны
VMV_MAX_SEC = 15.0             # v3.5.26: максимум секунд кружка
                               # (видеосообщение, как в ТГ)
VMV_MAX_FRAMES = 150           # v3.5.26: предел кадров кружка
                               # (10 к/с * 15 с)

ACCENT = (0.4863, 0.4196, 0.9412, 1.0)   # #7C6BF0 фиолетовый primary
OK = "#4ade80"                           # GREEN #4ADE80 (success/online)
BAD = "#f87171"                          # RED #F87171 (danger)
WARN = "#fbbf24"                         # WARN #FBBF24 (нестабильно)
MUTED = "#8a92a2"                        # TXT_MUTED #8A92A2
FG = "#e7eaef"                           # TXT #E7EAEF
ACCENT_BTN = (0.4863, 0.4196, 0.9412, 1)  # #7C6BF0 primary — общий с дизайн-системой


# ---------------------------------------------------------------- утилиты

def boot_state_read():
    """v3.5.58: читать сторожевой флаг запуска (обычный json, не шифрованный)."""
    try:
        with open(BOOT_STATE_PATH, "r", encoding="utf-8") as f:
            return json.load(f) or {}
    except Exception:
        return {}


def boot_state_write(state):
    """v3.5.58: записать сторожевой флаг запуска."""
    try:
        with open(BOOT_STATE_PATH, "w", encoding="utf-8") as f:
            json.dump(state, f)
    except Exception:
        pass


# v3.5.67: зеркальная копия логов в общей папке Download (там её видно любым
# проводником и можно прислать, даже если приложение больше не запускается).
# Только на Android; на Android 11+ запись может не пройти (scoped storage) —
# тогда молча пропускаем.
try:
    from kivy.utils import platform as _KY_PLATFORM_COMMON
except Exception:
    _KY_PLATFORM_COMMON = ""
_LOG_MIRROR_ON = (_KY_PLATFORM_COMMON == "android")
LOG_MIRROR_DIR = "/storage/emulated/0/Download/hearyou_logs"


def debug_log(fname, msg):
    """v3.5.58: строка с временем в журнал в DATA_HOME (для разбора падений).
    Файл не растёт бесконечно — больше 64 КБ начинается заново.
    v3.5.67: та же строка дублируется в Download/hearyou_logs (если доступна) —
    раньше логи жили только в приватной папке приложения и были недостижимы,
    когда приложение не запускалось."""
    from time import strftime
    _line = strftime("[%H:%M:%S] ") + str(msg).rstrip() + "\n"
    # v3.5.68: зеркала логов (только Android), по очереди, с кэшем неудач:
    #  1) прямой путь Download/hearyou_logs (Android 10 и ниже, legacy storage);
    #  2) MediaStore.Downloads (Android 10+, без разрешений, видно в проводнике);
    #  3) Android/data/org.hearyou.hearyou/files/hearyou_logs — ВСЕГДА доступен
    #     приложению и виден с ПК по USB.
    global _MIRROR_FAILS
    for d in (DATA_HOME,) + _mirror_dirs():
        try:
            p = os.path.join(d, fname)
            try:
                if os.path.isfile(p) and os.path.getsize(p) > 65536:
                    os.remove(p)
            except Exception:
                pass
            if d != DATA_HOME and not os.path.isdir(d):
                os.makedirs(d)
            with open(p, "a", encoding="utf-8") as f:
                f.write(_line)
            _MIRROR_FAILS[d] = False
        except Exception:
            _MIRROR_FAILS[d] = True
    if _LOG_MIRROR_ON:
        try:
            from hearyou import andstore
            andstore.ms_append(fname, _line)
        except Exception:
            pass


_MIRROR_FAILS = {}


def _mirror_dirs():
    """v3.5.68: внешние папки-зеркала (Android; зафейлившиеся не повторяем)."""
    if not _LOG_MIRROR_ON:
        return ()
    out = []
    if not _MIRROR_FAILS.get(LOG_MIRROR_DIR):
        out.append(LOG_MIRROR_DIR)
    ad = "/storage/emulated/0/Android/data/org.hearyou.hearyou/files/hearyou_logs"
    if not _MIRROR_FAILS.get(ad):
        out.append(ad)
    return tuple(out)


def load_json(path, default):
    try:
        with open(path, encoding="utf-8") as fp:
            return json.load(fp)
    except Exception:
        return default


def save_json(path, data):
    try:
        tmp = path + ".tmp"
        with open(tmp, "w", encoding="utf-8") as fp:
            json.dump(data, fp, ensure_ascii=False)
        os.replace(tmp, path)
    except Exception:
        pass


# ---------------------------------------------------------------- хранилище
# v3.2.5: история чатов, список пиров и аватар шифруются на диске случайным
# 32-байтным ключом из ~/.hearyou_id/store.key (chmod 600). Старые открытые
# файлы читаются и автоматически переписываются шифрованными при первой записи.
STORE_MAGIC = b"HYEN1"
_store_key_cache = None


def store_key():
    global _store_key_cache
    if _store_key_cache is not None:
        return _store_key_cache
    os.makedirs(IDENT_DIR, exist_ok=True)
    kp = os.path.join(IDENT_DIR, "store.key")
    try:
        with open(kp, "rb") as fp:
            k = fp.read()
        if len(k) != 32:
            raise ValueError
    except Exception:
        k = os.urandom(32)
        with open(kp, "wb") as fp:
            fp.write(k)
        try:
            os.chmod(kp, 0o600)
        except Exception:
            pass
    _store_key_cache = k
    return k


def seal_bytes(data):
    return STORE_MAGIC + stream_xor(store_key(), data)


def open_sealed(raw):
    if raw.startswith(STORE_MAGIC):
        return stream_xor(store_key(), raw[len(STORE_MAGIC):])
    return raw


def load_store(path, default):
    try:
        with open(path, "rb") as fp:
            return json.loads(open_sealed(fp.read()).decode("utf-8"))
    except Exception:
        return default


def save_store(path, data):
    try:
        tmp = path + ".tmp"
        with open(tmp, "wb") as fp:
            fp.write(seal_bytes(
                json.dumps(data, ensure_ascii=False).encode("utf-8")))
        os.replace(tmp, path)
    except Exception:
        pass


def read_enc_file(path):
    try:
        with open(path, "rb") as fp:
            return open_sealed(fp.read())
    except Exception:
        return b""


def write_enc_file(path, data):
    with open(path, "wb") as fp:
        fp.write(seal_bytes(data))


def esc(text):
    return (str(text).replace("&", "&amp;")
            .replace("[", "&bl;").replace("]", "&br;"))


REKEY_SEC = 6 * 3600           # v3.3.0: период ре-рукопожатия DH (ротация ключа)


def packet_mac(key, b64_body, seq):
    """v3.3.0: Encrypt-then-MAC. HMAC ключа сессии над шифротекстом и номером
    пакета. Атакующий на пути (брокер) не может незаметно подменить байты."""
    return hmac.new(
        key,
        b"hymac1|" + str(b64_body or "").encode("utf-8")
        + b"|" + str(int(seq or 0)).encode("utf-8"),
        hashlib.sha256).hexdigest()[:32]


def replay_ok(rx, nick, seq):
    """v3.3.0: replay-защита. Отправитель нумерует пакеты монотонно (поле "n",
    в MAC), получатель помнит последний принятый номер: любой повтор — даже
    спустя часы после дедуп-окна — отбрасывается. Дубликаты QoS 1 тоже
    отсекаются здесь. Пакеты без "n" (старые версии) пропускаются."""
    try:
        seq = int(seq)
    except Exception:
        return True
    if seq <= 0:
        return True
    last = rx.get(nick, 0)
    if seq > last:
        rx[nick] = seq
        return True
    return False


def prune_seen(d, now=None):
    """v3.2.7: чистка дедуп-кэша. Старше DEDUPE_SEC — вон; при переполнении
    удаляем старую половину (раньше кэш чистился ЦЕЛИКОМ и после чистки
    дубли QoS 1 приходили повторно)."""
    if now is None:
        now = time.time()
    keep = {k: t for k, t in d.items() if now - t < DEDUPE_SEC}
    if len(keep) > 2000:
        items = sorted(keep.items(), key=lambda kv: kv[1])
        keep = dict(items[len(items) // 2:])
    return keep


# Kivy без emoji-шрифта: квадраты вместо эмодзи. Заменяем частые на текстовые
# смайлы, остальные убираем, чтобы вместо них не рисовались пустые квадраты.
_EMOJI_MAP = {
    "\U0001F600": ":-)", "\U0001F601": ":-D", "\U0001F602": ":-D",
    "\U0001F603": ":-)", "\U0001F604": ":-)", "\U0001F605": ":-)",
    "\U0001F606": ":-D", "\U0001F609": ";-)", "\U0001F60A": ":-)",
    "\U0001F60C": ":-)", "\U0001F60D": "<3", "\U0001F60F": ":-)",
    "\U0001F612": ":-|", "\U0001F614": ":-(", "\U0001F618": ":-*",
    "\U0001F621": ">:-( ", "\U0001F622": ":'(", "\U0001F625": ":-(",
    "\U0001F62D": ":'(", "\U0001F632": ":-O", "\U0001F634": "zZZ",
    "\U0001F60E": "8-)", "\U0001F44D": "+1", "\U0001F44E": "-1",
    "\U0001F44B": "hi", "\U0001F64F": "+1", "\u2764": "<3",
}


def clean_text(text):
    if not text:
        return text
    out = []
    for ch in text:
        rep = _EMOJI_MAP.get(ch)
        if rep is not None:
            out.append(rep)
            continue
        o = ord(ch)
        if (0x1F000 <= o <= 0x1FAFF or 0x2600 <= o <= 0x27BF
                or 0x2B00 <= o <= 0x2BFF
                or o in (0xFE0F, 0x200D, 0x20E3)):
            continue
        out.append(ch)
    return "".join(out)


# v3.5.30: ссылки в тексте сообщений — [ref]...[/ref] + открытие браузером ОС
URL_RE = re.compile(r"(https?://[^\s]+|www\.[^\s]+)", re.IGNORECASE)
_URL_TRAIL = ".,;:!?)'\""


def _markup_unesc(s):
    """Обратное esc() для ref-значений: &amp; -> &, &bl; -> [, &br; -> ]."""
    return (str(s).replace("&amp;", "&")
            .replace("&bl;", "[").replace("&br;", "]"))


def _hex_of(col):
    """rgba-кортеж -> строка #rrggbb (для [color=...] в разметке)."""
    return "#%02x%02x%02x" % (max(0, min(255, int(round(col[0] * 255)))),
                              max(0, min(255, int(round(col[1] * 255)))),
                              max(0, min(255, int(round(col[2] * 255)))))


def link_markup(body):
    """Заворачивает URL в [ref=URL][color=ACCENT][u]URL[/u][/color][/ref].
    body — уже esc()-нутый текст (разметка безопасна). Хвостовые знаки
    препинания (. , ; : ! ?) ' ") остаются вне ссылки."""
    if not body:
        return body
    low = body.lower()
    if "http" not in low and "www." not in low:
        return body
    out = []
    pos = 0
    for m in URL_RE.finditer(body):
        s, e = m.span()
        url = m.group(0)
        trail = ""
        while url and url[-1] in _URL_TRAIL:
            trail = url[-1] + trail
            url = url[:-1]
        if not url:
            continue
        out.append(body[pos:s])
        out.append("[ref=" + url + "][color=" + _hex_of(ACCENT_BTN)
                   + "][u]" + url + "[/u][/color][/ref]" + trail)
        pos = e
    out.append(body[pos:])
    return "".join(out)


def open_url_external(url):
    """v3.5.30: открыть ссылку из сообщения средствами ОС.
    ПК: webbrowser; Android: Intent ACTION_VIEW."""
    url = str(url or "").strip()
    if not url:
        return
    if not re.match(r"^[a-zA-Z][a-zA-Z0-9+.-]*://", url):
        url = "https://" + url
    try:
        from jnius import autoclass
        Intent = autoclass("android.content.Intent")
        Uri = autoclass("android.net.Uri")
        it = Intent(Intent.ACTION_VIEW, Uri.parse(url))
        it.addFlags(0x10000000)  # FLAG_ACTIVITY_NEW_TASK
        autoclass("org.kivy.android.PythonActivity") \
            .mActivity.startActivity(it)
        return
    except Exception:
        pass
    try:
        import webbrowser
        webbrowser.open(url)
    except Exception:
        pass


# ------------------------------------------------- v3.5.32: Android-фон

_BG_NOTIFY_ID = 4321
_BG_CHANNEL_ID = "hearyou_bg"
_BG_STOP_ACTION = "ru.hearyou.BACKGROUND_STOP"
_BG_RECEIVER = [None]      # держим ссылку, чтобы GC не собрал приёмник


def _bg_notify_start():
    """Android: постоянное уведомление «HEARYOU работает в фоне» с кнопкой
    СТОП. Тап по уведомлению открывает приложение, СТОП — завершает процесс
    (уведомление при этом снимается само)."""
    try:
        from jnius import autoclass, PythonJavaClass, java_method
    except Exception:
        return False   # не Android — фоновое уведомление не нужно
    act = autoclass("org.kivy.android.PythonActivity").mActivity
    Intent = autoclass("android.content.Intent")
    IntentFilter = autoclass("android.content.IntentFilter")
    PendingIntent = autoclass("android.app.PendingIntent")
    NotificationManager = autoclass("android.app.NotificationManager")
    Builder = autoclass("android.app.Notification$Builder")
    nm = act.getSystemService("notification")
    try:   # канал уведомлений (Android 8+)
        ch = autoclass("android.app.NotificationChannel")(
            _BG_CHANNEL_ID, "HEARYOU фон", NotificationManager.IMPORTANCE_LOW)
        ch.setDescription("HEARYOU работает в фоне")
        nm.createNotificationChannel(ch)
    except Exception:
        pass
    flags = 0x04000000 | 0x08000000   # FLAG_IMMUTABLE | FLAG_UPDATE_CURRENT

    class _StopRcv(PythonJavaClass):
        __javainterfaces__ = ["android/content/BroadcastReceiver"]

        @java_method("(Landroid/content/Context;Landroid/content/Intent;)V")
        def onReceive(self, ctx, it):
            Clock.schedule_once(lambda dt: _bg_stop_app(), 0)

    rcv = _StopRcv()
    flt = IntentFilter(_BG_STOP_ACTION)
    try:
        act.registerReceiver(rcv, flt)
    except Exception:
        # Android 14+ (targetSdk 34): требуется флаг экспортируемости
        act.registerReceiver(rcv, flt, 4)   # RECEIVER_NOT_EXPORTED
    _BG_RECEIVER[0] = rcv

    stop_it = Intent(_BG_STOP_ACTION)
    stop_it.setPackage(act.getPackageName())
    stop_pi = PendingIntent.getBroadcast(act, 0, stop_it, flags)

    try:
        b = Builder(act, _BG_CHANNEL_ID)
    except Exception:
        b = Builder(act)   # Android < 8: канал не нужен
    b.setContentTitle("HEARYOU")
    b.setContentText("Работает в фоне")
    b.setSmallIcon(act.getApplicationInfo().icon)
    b.setOngoing(True)
    try:
        li = act.getPackageManager() \
                .getLaunchIntentForPackage(act.getPackageName())
        if li is not None:
            b.setContentIntent(PendingIntent.getActivity(act, 1, li, flags))
    except Exception:
        pass
    b.addAction(0, "СТОП", stop_pi)
    nm.notify(_BG_NOTIFY_ID, b.build())
    return True


def _bg_notify_cancel():
    """Снять фоновое уведомление (штатный выход из приложения)."""
    _BG_RECEIVER[0] = None
    try:
        from jnius import autoclass
        act = autoclass("org.kivy.android.PythonActivity").mActivity
        nm = act.getSystemService("notification")
        nm.cancel(_BG_NOTIFY_ID)
    except Exception:
        pass


def _bg_stop_app():
    """СТОП из уведомления: снять уведомление и завершить приложение."""
    _bg_notify_cancel()
    try:
        from kivy.base import stopTouchApp
        stopTouchApp()
    except Exception:
        pass
    # страховка: если run-loop не завершился — снимаем процесс принудительно
    import threading as _th

    def _kill():
        time.sleep(2.0)
        os._exit(0)

    _th.Thread(target=_kill, daemon=True).start()


def short_id(pid):
    return pid[:8] if pid else ""


def short_path(path):
    if os.name != "nt":
        return path
    try:
        os.makedirs(path, exist_ok=True)
        import ctypes
        buf = ctypes.create_unicode_buffer(512)
        if ctypes.windll.kernel32.GetShortPathNameW(path, buf, 512) and buf.value:
            return buf.value
    except Exception:
        pass
    return path

# ----------------------------------------------------------------------
# MQTT-РЕТРАНСЛЯТОР (путь как у Linda)
# ----------------------------------------------------------------------

# ---------------------------------------------------------------- v3.1.x: общие помощники профиля/файлов (вынесены из дизайн-системы)

def my_prof_payload():
    """v3.1.0: своё фото+описание для синхронизации профиля с пиром."""
    bio = str(load_json(CONFIG_PATH, {}).get("bio") or "")[:600]
    av = b""
    try:
        av = read_enc_file(AVATAR_PATH)[:200000]
    except Exception:
        av = b""
    if len(av) > 120000:
        av = b""
    return {"h": md5(bio.encode("utf-8") + av).hexdigest(),
            "bio": bio,
            "av": base64.b64encode(av).decode("ascii") if av else ""}


def _row_ts(r):
    """v3.1.9: ts строки истории ([text, mine, system, ts]) как float."""
    try:
        return float(r[3])
    except Exception:
        return 0.0


def human_size(n):
    """0 -> '0 Б', 1536 -> '1.5 КБ', 5 МБ -> '5.0 МБ'."""
    try:
        n = float(n)
    except Exception:
        n = 0.0
    if n < 1024:
        return "%d Б" % int(n)
    for unit in ("КБ", "МБ", "ГБ"):
        n /= 1024.0
        if n < 1024 or unit == "ГБ":
            return "%.1f %s" % (n, unit)
    return "%.1f ГБ" % n


def file_marker(name, size):
    """Маркер файла в истории: '[Ф] имя · 1.2 МБ'."""
    return FILE_PREFIX + name + " · " + human_size(size)


def file_parse(text):
    """'[Ф] имя · 1.2 МБ' -> ('имя', '1.2 МБ'); не файл -> ('', '')."""
    t = str(text or "")
    if not t.startswith(FILE_PREFIX):
        return "", ""
    rest = t[len(FILE_PREFIX):]
    if " · " not in rest:
        return rest.strip(), ""
    name, sz = rest.rsplit(" · ", 1)
    return name.strip(), sz.strip()


def file_disp_name(name, maxchars=26):
    """Имя для пузыря: середина длинного имени заменяется многоточием."""
    name = str(name or "")
    if len(name) <= maxchars:
        return name
    ext = os.path.splitext(name)[1]
    stem = name[:len(name) - len(ext)] or name
    head = max((maxchars - 1 - len(ext)) // 2, 3)
    tail = max(maxchars - 1 - len(ext) - head, 3)
    return stem[:head] + "…" + stem[len(stem) - tail:] + ext


def file_fid(ts):
    try:
        return int(round(float(ts) * 1000.0))
    except Exception:
        return int(time.time() * 1000.0)


def file_final_path(ts, name):
    """Итоговый путь файла у получателя: ~/hearyou_files/<fid>_<имя>."""
    return os.path.join(FILE_DIR, "%d_%s" % (file_fid(ts), name))


# v3.4.5: миниатюры для превью — полное 12 Мп фото это ~48 МБ RGBA-текстуры,
# а текстуры >4096px на части Android вообще не создаются. Рисуем уменьшенную
# копию (PIL, кэш в ~/hearyou_files/.thumbs); нет PIL — как раньше, целиком.
IMG_THUMB_MAX = 640
HIST_PAGE = 100          # v3.4.5: сколько пузырей ленты строим за раз
_THUMB_PIL = [None]
