# -*- coding: utf-8 -*-
# HEARYOU v1.9.0 — звук для звонков: захват/воспроизведение; v2.1 — HD Voice
# (16 кГц, сырой int16 PCM, без кодека).
#
#   ПК:      pip install sounddevice
#   Android: pyjnius уже есть в Pydroid 3; дай Pydroid доступ к микрофону
#            в настройках Android.
#
# ГЛАВНОЕ ИЗМЕНЕНИЕ v1.9.0 («как по телефону, без прерываний»):
# воспроизведение больше НИКОГДА не останавливается и не ждёт сеть.
# Есть непрерывный выход (_VoiceOut):
#   • сеть кладёт голос в очередь (push), плеер тянет кадры строго по такту;
#   • если кадр не успел прибыть — НЕ тишина и НЕ пауза, а PLC: последний
#     кадр повторяется с затуханием (до 4 кадров = 80 мс), потом мягкая
#     тишина; слух воспринимает это как «шум ветка», а не как провал;
#   • джиттер-буфер АДАПТИВНЫЙ: после каждого провала запас растёт
#     (+2 кадра, до 800 мс), после ~8 с ровной сети — уменьшается на кадр
#     (до 300 мс), чтобы задержка не разгонялась бесконечно;
#   • захват тоже непрерывный (callback на ПК, фоновый поток на Android),
#     read() выдаёт ровно один кадр 20 мс — такт отправки не плавает.


from kivy.core.window import Window
from kivy.metrics import dp
from kivy.uix.image import Image
import array
import base64
import collections
import importlib
import io
import os
import struct
import sys
import threading
import time
import traceback
import wave
import zlib
from hearyou.compat import _np, opuslib
from hearyou.common import VMV_MAX_FRAMES, VM_BARS, VM_MAX_SEC, VM_PREFIX, VM_RATE, VOICE_DIR, open_sealed, seal_bytes
RATE = 16000             # Гц, моно (HD Voice: широкополосный звук)
CHUNK = 320              # сэмплов в чанке = 20 мс
BYTES_PER_CHUNK = CHUNK * 2
FRAME = BYTES_PER_CHUNK  # кадр звука в БАЙТАХ: 640 байт = 320 сэмплов = 20 мс

JITTER_PRIME = 15        # кадров (300 мс) до старта звука — запас под TCP-«пилу»
JITTER_MAX = 40          # кадров (800 мс) максимум в очереди: больше — разговор
                         # превращается в радиосвязь с запаздыванием
JITTER_TRIM = 8          # v3.5.12: кадров (160 мс) свыше target — начинаем
                         # плавно подрезать очередь (активный контроль задержки)
VOICE_NET_T = 2.0        # v3.5.12: секунд после последнего голоса пира, когда
                         # underrun ещё считается сетевым сбоем (а не тишиной DTX)
SPEEDUP_MAX = 0.02       # v3.5.20: максимум 2% ускорения воспроизведения —
                         # плавное рассасывание очереди вместо подрезки кадров
SPEEDUP_STEP = 0.002     # v3.5.20: +0.2% скорости за каждый кадр выше target

# v2.0.0 «РЕЖИМ ТЕЛЕФОННОЙ ЛИНИИ» — HY-DTX (детектор тишины):
VAD_RMS = 50             # порог RMS: ниже — тишина, голос не передаём.
                         # 320 глушл микрофоны Android в Pydroid (тихий вход),
                         # из-за чего вместо голоса уходил пульс тишины {"v": 0}
VAD_HOLD = 0.3           # сколько секунд держать «речь» после всплеска
DTX_PERIOD = 0.4         # пульс тишины в паузе (с) — кормит сторож связи

# v2.4.0 «ВЕБКА В ЗВОНКЕ»: JPEG-кадры поверх канала «video» (тот же E2E-транспорт, что и голос)
VID_W = 320              # ширина кадра
VID_H = 240              # высота кадра
VID_Q = 55               # качество JPEG: прямой P2P
VID_Q_MQTT = 40          # качество JPEG: через MQTT-релей (экономия трафика)
VID_FPS_P2P = 12         # кадров/с: прямой P2P
VID_FPS_MQTT = 5         # кадров/с: через релей


class AudioError(Exception):
    pass


def _fade(pcm, n):
    """повтор кадра с затуханием 0.8^n (packet loss concealment)."""
    if n <= 1:
        return pcm
    k = 0.8 ** n
    out = array.array("h", pcm)
    for i, v in enumerate(out):
        v = int(v * k)
        out[i] = -32768 if v < -32768 else (32767 if v > 32767 else v)
    return out.tobytes()


def is_phone():
    try:
        return min(Window.width, Window.height) < dp(520)
    except Exception:
        return False


def _ver_ge(v, base):
    try:
        a = tuple(int(x) for x in str(v).split(".")[:3])
        b = tuple(int(x) for x in str(base).split("."))
        return a >= b
    except Exception:
        return False


# v3.4.14 HY-OPUS: битрейт кодека. 24 кбит/с — уверенный голос; при слабой сети
# (lowrate) — 14 кбит/с. Для сравнения: прежний base64-PCM+zlib ≈ 340-430 кбит/с.
_OPUS_BITRATE = 24000
_OPUS_BITRATE_LOW = 14000


def _opus_fec_on(enc):
    """v3.5.20: включаем inband FEC у opuslib-энкодера + стартовый
    packet_loss_perc. Кодек встраивает восстановление потерянного кадра в
    следующий пакет — дешевле и качественнее дублирования кадров целиком.
    Возвращает True, если кодек поддержал оба свойства (в старых сборках
    opuslib сеттеров может не быть — тогда прежнее поведение без FEC)."""
    try:
        enc.inband_fec = True
        enc.packet_loss_perc = 5
        return True
    except Exception:
        return False


def _opus_pack(packets):
    """Склейка Opus-пакетов с 2-байтовым префиксом длины (big-endian)."""
    return b"".join(struct.pack(">H", len(p)) + p for p in packets)


def _opus_unpack(blob):
    """Разбор склейки _opus_pack -> список Opus-пакетов."""
    out = []
    i = 0
    n = len(blob)
    while i + 2 <= n:
        ln = (blob[i] << 8) | blob[i + 1]
        i += 2
        if ln <= 0 or i + ln > n:
            break
        out.append(blob[i:i + ln])
        i += ln
    return out


def _up2(pcm):
    """интерполяция x2 (дублирование сэмплов): 8000 -> 16000 Гц (Android)."""
    n = len(pcm) // 2
    if not n:
        return pcm
    smp = struct.unpack("<%dh" % n, pcm)
    out = []
    for v in smp:
        out.append(v)
        out.append(v)
    return struct.pack("<%dh" % (n * 2), *out)


def _down2(pcm):
    """децимация x2 (усреднение пар): 16000 -> 8000 Гц (Android)."""
    n = len(pcm) // 2
    if n < 2:
        return pcm
    smp = struct.unpack("<%dh" % n, pcm)
    out = [(smp[i] + smp[i + 1]) // 2 for i in range(0, n - 1, 2)]
    return struct.pack("<%dh" % len(out), *out)


# --------------------------------- v2.6.0: DSP-фильтры студийного качества

class HighPassFilter:
    """Однополюсный ФВЧ ~100 Гц: убирает гул сети/ветра/прикосновений."""

    def __init__(self, rate=16000, cutoff=100.0):
        # alpha = RC/(RC+dt): при cutoff=100 Гц, rate=16 кГц -> ~0.962.
        # (коэффициент вида 1/(1+rate/2*pi*fc) — это ФНЧ, он бы ослабил
        # и речь: 1 кГц тон 8000 -> ~120)
        self.alpha = 1.0 / (1.0 + (2.0 * 3.14159265 * cutoff) / rate)
        self.last_in = 0.0
        self.last_out = 0.0

    def process(self, pcm_bytes):
        n = len(pcm_bytes) // 2
        if not n:
            return pcm_bytes
        samples = struct.unpack("<%dh" % n, pcm_bytes)
        out = []
        for x in samples:
            y = self.alpha * (self.last_out + x - self.last_in)
            self.last_in = x
            self.last_out = y
            out.append(max(-32768, min(32767, int(y))))
        return struct.pack("<%dh" % n, *out)


class AGC:
    """Автоусиление: тихий микрофон догоняет громкий (target RMS ~3000)."""

    def __init__(self, target_rms=3000, max_gain=4.0):
        self.target_rms = target_rms
        self.max_gain = max_gain
        self.gain = 1.0

    def process(self, pcm_bytes):
        n = len(pcm_bytes) // 2
        if not n:
            return pcm_bytes
        # v3.4.5: numpy fast path (векторизовано); нет numpy — прежний путь
        if _np is not None:
            try:
                f = _np.frombuffer(pcm_bytes, dtype="<i2").astype(_np.float64)
                rms = float(_np.sqrt(_np.mean(f * f)))
                if rms > 10:
                    desired_gain = self.target_rms / rms
                    self.gain = 0.9 * self.gain + 0.1 * min(desired_gain,
                                                            self.max_gain)
                return _np.clip(f * self.gain, -32768, 32767) \
                    .astype("<i2").tobytes()
            except Exception:
                pass
        samples = struct.unpack("<%dh" % n, pcm_bytes)
        rms = (sum(x * x for x in samples) / n) ** 0.5
        if rms > 10:
            desired_gain = self.target_rms / rms
            self.gain = 0.9 * self.gain + 0.1 * min(desired_gain,
                                                    self.max_gain)
        out = [max(-32768, min(32767, int(x * self.gain))) for x in samples]
        return struct.pack("<%dh" % n, *out)


def soft_clip(pcm_bytes):
    """Мягкий клиппинг: громкие пики хрипят меньше, чем жёсткое срезание."""
    n = len(pcm_bytes) // 2
    if not n:
        return pcm_bytes
    # v3.4.5: numpy fast path; нет numpy — прежний путь
    if _np is not None:
        try:
            f = _np.frombuffer(pcm_bytes, dtype="<i2").astype(_np.float64) \
                / 32768.0
            f = _np.where(f > 0.7, 0.7 + (f - 0.7) * 0.3, f)
            f = _np.where(f < -0.7, -0.7 + (f + 0.7) * 0.3, f)
            return (f * 32768.0).astype("<i2").tobytes()
        except Exception:
            pass
    samples = struct.unpack("<%dh" % n, pcm_bytes)
    out = []
    for x in samples:
        v = x / 32768.0
        if v > 0.7:
            v = 0.7 + (v - 0.7) * 0.3
        elif v < -0.7:
            v = -0.7 + (v + 0.7) * 0.3
        out.append(int(v * 32768.0))
    return struct.pack("<%dh" % n, *out)


# --------------------------------- v2.7.0: голосовые сообщения (ГС)

def vm_marker(dur):
    """Текст-маркер ГС в истории: '🎙 0:07'."""
    try:
        d = int(round(float(dur)))
    except Exception:
        d = 0
    return VM_PREFIX + " %d:%02d" % (d // 60, d % 60)


def vm_path(ts):
    """Файл ГС на диске: ~/hearyou_voice/<ts_мс>.bin (зашифрован HYEN1, v3.4.0)."""
    return os.path.join(VOICE_DIR, "%d.bin" % int(round(float(ts) * 1000.0)))


def vm_path_legacy(ts):
    """Легаси-файл ГС старых версий (открытый wav) — только чтение."""
    return os.path.join(VOICE_DIR, "%d.wav" % int(round(float(ts) * 1000.0)))


def vm_read_wav(ts):
    """Байты wav-контейнера ГС: зашифрованный .bin или легаси .wav."""
    for p, plain in ((vm_path(ts), False), (vm_path_legacy(ts), True)):
        try:
            with open(p, "rb") as fp:
                raw = fp.read()
        except OSError:
            continue
        if plain:
            return raw
        try:
            return open_sealed(raw)
        except Exception:
            continue
    return b""


def vm_save_wav(pcm, ts):
    """Сохраняем 8 кГц моно int16 в зашифрованный wav-контейнер (HYEN1)."""
    try:
        os.makedirs(VOICE_DIR, exist_ok=True)
        buf = io.BytesIO()
        w = wave.open(buf, "wb")
        try:
            w.setnchannels(1)
            w.setsampwidth(2)
            w.setframerate(VM_RATE)
            w.writeframes(pcm)
        finally:
            w.close()
        tmp = vm_path(ts) + ".tmp"
        with open(tmp, "wb") as fp:
            fp.write(seal_bytes(buf.getvalue()))
        os.replace(tmp, vm_path(ts))
    except Exception:
        traceback.print_exc()
        return ""
    return vm_path(ts)


def vm_waveform(pcm, n=VM_BARS):
    """Волна ГС: n нормированных высот столбиков (0.14..1.0) из PCM 8 кГц."""
    m = len(pcm) // 2
    if m <= 0 or n <= 0:
        return None
    smp = array.array("h", pcm[:m * 2])
    if sys.byteorder == "big":
        smp.byteswap()
    per = max(1, m // n)
    out = []
    for i in range(n):
        chunk = smp[i * per:(i + 1) * per]
        if len(chunk) > 400:
            chunk = chunk[::len(chunk) // 400 + 1]
        if not chunk:
            out.append(0.0)
            continue
        acc = 0
        for x in chunk:
            acc += x * x
        out.append((acc / len(chunk)) ** 0.5)
    mx = max(out) or 1.0
    return [max(0.14, min(1.0, v / mx)) for v in out]


def vm_fallback_wave(ts, n=VM_BARS):
    """Волна без файла (пока ГС не докачался): детерминированная из ts."""
    seed = int(abs(float(ts) * 1000.0)) & 0x7FFFFFFF
    out = []
    for _ in range(n):
        seed = (seed * 1103515245 + 12345) & 0x7FFFFFFF
        out.append(0.25 + (seed % 70) / 100.0)
    return out


def vm_load_wave(path, n=VM_BARS):
    """Реальная волна из wav-файла ГС; None если файла/звука нет."""
    try:
        w = wave.open(path, "rb")
        try:
            pcm = w.readframes(w.getnframes())
        finally:
            w.close()
    except Exception:
        return None
    return vm_waveform(pcm, n)


# v3.4.5: LRU-кэш волн ГС — файл <ts>.bin неизменяем, а каждое переключение
# чата раньше расшифровывало все .bin заново (50 ГС = 50 расшифровок).
_VM_WAVE_CACHE = collections.OrderedDict()
_VM_WAVE_CACHE_MAX = 512


def vm_load_wave_ts(ts, n=VM_BARS):
    """Волна из (зашифрованного) файла ГС по ts; None если файла/звука нет."""
    ckey = (round(float(ts), 3), n)
    hit = _VM_WAVE_CACHE.get(ckey)
    if hit is not None:
        _VM_WAVE_CACHE.move_to_end(ckey)
        return list(hit)
    data = vm_read_wav(ts)
    if not data:
        return None
    try:
        w = wave.open(io.BytesIO(data), "rb")
        try:
            pcm = w.readframes(w.getnframes())
        finally:
            w.close()
    except Exception:
        return None
    out = vm_waveform(pcm, n)
    if out:
        try:
            _VM_WAVE_CACHE[ckey] = list(out)
            while len(_VM_WAVE_CACHE) > _VM_WAVE_CACHE_MAX:
                _VM_WAVE_CACHE.popitem(last=False)
        except Exception:
            pass
    return out


# v3.5.44: [0] = True, если проба показала, что чтение через short[] даёт живой звук,
# а через byte[] — ровные нули (у части прошивок pyjnius-копирование byte[] через
# GetByteArrayRegion молча возвращает нули, а GetShortArrayRegion работает).
_MIC_READ_SHORT = [False]
# v3.5.48: третий режим — rec.read(ByteBuffer, bytes, 0): данные приходят прямо
# в java-буфер, pyjnius НЕ маршалит массив поэлементно (самый быстрый путь).
_MIC_READ_BB = [False]

# v3.5.49: победитель прошлой пробы (src, mode, rate, src_name, peaks). Первая запись ГС
# после старта теряла первые ~1-1.5 с речи в пробе (4 источника по ~160 мс + переоткрытие)
# — «не с 0 начинает записывать». Кэш: со второй записи открываем AudioRecord СРАЗУ с
# готовыми параметрами, без пробы — старт мгновенный.
_MIC_CACHE = [None]


def _android_open_mic(autoclass, jb, want_rate):
    """v3.5.41: открывает AudioRecord с ПЕРЕБОРОМ источников, выбирая ЖИВОЙ.

    VOICE_COMMUNICATION на части телефонов возвращает одни нули, пока система
    не считает, что идёт настоящий звонок (симптом: ГС и звонок записываются,
    длительность верная, но там тишина). Поэтому пробуем источники по очереди и меряем у каждого ПИК |s| за ~160 мс
    (v3.5.41): живой микрофон даже в тихой комнате даёт ненулевой шумовой пол,
    мёртвый — ровные нули. Проба v3.5.39 «первый громкий (|s|>150)» ошибалась,
    если в момент записи человек ещё молчит — выбирался мёртвый источник.
    Берём источник с максимальным пиком (при равенстве — по приоритету,
    VOICE_COMMUNICATION последним); пробные записи закрываем, победителя
    переоткрываем. v3.5.42: дополнительно возвращает строку пиков пробы каждого
    источника («VR=312 MIC=45 DEF=0 VC=0») — по ней видно, все ли источники мёртвые
    (ровные нули = микрофон заблокирован системой, а не выбран не тот источник).
    Возвращает (rec|None, rate, src_name, peaks_str).
    """
    AudioRecord = autoclass("android.media.AudioRecord")
    AudioFormat = autoclass("android.media.AudioFormat")
    try:
        AS = autoclass("android.media.MediaRecorder$AudioSource")
        srcs = [("VOICE_RECOGNITION", AS.VOICE_RECOGNITION),
                ("MIC", AS.MIC),
                ("DEFAULT", AS.DEFAULT),
                ("VOICE_COMMUNICATION", AS.VOICE_COMMUNICATION)]
    except Exception:
        srcs = [("VOICE_RECOGNITION", 6), ("MIC", 1),
                ("DEFAULT", 0), ("VOICE_COMMUNICATION", 7)]
    ch = AudioFormat.CHANNEL_IN_MONO
    fmt = AudioFormat.ENCODING_PCM_16BIT
    rate = want_rate
    minb = 0
    for r in (want_rate, want_rate // 2):
        try:
            minb = AudioRecord.getMinBufferSize(r, ch, fmt)
        except Exception:
            minb = 0
        if minb > 0:
            rate = r
            break
    if minb <= 0:
        return None, want_rate, "", ""
    buf = jb.make(FRAME)
    short = {"VOICE_RECOGNITION": "VR", "MIC": "MIC", "DEFAULT": "DEF",
             "VOICE_COMMUNICATION": "VC"}
    marks = {}

    def _open(src):
        # v3.5.50: внутренний буфер AudioRecord ЗАМЕТНО больше кадра (раньше 4 кадра
        # = ~80 мс): пока python-цикл занят (GIL, GC, отрисовка UI), звук копится в
        # java-буфере и НЕ ТЕРЯЕТСЯ. На прошивке пользователя цикл простаивал до 40%
        # времени («read 8.3с» из 15.2с при 8.7с звука) — при буфере 80 мс каждая
        # заминка = потеря звука (ГС «12 сек, слышно 5»). FRAME*20 = 400 мс задел.
        try:
            rec = AudioRecord(src, rate, ch, fmt,
                              max(minb * 8, FRAME * 20))
        except Exception:
            return None
        try:
            if rec.getState() != 1:
                raise AudioError("uninitialized")
            rec.startRecording()
            if rec.getRecordingState() != 3:
                raise AudioError("not recording")
        except Exception:
            try:
                rec.release()
            except Exception:
                pass
            return None
        return rec

    def _release(rec):
        try:
            rec.stop()
        except Exception:
            pass
        try:
            rec.release()
        except Exception:
            pass

    # v3.5.49: если проба уже проходила на этом rate — открываем сразу победителя кэша.
    _c = _MIC_CACHE[0]
    if _c is not None and _c[2] == rate:
        rec = _open(_c[0])
        if rec is not None:
            _MIC_READ_SHORT[0] = (_c[1] == "short")
            _MIC_READ_BB[0] = (_c[1] == "bb")
            return rec, rate, _c[3], _c[4]
        _MIC_CACHE[0] = None   # кэш протух (пропало разрешение и т.п.) — пробуем заново

    best = None
    marks = {}

    # v3.5.44: двухрежимная проба — сначала классический byte[]-буфер; если ВСЕ
    # источники дали ровный ноль, повторяем ту же пробу через short[] (другой
    # JNI-путь копирования данных). short[] читаём вдвое меньшим числом элементов
    # (элемент = 2 байта) — та же длительность ~20 мс на чтение.
    pbuf = None

    def _probe(mode):
        # v3.5.48: mode = "byte" | "bb" | "short" — три пути чтения AudioRecord.
        mk = {}
        bst = None
        for name, src in srcs:
            rec = _open(src)
            if rec is None:
                mk[name] = None
                continue
            peak = 0
            for _ in range(8):
                try:
                    if mode == "short":
                        got = rec.read(pbuf, 0, FRAME // 2, 0)
                    elif mode == "bb":
                        pbb.clear()
                        got = rec.read(pbb, FRAME, 0)
                    else:
                        got = rec.read(buf, 0, FRAME, 0)
                except Exception:
                    got = 0
                if got <= 0:
                    time.sleep(0.02)
                    continue
                if mode == "short":
                    raw = jb.captured_short(pbuf, got)
                elif mode == "bb":
                    raw = bytes(pbb.array()[:got])
                else:
                    raw = jb.captured(buf, got)
                for i in range(0, len(raw) - 1, 2):
                    s = raw[i] | (raw[i + 1] << 8)
                    if s >= 32768:
                        s -= 65536
                    if s < 0:
                        s = -s
                    if s > peak:
                        peak = s
                if peak > 150:
                    break
            _release(rec)
            mk[name] = peak
            if bst is None or peak > bst[0]:
                bst = (peak, name, src, mode)
        return bst, mk

    pbuf = None
    try:
        pbuf = jb.make_short(FRAME // 2)
    except Exception:
        pbuf = None
    # v3.5.48: буфер для ByteBuffer-пробы (rec.read(ByteBuffer,...) — API 21+)
    pbb = None
    try:
        pbb = autoclass("java.nio.ByteBuffer").allocate(FRAME)
    except Exception:
        pbb = None
    # Порядок проб: byte[] (быстро и живёт почти везде), bb (быстрее всего,
    # нужен если byte[] молчит), short[] (последний ресурс — самый медленный
    # путь: pyjnius отдаёт short[] поэлементно).
    best, marks = None, {}
    for _mode in (("byte",) + (("bb",) if pbb is not None else ())
                  + (("short",) if pbuf is not None else ())):
        best, marks = _probe(_mode)
        if best is not None and best[0] > 0:
            break
    if best is not None:
        _MIC_READ_SHORT[0] = (best[3] == "short")
        _MIC_READ_BB[0] = (best[3] == "bb")
    # v3.5.42: строка пиков пробы — для диагностики «тишины» (все нули = система
    # глушит микрофон целиком, см. сообщение в vm_record_worker)
    peaks = " ".join(
        short.get(n, n) + ("=" + ("-" if marks.get(n) is None
                                  else str(marks.get(n))))
        for n, _s in srcs)
    if best is not None:
        peaks += " [режим " + best[3] + "]"   # v3.5.48
        _MIC_CACHE[0] = (best[2], best[3], rate, best[1], peaks)   # v3.5.49
    if best is None:
        return None, want_rate, "", peaks
    rec = _open(best[2])
    if rec is None:
        return None, want_rate, "", peaks
    return rec, rate, best[1], peaks

def vm_record_worker(st):
    """Запись ГС с микрофона в st["pcm"] (8 кГц моно int16).

    st["stop"] = True — сигнал остановки. ПК: sounddevice InputStream;
    Android: pyjnius AudioRecord (16 кГц, при отказе 8 кГц) — как в звонке.
    """
    pcm = bytearray()
    t0 = time.time()
    src_name = ""
    peaks = ""   # v3.5.42: строка пиков пробы (заполнена только на Android-ветке)
    _mic_mode = ""   # v3.5.48: режим чтения Android (bb / short[] / byte[])
    t_read = t_conv = 0.0   # v3.5.48: суммарное время в rec.read и в конвертации
    try:
        import sounddevice as sd
    except Exception:
        sd = None
    if sd is not None:
        q = collections.deque()

        def _cb(indata, frames, t, status):
            q.append(bytes(indata))

        try:
            stream = sd.InputStream(samplerate=RATE, channels=1,
                                    dtype="int16", blocksize=RATE // 10,
                                    callback=_cb)
            stream.start()
        except Exception as e:
            st["err"] = "ПК: микрофон не открылся: " + str(e)[:100]
            st["pcm"] = b""
            st["dur"] = time.time() - t0
            return
        while not st["stop"] and time.time() - t0 < VM_MAX_SEC:
            try:
                raw = q.popleft()
            except IndexError:
                time.sleep(0.01)
                continue
            pcm += _down2(raw)
        try:
            stream.stop()
            stream.close()
        except Exception:
            pass
    else:
        # Android (Pydroid/Termux): AudioRecord через pyjnius
        try:
            autoclass, jarray = _jni()
            jb = _JavaBytes(autoclass, jarray)
            rec, rate, src_name, peaks = _android_open_mic(autoclass, jb, RATE)
            if rec is None:
                raise AudioError(
                    "AudioRecord не инициализирован (нет разрешения?)")
            # v3.5.44: чтение в short[]-буфер, если проба показала, что именно этот
            # JNI-путь даёт живой звук (byte[] на части прошивок молча возвращает нули)
            # v3.5.48: preferred-режим bb — rec.read(ByteBuffer,...): данные
            # приходят прямо в java-буфер, БЕЗ поэлементного маршалинга pyjnius
            # v3.5.49: чанк 100 мс (5 кадров) вместо 20 мс — в 5 раз меньше JNI-вызовов
            # rec.read на секунду записи; для ГС задержка не важна, а нагрузка на
            # маршалинг pyjnius падает втрое-впятеро.
            nb = (FRAME if rate == RATE else FRAME // 2) * 5
            mode_bb = False
            pbb = None
            if _MIC_READ_BB[0]:
                try:
                    pbb = autoclass("java.nio.ByteBuffer").allocate(nb)
                    mode_bb = True
                except Exception:
                    mode_bb = False
            use_short = _MIC_READ_SHORT[0]
            _mic_mode = "bb" if mode_bb else ("short[]" if use_short else "byte[]")
            if not mode_bb:
                if use_short:
                    # 8 кГц: FRAME // 2 байт = 200 сэмплов 16-бит = 100 short'ов
                    n = nb // 2
                    buf = jb.make_short(n)
                else:
                    n = nb
                    buf = jb.make(n)
            t_read = 0.0   # v3.5.48: тайминги для диагностики обрезания ГС
            t_conv = 0.0
            while not st["stop"] and time.time() - t0 < VM_MAX_SEC:
                try:
                    _tt = time.perf_counter()
                    if mode_bb:
                        pbb.clear()
                        got = rec.read(pbb, nb, 0)
                    else:
                        got = rec.read(buf, 0, n, 0)
                    t_read += time.perf_counter() - _tt
                except Exception:
                    time.sleep(0.02)
                    continue
                if got <= 0:
                    time.sleep(0.01)
                    continue
                _tt = time.perf_counter()
                if mode_bb:
                    raw = bytes(pbb.array()[:got])
                elif use_short:
                    raw = jb.captured_short(buf, got)
                else:
                    raw = jb.captured(buf, got)
                t_conv += time.perf_counter() - _tt
                if rate == RATE:
                    raw = _down2(raw)
                pcm += raw
            # v3.5.42: пока rec ещё жив — спросить у Android, не приглушён ли именно
            # наш клиент. API 29+: общий выключатель микрофона (шторка/Настройки →
            # Конфиденциальность → Микрофон) даёт ИМЕННО эту картину: разрешение
            # выдано, запись идёт, ошибок нет, но все источники возвращают нули
            # (isClientSilenced() == True). v3.5.43: статус трёхпозиционный
            # (yes/no/nd — «не удалось спросить», например Android < 10), плюс
            # версия Android — для точного разбора по скриншоту.
            try:
                cfg = rec.getActiveRecordingConfiguration()
                st["silenced"] = ("yes" if (cfg is not None
                                            and cfg.isClientSilenced())
                                  else "no")
            except Exception:
                st["silenced"] = "nd"
            try:
                st["android_ver"] = str(
                    autoclass("android.os.Build$VERSION").RELEASE)
            except Exception:
                pass
            try:
                rec.stop()
                rec.release()
            except Exception:
                pass
        except Exception as e:
            st["err"] = "Микрофон недоступен: " + str(e)[:100]
    st["pcm"] = bytes(pcm)
    st["dur"] = time.time() - t0
    # v3.5.47: диагностика обрезания ГС. Если звука сильно меньше, чем шло
    # время записи — поток чтения не успевал за микрофоном, буфер AudioRecord
    # переполнялся и Android выкидывал СТАРЫЕ данные (поэтому «не с 0
    # начинает записывать»: начало теряется, конец есть).
    if st["pcm"] and st["dur"] >= 3.0 and not st.get("err"):
        _exp = int(st["dur"] * VM_RATE) * 2
        _got = len(st["pcm"])
        if _got < _exp * 0.7:
            st["err"] = ("Запись отставала: "+ str(round(_got / 2 / VM_RATE, 1))
                         + " с звука за " + str(round(st["dur"], 1))
                         + " с записи (режим " + (_mic_mode or "?")
                         + ", read " + str(round(t_read, 1)) + "с, конв "
                         + str(round(t_conv, 1)) + "с)")
    # v3.5.39: если запись есть, но данные — сплошные нули, не молчим:
    # ГС «без голоса» = источник микрофона молчит (диагностика).
    if st["pcm"] and st["pcm"].count(0) == len(st["pcm"]) and not st.get("err"):
        # v3.5.42: ровные нули при живой записи = система глушит микрофон.
        if st.get("silenced") == "yes":
            st["err"] = ("Микрофон заблокирован Android: выключен общий доступ "
                         "к микрофону. Включи его в шторке быстр. настроек или "
                         "Настройки → Конфиденциальность → Микрофон")
        else:
            # v3.5.43: весь пул источников мёртв, но система НЕ признаёт глушение
            # — значит либо блокировка уровня прошивки, либо глюк аудио-HAL.
            # Самое частое лечение по гайдам — перезагрузка телефона.
            st["err"] = ("Микрофон даёт тишину (источник "
                         + (src_name if src_name else "?")
                         + "; пики пробы " + (peaks if peaks else "?")
                         + "; режим " + ("short[]" if _MIC_READ_SHORT[0] else "byte[]")
                         + "; Android " + str(st.get("android_ver") or "?")
                         + ", silenced=" + str(st.get("silenced") or "nd")
                         + "). Проверь Диктофоном телефона: если и он пишет "
                           "тишину — перезагрузи телефон и повтори")


def _speed_resample(frames, speed):
    """v3.2.7: прореживание PCM int16 для ускорения ГС (1.5x/2x).

    Линейная интерполяция с децимацией: длительность и темп растут в speed
    раз, высота тона поднимается (простой resample без WSOLA)."""
    n = len(frames) // 2
    if n < 4 or speed <= 1.01:
        return frames
    out_n = max(2, int(n / speed)) & ~1
    if out_n >= n:
        return frames
    sar = array.array("h")
    sar.frombytes(frames[:n * 2])
    out = array.array("h", bytes(out_n * 2))
    step = (n - 1) / float(out_n - 1)
    for i in range(out_n):
        x = i * step
        j = int(x)
        fr = x - j
        if j + 1 < n:
            out[i] = int(sar[j] * (1.0 - fr) + sar[j + 1] * fr)
        else:
            out[i] = sar[j]
    return out.tobytes()


def vm_speed_label(speed):
    """v3.2.7: подпись кнопки скорости ГС."""
    if speed >= 1.75:
        return "2x"
    if speed >= 1.25:
        return "1.5x"
    return "1x"


def vm_dur_sec(txt):
    """v3.5.25: «0:03»/«1:23»/«1:02:03» -> секунды (float); не разобралось — 0.0."""
    try:
        p = str(txt).strip().split(":")
        if len(p) == 2:
            return int(p[0]) * 60 + int(p[1])
        if len(p) == 3:
            return int(p[0]) * 3600 + int(p[1]) * 60 + int(p[2])
        return float(str(txt))
    except Exception:
        return 0.0


def vm_sec_dur(s):
    """v3.5.25: секунды -> «М:СС» (счётчик проигранного времени в пузыре ГС)."""
    try:
        s = int(round(float(s)))
    except Exception:
        return "0:00"
    if s < 0:
        s = 0
    return "%d:%02d" % (s // 60, s % 60)


def vmv_build_gif(jpegs, base):
    """v3.5.26: собираем GIF-кружок из JPEG-кадров (PIL). Возврат — путь
    к .gif или None (нет PIL/мало кадров). Кадров — не больше
    VMV_MAX_FRAMES, длительность кадра 100 мс, зациклен."""
    try:
        import io
        from PIL import Image as PILImage
    except Exception:
        return None
    try:
        frames = []
        for data in jpegs[:VMV_MAX_FRAMES]:
            try:
                im = PILImage.open(io.BytesIO(data)).convert("RGB")
                if im.size != (VID_W, VID_H):
                    im = im.resize((VID_W, VID_H))
                frames.append(im)
            except Exception:
                pass
        if len(frames) < 2:
            return None
        base = os.path.abspath(base)
        frames[0].save(base + ".gif", save_all=True,
                       append_images=frames[1:], duration=100, loop=0)
        return base + ".gif"
    except Exception:
        traceback.print_exc()
        return None


# ------------------------------------------------ v3.5.30: звук кружка
CIRCLE_AUDIO_TAG = b"HYA1"     # маркер аудио-хвоста после GIF-трейлера


def vm_wav_bytes(pcm):
    """wav-контейнер (8 кГц моно int16) в байтах — как у ГС, но в памяти."""
    buf = io.BytesIO()
    w = wave.open(buf, "wb")
    try:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(VM_RATE)
        w.writeframes(pcm)
    finally:
        w.close()
    return buf.getvalue()


def circle_gif_bytes(path):
    """GIF-часть файла кружка (без аудио-хвоста). None — файла нет."""
    try:
        with open(path, "rb") as fp:
            raw = fp.read()
    except OSError:
        return None
    i = raw.find(CIRCLE_AUDIO_TAG)
    return raw[:i] if i >= 0 else raw


def circle_wav_of(path):
    """Аудио-хвост кружка (wav-контейнер) или b'' — звука нет/файла нет."""
    try:
        with open(path, "rb") as fp:
            raw = fp.read()
    except OSError:
        return b""
    i = raw.find(CIRCLE_AUDIO_TAG)
    return raw[i + len(CIRCLE_AUDIO_TAG):] if i >= 0 else b""


def circle_attach_audio(path, pcm):
    """v3.5.30: дописать звук к готовому GIF-кружку: тег HYA1 + wav-хвост.
    Кружки без хвоста (старые) играются без звука. DSP — как у ГС."""
    if not pcm:
        return
    try:
        pcm = HighPassFilter(rate=VM_RATE, cutoff=80.0).process(pcm)
        pcm = AGC().process(pcm)
        pcm = soft_clip(pcm)
    except Exception:
        pass
    try:
        with open(path, "ab") as fp:
            fp.write(CIRCLE_AUDIO_TAG)
            fp.write(vm_wav_bytes(pcm))
    except Exception:
        traceback.print_exc()


def _vmv_cam_open_android():
    """v3.5.26: фронтальная камера Android (pyjnius, Camera1) для записи
    кружка. Возврат (cam, grab): grab() -> JPEG-байты или None."""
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
    cam_id = 0
    try:
        n = Camera.getNumberOfCameras()
        for i in range(n):
            info = CameraInfo()
            Camera.getCameraInfo(i, info)
            if info.facing == CameraInfo.CAMERA_FACING_FRONT:
                cam_id = i
                break
    except Exception:
        pass
    cam = Camera.open(cam_id)
    pr = cam.getParameters()
    best = None
    try:
        for s in pr.getSupportedPreviewSizes():
            w, h = s.width, s.height
            if best is None or abs(w * h - VID_W * VID_H) < \
                    abs(best[0] * best[1] - VID_W * VID_H):
                best = (w, h)
    except Exception:
        pass
    if best:
        pr.setPreviewSize(best[0], best[1])
    try:
        pr.setPreviewFormat(ImageFormat.NV21)
    except Exception:
        pass
    cam.setParameters(pr)
    try:
        cam.setPreviewTexture(SurfaceTexture(0))
    except Exception:
        pass
    cb = _PrevCb()
    cam.setPreviewCallbackWithBuffer(cb)
    buf_sz = (best[0] * best[1] * 3 // 2) if best \
        else (VID_W * VID_H * 3 // 2)
    cam.addCallbackBuffer(bytearray(buf_sz))
    cam.startPreview()

    def grab():
        if not cb.frames:
            return None
        data = cb.frames.popleft()
        try:
            cam.addCallbackBuffer(data)
        except Exception:
            pass
        if not best:
            return None
        w, h = best
        try:
            yuv = YuvImage(data, ImageFormat.NV21, w, h, None)
            baos = Baos()
            yuv.compressToJpeg(Rect(0, 0, w, h), 70, baos)
            jpeg = bytes(baos.toByteArray())
            return jpeg if len(jpeg) > 100 else None
        except Exception:
            return None

    return cam, grab


def vm_play_worker(st):
    """Проигрывание wav-файла ГС в отдельном потоке. st["stop"] — прервать."""
    data = st.get("data") or b""
    try:
        w = wave.open(io.BytesIO(data), "rb")
        try:
            rate = w.getframerate()
            frames = w.readframes(w.getnframes())
        finally:
            w.close()
    except Exception as e:
        st["err"] = "Не удалось открыть ГС: " + str(e)[:80]
        return
    if float(st.get("speed") or 1.0) > 1.01:
        frames = _speed_resample(frames, float(st["speed"]))
    try:
        import sounddevice as sd
    except Exception:
        sd = None
    if sd is not None:
        # v3.1.7: часть устройств не открывает аудиовыход на частоте файла
        # (8000 Гц) — тогда ретрай на 16000 Гц с интерполяцией x2 (_up2),
        # как в звонках (там 8 кГц пакеты всегда поднимаются до 16 кГц).
        # v3.1.8: именно RawOutputStream. Обычный OutputStream.write()
        # принимает только numpy-массивы, а мы пишем сырые bytes — отсюда
        # ошибка "dtype mismatch: 'bytes12800' vs 'int16'". В звонках
        # RawOutputStream уже используется и работает.
        try:
            stream = sd.RawOutputStream(samplerate=rate, channels=1,
                                        dtype="int16", blocksize=rate // 10)
        except Exception:
            stream = None
        if stream is None and rate != RATE:
            try:
                frames = _up2(frames)
                rate = RATE
                stream = sd.RawOutputStream(samplerate=rate, channels=1,
                                            dtype="int16",
                                            blocksize=rate // 10)
            except Exception:
                stream = None
        if stream is None:
            st["err"] = "Аудиовыход не открылся (" + str(rate) + " Гц)"
            return
        try:
            stream.start()
            step = rate // 10 * 2
            total = max(len(frames), 1)
            off = int(float(st.get("pos0") or 0.0) * total)
            off -= off % step
            while off < len(frames) and not st["stop"]:
                sk = st.get("seek")
                if sk is not None:
                    st["seek"] = None
                    off = int(float(sk) * total)
                    off -= off % step
                stream.write(frames[off:off + step])
                off += step
                st["pos"] = min(1.0, off / total)
            if off >= len(frames):
                st["pos"] = 1.0
            stream.stop()
            stream.close()
        except Exception as e:
            st["err"] = "Ошибка вывода звука: " + str(e)[:80]
        return
    # Android: AudioTrack (STREAM_MUSIC) — как выход звонка
    try:
        autoclass, jarray = _jni()
        jb = _JavaBytes(autoclass, jarray)
        AudioTrack = autoclass("android.media.AudioTrack")
        AudioFormat = autoclass("android.media.AudioFormat")
        ch = AudioFormat.CHANNEL_OUT_MONO
        fmt = AudioFormat.ENCODING_PCM_16BIT
        minb = AudioTrack.getMinBufferSize(rate, ch, fmt)
        track = AudioTrack(3, rate, ch, fmt, max(minb, FRAME * 4), 1)
        track.play()
        total = max(len(frames), 1)
        off = int(float(st.get("pos0") or 0.0) * total)
        off -= off % FRAME
        while off < len(frames) and not st["stop"]:
            sk = st.get("seek")
            if sk is not None:
                st["seek"] = None
                off = int(float(sk) * total)
                off -= off % FRAME
            chunk = frames[off:off + FRAME]
            track.write(jb.playable(chunk), 0, len(chunk))
            off += FRAME
            st["pos"] = min(1.0, off / total)
        if off >= len(frames):
            st["pos"] = 1.0
        track.stop()
        track.release()
    except Exception as e:
        st["err"] = "Ошибка вывода звука: " + str(e)[:80]


# ------------------------------------------------- v2.0.0: HY-DTX / HY-FEC

def _rms_int16(pcm):
    """v2.0.0: RMS int16-сигнала — детектор тишины (VAD) для HY-DTX.

    Чистый Python без numpy: 320-1280 сэмплов на такт, стоимость < 0.05 мс."""
    n = len(pcm) // 2
    if not n:
        return 0
    acc = 0
    for x in array.array("h", pcm):
        acc += x * x
    return int((acc / float(n)) ** 0.5)


def voice_rx_plan(rx_seq, value):
    """v2.0.0: план воспроизведения одного входящего голосового пакета.

    Возвращает (new_seq, blobs):
      blobs — список PCM-кадров В ПРАВИЛЬНОМ ПОРЯДКЕ: сначала кадры
      потерянного такта, восстановленные из FEC-копии "p" (HY-FEC), потом
      текущие кадры "b". Пусто/None — играть нечего (пульс тишины HY-DTX,
      дубликат QoS1, устаревший пакет после переподключения).

    Пакеты БЕЗ поля "s" (собеседник старее v2.0) играются как раньше —
    полная совместимость в обе стороны."""
    if not isinstance(value, dict):
        return rx_seq, None
    try:
        cur = base64.b64decode(str(value.get("b") or ""))
    except Exception:
        cur = b""
    if cur and value.get("z") == 1:
        # v2.6.0: HD Voice по MQTT — кадр сжат zlib, распаковываем здесь
        try:
            cur = zlib.decompress(cur)
        except Exception:
            pass
    raw_s = value.get("s")
    if raw_s is None:
        # старый собеседник: пакет без номера — просто играем
        return rx_seq, ([cur] if cur else None)
    try:
        s = int(raw_s)
    except Exception:
        return rx_seq, ([cur] if cur else None)
    if s <= rx_seq:
        # дубликат QoS1 или пакет, уже сыгранный до переподключения
        return rx_seq, None
    if s == rx_seq + 2 and value.get("p"):
        # ровно один такт потерялся — бесшовно восстанавливаем из FEC-копии
        try:
            prev = base64.b64decode(str(value["p"]))
        except Exception:
            prev = b""
        if prev and value.get("z") == 1:
            try:
                prev = zlib.decompress(prev)
            except Exception:
                pass
        if prev:
            blobs = [prev] + ([cur] if cur else [])
            return s, blobs
    return s, ([cur] if cur else None)


# ---------------------------------------------------------------- выход звука

class _VoiceOut:
    """НЕПРЕРЫВНЫЙ выход: сеть подкидывает кадры (push), плеер тянет ровно
    по такту (pull/next_frame) — и никогда не ждёт и не останавливается.

    • push(pcm): pcm (байты int16, любой размер кратности кадру) режется на
      кадры FRAME и кладётся в очередь; переполнение (JITTER_MAX) —
      выбрасываем САМЫЕ СТАРЫЕ кадры (поздние бесполезны, задержку копить
      нельзя).
    • next_frame(): кадр из очереди, а если он не успел прибыть — PLC:
      последний кадр с затуханием (до 4 кадров), затем тишина. Каждый
      провал увеличивает целевой запас (+2 кадра), 400 кадров ровной сети
      подряд уменьшают его на кадр — задержка подстраивается сама.
    • pull(need): ровно need байт (для колбэков PortAudio с произвольным
      размером блока), остаток хранится до следующего вызова — ни один
      сэмпл не выбрасывается.
    """

    def __init__(self):
        self.q = collections.deque()
        self.target = JITTER_PRIME
        self._last = b"\x00" * FRAME
        self._rem = b""
        self._plc = 0
        self._good = 0
        # v3.5.12: когда пир последний раз реально говорил (не DTX-тишина)
        self._last_voice_t = 0.0
        # v3.5.20: позиция чтения (в сэмплах, дробная) внутри _rem при
        # ускоренном воспроизведении — шаг ресемплинга
        self._rpos = 0.0
        # v1.9.0: диагностика прерывистости — попадает в ~/hearyou_diag.txt
        self.diag = {"underruns": 0, "plc_ms": 0, "dropped": 0,
                     "max_depth": 0, "target": JITTER_PRIME,
                     "trimmed": 0, "depth": 0, "speed": 1.0}

    def push(self, pcm):
        self._last_voice_t = time.time()
        i = 0
        n = len(pcm)
        while i + FRAME <= n:
            self.q.append(pcm[i:i + FRAME])
            i += FRAME
        if i < n:
            tail = pcm[i:]
            self.q.append(tail + b"\x00" * (FRAME - len(tail)))
        while len(self.q) > JITTER_MAX:
            self.q.popleft()
            self.diag["dropped"] += 1
        if len(self.q) > self.diag["max_depth"]:
            self.diag["max_depth"] = len(self.q)

    def next_frame(self):
        if self.q:
            self._good += 1
            if self._good >= 400 and self.target > JITTER_PRIME:
                self.target -= 1
                self._good = 0
                self.diag["target"] = self.target
            f = self.q.popleft()
            self._last = f
            self._plc = 0
            # v3.5.12: АКТИВНЫЙ контроль задержки — раньше target только
            # вычислялся и нигде не применялся, очередь подрезалась лишь
            # жёстким JITTER_MAX (800 мс), и накопленная задержка (рассинхрон
            # часов захвата/воспроизведения, burst-доставка брокера) жила
            # в очереди вечно. Теперь если глубина превысила target + запас,
            # каждый такт выбрасываем один САМЫЙ СТАРЫЙ кадр — задержка
            # плавно (без щелчка: по 20 мс) возвращается к ~target.
            _dep = len(self.q) + 1
            if _dep > self.diag["max_depth"]:
                self.diag["max_depth"] = _dep
            if len(self.q) > self.target + JITTER_TRIM:
                self.q.popleft()
                self.diag["dropped"] += 1
                self.diag["trimmed"] += 1
            self.diag["depth"] = len(self.q)
            return f
        # провал: кадр не успел — маскируем, НЕ останавливая поток
        self._good = 0
        self.diag["underruns"] += 1
        self.diag["depth"] = 0
        # v3.5.12: target растёт ТОЛЬКО пока пир недавно говорил.
        # Во время тишины DTX кадров не приходит вовсе (468 пульсов /
        # 11432 underruns в diag пользователя) — раньше каждый такой
        # underrun раздувал target до JITTER_MAX (800 мс) навсегда.
        if (time.time() - self._last_voice_t < VOICE_NET_T
                and self.target < JITTER_MAX):
            self.target = min(JITTER_MAX, self.target + 2)
        self.diag["target"] = self.target
        if self._plc < 4:
            f = _fade(self._last, self._plc + 1)
            self.diag["plc_ms"] += 20
            self._plc += 1
            return f
        return b"\x00" * FRAME

    def _speed_now(self):
        # v3.5.20: скорость воспроизведения — ровно 1.0 в норме, до +2% когда
        # очередь глубже target (плавное рассасывание накопленной задержки)
        over = len(self.q) - self.target
        if over <= 0:
            return 1.0
        return 1.0 + min(SPEEDUP_MAX, over * SPEEDUP_STEP)

    def pull(self, need):
        # v3.5.20: ПЛАВНОЕ рассасывание очереди вместо подрезки. В v3.5.12
        # каждый тик при глубине выше target+JITTER_TRIM выбрасывал ЦЕЛЫЙ кадр
        # (20 мс). Теперь при очереди выше target играем на 0.2-2% быстрее:
        # линейная интерполяция сэмплов (высота тона сохраняется, переход
        # неслышен), накопленная задержка уходит сама за секунды. Жёсткая
        # подрезка по кадру в next_frame остаётся предохранителем на бурст.
        speed = self._speed_now()
        self.diag["speed"] = round(speed, 3)
        if self._rpos > 0.0:
            # хвост прошлой дробной позиции — съедаем до целых сэмплов
            self._rem = self._rem[2 * int(self._rpos):]
            self._rpos = 0.0
        if speed <= 1.0:
            buf = self._rem
            while len(buf) < need:
                buf += self.next_frame()
            self._rem = buf[need:]
            return buf[:need]
        # ускоренный путь: из need*speed исходных сэмплов делаем ровно need
        # байт — интерполяция между соседними сэмплами int16 (little-endian)
        out = []
        ns = (need + 1) // 2
        while len(out) < ns:
            while len(self._rem) < int(self._rpos) * 2 + 4:
                self._rem += self.next_frame()
            i = int(self._rpos)
            frac = self._rpos - i
            a = int.from_bytes(self._rem[2 * i:2 * i + 2], "little",
                               signed=True)
            b = int.from_bytes(self._rem[2 * i + 2:2 * i + 4], "little",
                               signed=True)
            v = int(a + (b - a) * frac)
            if v > 32767:
                v = 32767
            elif v < -32768:
                v = -32768
            out.append(v)
            self._rpos += speed
            if self._rpos >= 512:
                # держим _rem компактным
                cut = int(self._rpos)
                self._rem = self._rem[2 * cut:]
                self._rpos -= cut
        self._rem = self._rem[2 * int(self._rpos):]
        self._rpos -= int(self._rpos)
        return struct.pack("<%dh" % len(out), *out)[:need]


# ---------------------------------------------------------------- вход звука

class _MicBuf:
    """Вход: сырые блоки захвата (переменной длины) → read() выдаёт РОВНО
    один кадр FRAME (20 мс). Хвост кадра хранится до следующего вызова —
    данные capture'а никогда не выбрасываются посередине.
    read() ждёт не дольше 1 с, затем подставляет тишину: такт отправки
    (_mic_loop) не ломается даже если захват на мгновение замолчал."""

    def __init__(self):
        self._in_q = collections.deque()
        self._in_buf = b""

    def _push_in(self, raw):
        if raw:
            self._in_q.append(raw)
            # v3.5.12: буфер захвата ограничен 12 блоками (~240 мс) — при
            # затыке такта отправки старые блоки выбрасываются, задержка
            # не копится на стороне микрофона; счётчик — в audio.diag
            _out = getattr(self, "_out", None)
            while len(self._in_q) > 12:
                self._in_q.popleft()
                if _out is not None:
                    _out.diag["in_dropped"] = \
                        _out.diag.get("in_dropped", 0) + 1

    def read(self):
        deadline = time.time() + 1.0
        buf = self._in_buf
        while len(buf) < FRAME:
            try:
                buf += self._in_q.popleft()
            except IndexError:
                if time.time() >= deadline:
                    break
                time.sleep(0.004)
        self._in_buf = buf[FRAME:]
        if len(buf) >= FRAME:
            return buf[:FRAME]
        return b"\x00" * FRAME          # тишина вместо ошибки — такт цел

    def try_read(self):
        buf = self._in_buf
        while len(buf) < FRAME:
            try:
                buf += self._in_q.popleft()
            except IndexError:
                self._in_buf = b""
                return None
        self._in_buf = buf[FRAME:]
        return buf[:FRAME]


# ---------------------------------------------------------------- ПК: sounddevice

class _SDAudio(_MicBuf):
    """ПК: sounddevice в callback-режиме с жёсткой привязкой к устройствам.

    v2.0.1: исправлена ошибка «Error querying device -1» — когда в Windows не
    назначено устройство по умолчанию, RawInputStream/RawOutputStream падают
    при попытке открыть «-1». Порядок выбора устройства:
      1) устройство из настроек (экран «Настройки» → «Связь»); если выбранное
         устройство занято или не поддерживает 16000 Гц — откат на дефолт;
      2) устройство по умолчанию (для систем, где оно назначено);
      3) перебор всех устройств нужного направления.
    v1.9.0: колбэки PortAudio НИКОГДА не блокируются и не ходят в Python-
    очереди с ожиданием — захват сам складывает данные, воспроизведение
    само забирает из _VoiceOut (pull(need) переклеивает произвольные блоки
    в кадры FRAME без потерь).
    """

    DEVICE_IN = None     # индекс из настроек; None — устройство по умолчанию
    DEVICE_OUT = None

    @classmethod
    def apply_settings(cls, config):
        ad = (config or {}).get("audio_devices") or {}

        def _idx(v):
            try:
                v = int(v)
            except Exception:
                return None
            return v if v >= 0 else None

        cls.DEVICE_IN = _idx(ad.get("in", -1))
        cls.DEVICE_OUT = _idx(ad.get("out", -1))

    def __init__(self):
        import sounddevice as sd
        _MicBuf.__init__(self)
        self._out = _VoiceOut()
        self.diag = self._out.diag
        self._in = self._open_input(sd)
        self._out_s = self._open_output(sd)
        self._in.start()
        self._out_s.start()

    @staticmethod
    def _devices(sd, direction):
        out = []
        try:
            for i, info in enumerate(sd.query_devices()):
                if direction == "in" and info.get("max_input_channels", 0) > 0:
                    out.append(i)
                elif direction == "out" and info.get("max_output_channels", 0) > 0:
                    out.append(i)
        except Exception:
            pass
        return out

    @staticmethod
    def _mk_stream(sd, cls, device, rate, cb, blocksize):
        return cls(samplerate=rate, blocksize=blocksize, channels=1,
                   dtype="int16", device=device, callback=cb)

    def _open_input(self, sd):
        scan = self._devices(sd, "in")
        err = None
        cand = ([self.DEVICE_IN] if self.DEVICE_IN is not None else []) + \
               [None] + [d for d in scan if d != self.DEVICE_IN]
        for dev in cand:
            try:
                return self._mk_stream(sd, sd.RawInputStream, dev, RATE,
                                       self._in_cb, CHUNK)
            except Exception as e:
                err = e
                print("Ошибка открытия МИКРОФОНА (устройство %s): %s" % (dev, e))
        raise AudioError("Не удалось открыть микрофон: %s" % err)

    def _open_output(self, sd):
        scan = self._devices(sd, "out")
        err = None
        cand = ([self.DEVICE_OUT] if self.DEVICE_OUT is not None else []) + \
               [None] + [d for d in scan if d != self.DEVICE_OUT]
        for dev in cand:
            try:
                return self._mk_stream(sd, sd.RawOutputStream, dev, RATE,
                                       self._out_cb, CHUNK)
            except Exception as e:
                err = e
                print("Ошибка открытия ДИНАМИКОВ (устройство %s): %s" % (dev, e))
        raise AudioError("Не удалось открыть динамики: %s" % err)

    def _in_cb(self, indata, frames, time_info, status):
        if frames > 0:
            self._push_in(bytes(indata))

    def _out_cb(self, outdata, frames, time_info, status):
        outdata[:] = self._out.pull(frames * 2)

    def play(self, pcm):
        self._out.push(pcm)

    def close(self):
        for s in (self._in, self._out_s):
            try:
                s.stop()
                s.close()
            except Exception:
                pass

# ---------------------------------------------------------------- Android: pyjnius

_JNI_CACHE = {}


def _jni():
    """Лениво грузим pyjnius БЕЗ статических импортов (jnius есть только
    внутри Pydroid 3, поэтому на ПК PyCharm ругался «Unresolved reference»
    на строки `from jnius import ...` — теперь таких строк нет вообще).

    pyjnius >= 1.6 прячет класс jarray: его нет в __all__ модуля jnius.jnius,
    поэтому `from jnius import jarray` падает (ровно та ошибка, что была на
    телефоне: «cannot import name 'jarray' from 'jnius'»). Достаём jarray
    напрямую из скомпилированного модуля; если и это не сработало — вернём
    None, и байтовые буферы сделаем через java.lang.reflect.

    Возвращает (autoclass, jarray|None). Бросает исключение, если pyjnius
    недоступен совсем (не Android).
    """
    if "autoclass" in _JNI_CACHE:
        return _JNI_CACHE["autoclass"], _JNI_CACHE["jarray"]
    j = importlib.import_module("jnius")
    autoclass = j.autoclass
    try:
        jarray = importlib.import_module("jnius.jnius").jarray
    except Exception:
        jarray = getattr(j, "jarray", None)   # старые pyjnius
    _JNI_CACHE["autoclass"] = autoclass
    _JNI_CACHE["jarray"] = jarray
    return autoclass, jarray


class _JavaBytes:
    """Буферы byte[] для AudioRecord/AudioTrack без привязки к версии pyjnius.

    С jarray:   jarray("b")(n) — java-массив, rec.read() пишет прямо в него.
    Без jarray: массив создаём через java.lang.reflect.Array.newInstance,
                а данные забираем копией через java.util.Arrays.copyOf.
    """

    def __init__(self, autoclass, jarray):
        self._jarray = jarray
        self._Refl = self._ByteCls = self._ShortCls = None
        # v3.5.50: java.util.Arrays нужен ВСЕГДА (bulk-copyOf в captured() —
        # надёжное копирование переиспользуемых byte[]-буферов).
        self._Arrays = None
        try:
            self._Arrays = autoclass("java.util.Arrays")
        except Exception:
            pass
        # v3.5.46: java.nio для bulk-конвертации short[] -> bytes (3 JNI-вызова
        # вместо поэлементного перебора, который не успевал за 20 мс кадром).
        self._BB = self._BO = None
        try:
            self._BB = autoclass("java.nio.ByteBuffer")
            self._BO = autoclass("java.nio.ByteOrder")
        except Exception:
            pass
        # v3.5.47: самопроверка bulk-пути ОДИН РАЗ при старте. Если pyjnius на
        # устройстве не разруливает перегрузку ShortBuffer.put — каждый кадр
        # молча падал в исключение и в медленный фолбэк (ГС снова обрезаны).
        # Проверяем на маленьком массиве с известными значениями.
        self._BBOK = False
        if self._BB is not None and jarray is not None:
            try:
                _sa = jarray("h")(4)
                for _i, _v in enumerate((-3, 0, 12345, -12346)):
                    _sa[_i] = _v
                _bb = self._BB.allocate(8).order(self._BO.LITTLE_ENDIAN)
                _bb.asShortBuffer().put(_sa, 0, 4)
                if bytes(_bb.array()) == array.array(
                        "h", (-3, 0, 12345, -12346)).tobytes():
                    self._BBOK = True
            except Exception:
                self._BBOK = False
        if jarray is None:
            Byte = autoclass("java.lang.Byte")
            Short = autoclass("java.lang.Short")
            self._Refl = autoclass("java.lang.reflect.Array")
            self._ByteCls = Byte.TYPE
            self._ShortCls = Short.TYPE   # v3.5.44: short[]-буферы для AudioRecord
            self._Arrays = autoclass("java.util.Arrays")

    def make(self, n):
        if self._jarray is not None:
            return self._jarray("b")(n)
        return self._Refl.newInstance(self._ByteCls, n)

    def captured(self, buf, got):
        """bytes из буфера после rec.read(buf, 0, n, 0)."""
        if self._jarray is not None:
            # v3.5.50: НАДЁЖНЫЙ bulk-путь — java.util.Arrays.copyOf делает свежий
            # массив на java-стороне (один JNI-вызов), а возврат byte[] pyjnius
            # конвертит целиком. Никаких повторных чтений переиспользуемого буфера —
            # именно здесь бились файлы, отправленные с телефона (SAF-копия).
            try:
                raw = self._Arrays.copyOf(buf, got)
                if isinstance(raw, (bytes, bytearray)):
                    return bytes(raw)
                return bytes((x & 0xFF) for x in raw)
            except Exception:
                pass
            try:
                return bytes(memoryview(buf)[:got])
            except Exception:
                pass
            return bytes((x & 0xFF) for x in buf[:got])
        raw = self._Arrays.copyOf(buf, got)
        if isinstance(raw, (bytes, bytearray)):
            return bytes(raw)
        return bytes((x & 0xFF) for x in raw)

    def make_short(self, n):
        """v3.5.44: short[]-буфер на n элементов (2n байт PCM16LE)."""
        if self._jarray is not None:
            return self._jarray("h")(n)
        return self._Refl.newInstance(self._ShortCls, n)

    def captured_short(self, buf, got):
        """v3.5.44: bytes PCM16LE из short[]-буфера после rec.read(buf, 0, n, 0).

        Другой JNI-путь копирования (GetShortArrayRegion вместо GetByteArrayRegion):
        на части прошивок именно он возвращает реальные данные, а byte[] — нули.
        """
        if self._jarray is not None:
            # v3.5.49: САМЫЙ быстрый путь — memoryview поверх short[] jarray
            # (буфер-протокол pyjnius): O(1) memcpy без единого JNI-вызова.
            # Если не поддержан — v3.5.46 bulk через java.nio.ByteBuffer — 3 JNI-вызова.
            # Прежний `array.array("h", buf[:got])` итерировал short[] по одному
            # элементу (~50 мс на кадр 20 мс) — python-поток не успевал читать
            # AudioRecord, внутренний буфер переполнялся и терялось до 60%
            # сэмплов (ГС «12 секунд, слышно 5»).
            try:
                mv = memoryview(buf)
                if mv.nbytes >= got * 2:
                    return mv[:got].tobytes()
            except Exception:
                pass   # буфер-протокол не поддержан — дальше по цепочке
            if self._BBOK:
                try:
                    bb = self._BB.allocate(got * 2).order(self._BO.LITTLE_ENDIAN)
                    bb.asShortBuffer().put(buf, 0, got)
                    return bytes(bb.array())
                except Exception:
                    # v3.5.47: разовое переключение на фолбэк — не роняем каждый кадр
                    self._BBOK = False
            return array.array("h", buf[:got]).tobytes()
        raw = self._Arrays.copyOf(buf, got)
        if isinstance(raw, (bytes, bytearray)):
            return bytes(raw)
        vals = [x - 65536 if x > 32767 else x for x in raw]
        return array.array("h", vals).tobytes()

    def playable(self, data):
        """аргумент для track.write(...); bytes pyjnius сам конвертирует в byte[]."""
        if self._jarray is None:
            return data
        arr = self._jarray("b")(len(data))
        for i, b in enumerate(data):
            arr[i] = b - 256 if b > 127 else b
        return arr


def _android_perm_hint():
    """Android 6.0+: проверяем RECORD_AUDIO и просим его, если нет.

    Возвращает None, если разрешение есть/неизвестно (пробуем микрофон как есть),
    или текст-подсказку, если разрешения точно нет (мы уже показали системный
    диалог или показать его не смогли).

    ВАЖНО: даже без разрешения звонок не ломается — воспроизведение (слышать
    собеседника) работает, а микрофон подключится после «Разрешить» благодаря
    авто-повтору в звонке.
    """
    perm = "android.permission.RECORD_AUDIO"
    activity = None
    # Pydroid 3 — это НЕ Kivy-активити org.kivy.android.PythonActivity,
    # поэтому пробуем несколько известных вариантов:
    for cls, attr in (("org.kivy.android.PythonActivity", "mActivity"),
                      ("ru.iiec.pydroid3.PydroidActivity", "mActivity"),
                      ("ru.iiec.pydroid3.MainActivity", "mActivity")):
        try:
            autoclass, _ja = _jni()
            activity = getattr(autoclass(cls), attr, None)
        except Exception:
            activity = None
        if activity is not None:
            break
    if activity is None:
        # не нашли активити — проверить/запросить нечем, пробуем микрофон как есть
        return None
    try:
        if activity.checkSelfPermission(perm) == 0:
            return None   # разрешение есть
    except Exception:
        return None   # старый Android (< 6.0) — разрешения выдаются при установке
    # Проверяем, заявлено ли RECORD_AUDIO в манифесте приложения. Android
    # молча отклоняет запрос разрешения, которого НЕТ в манифесте: ни диалога,
    # ни переключателя «Микрофон» в настройках. У самого Pydroid 3 записи
    # аудио в манифесте нет — её добавляет плагин IIEC с Google Play.
    declared = None
    try:
        pm = activity.getPackageManager()
        GET_PERMISSIONS = 0x00000040   # PackageManager.GET_PERMISSIONS
        pi = pm.getPackageInfo(activity.getPackageName(), GET_PERMISSIONS)
        req = pi.requestedPermissions
        if req is not None:
            declared = perm in list(req)
    except Exception:
        declared = None
    if declared is False:
        return ("Микрофон недоступен: у Pydroid 3 нет разрешения на запись аудио. "
                "Установи из Google Play бесплатный «Pydroid permissions plugin» "
                "(разработчик IIEC), перезапусти Pydroid 3 и снова позвони — "
                "появится окно «Разрешить микрофон». Слышать собеседника можно и сейчас")
    # разрешение в манифесте есть, но не выдано — показываем системный диалог
    # (Android запомнит ответ, и в настройках приложения появится переключатель)
    try:
        activity.requestPermissions([perm], 4242)
    except Exception:
        pass
    return ("Нужно разрешение на микрофон: нажми «Разрешить» в окне Android. "
            "Звук подключится сам, звонок можно не завершать")


class _AndroidAudio(_MicBuf):
    """Микрофон+звук через pyjnius. Если микрофон недоступен (нет разрешения) —
    НЕ падаем: работаем в режиме «слышу, но не говорю», а ретрай-цикл звонка
    подключит микрофон, как только пользователь нажмёт «Разрешить».

    v1.9.0: воспроизведение — НЕПРЕРЫВНЫЙ поток. Отдельный поток тянет из
    _VoiceOut ровно по кадру 20 мс и пишет в AudioTrack (режим стриминга,
    write() сам держит такт). Поток НИКОГДА не останавливается и не копится
    заново: если сеть задержала кадры — PLC внутри _VoiceOut маскирует провал,
    и звук не «проваливается» после каждой паузы."""

    def __init__(self):
        autoclass, jarray = _jni()
        self._jb = _JavaBytes(autoclass, jarray)
        self._run = True
        _MicBuf.__init__(self)
        self._out = _VoiceOut()
        self.diag = self._out.diag
        self.mic_error = _android_perm_hint()
        AudioRecord = autoclass("android.media.AudioRecord")
        AudioTrack = autoclass("android.media.AudioTrack")
        AudioFormat = autoclass("android.media.AudioFormat")
        ch_in = AudioFormat.CHANNEL_IN_MONO
        ch_out = AudioFormat.CHANNEL_OUT_MONO
        fmt = AudioFormat.ENCODING_PCM_16BIT
        # --- вывод (критично: без него не услышим собеседника) ---
        # HD Voice: пробуем 16000 Гц; старые устройства открываем на 8000 Гц
        # с интерполяцией x2 в _play_loop — протокол и второй абонент не меняются.
        self._out_rate = RATE
        min_out = 0
        for r in (RATE, RATE // 2):
            try:
                min_out = AudioTrack.getMinBufferSize(r, ch_out, fmt)
            except Exception:
                min_out = 0
            if min_out > 0:
                self._out_rate = r
                break
        if min_out <= 0:
            raise AudioError("Android: аудиовыход недоступен (minBufferSize)")
        # STREAM_MUSIC=3 — громкость медиа (STREAM_VOICE_CALL часто на нуле).
        # Пытаемся дважды: со стандартным и с увеличенным буфером (часть
        # устройств с Mali не стартует с буфером впритык).
        track = None
        for buf in (max(min_out, FRAME * 4), min_out * 4):
            try:
                t = AudioTrack(3, self._out_rate, ch_out, fmt, buf, 1)
            except Exception:
                continue
            if t.getState() == 1:   # STATE_INITIALIZED
                track = t
                break
        if track is None:
            raise AudioError("Android: аудиовыход не инициализирован")
        self._track = track
        # Строгая проверка getPlayState() ненадёжна: на части устройств она
        # возвращает не PLAYSTATE_PLAYING сразу после play() (или даже вообще
        # не меняется), хотя write() работает нормально. Поэтому: пробуем
        # play() дважды и судим о выводе по ФАКТИЧЕСКОЙ записи в трек.
        try:
            self._track.play()
        except Exception:
            time.sleep(0.05)
            try:
                self._track.play()
            except Exception:
                pass
        ok_out = True
        try:
            # короткий пробный кадр (20 мс тишины = 640 байт): в буфер
            # >= 3200 байт помещается без блокировки; если write вернул
            # ошибку — вывод действительно мёртв
            probe = bytes(FRAME)
            w = self._track.write(probe, 0, len(probe))
            if isinstance(w, int) and w < 0:
                ok_out = False
        except Exception:
            ok_out = False
        if not ok_out:
            raise AudioError("Android: вывод звука не работает (write)")
        # --- захват микрофона (не критичен: попробуем ещё раз позже) ---
        self._rec = None
        self._in_rate = RATE
        try:
            min_in = 0
            for r in (RATE, RATE // 2):
                try:
                    min_in = AudioRecord.getMinBufferSize(r, ch_in, fmt)
                except Exception:
                    min_in = 0
                if min_in > 0:
                    self._in_rate = r
                    break
            if min_in <= 0:
                raise AudioError("minBufferSize <= 0")
            # v3.5.39: перебор источников с пробой звука (VOICE_COMMUNICATION
            # на части телефонов молчит — см. _android_open_mic).
            rec, self._in_rate, _src, _peaks = _android_open_mic(
                autoclass, self._jb, RATE)
            if rec is None:
                raise AudioError("AudioRecord не инициализирован "
                                 "(нет разрешения?)")
            self._rec = rec
            self.mic_error = None
        except Exception as e:
            self._rec = None
            hint = self.mic_error or ""
            self.mic_error = ((hint + " " if hint else "")
                              + "Микрофон сейчас недоступен: " + str(e)[:80])
        if self._rec is not None:
            threading.Thread(target=self._capture_loop, name="hy-call-capture",
                             daemon=True).start()
        threading.Thread(target=self._play_loop, name="hy-call-play",
                             daemon=True).start()

    def _capture_loop(self):
        # читаем ровно один кадр 20 мс за раз: read() у AudioRecord считает
        # БАЙТЫ, и кадр отправки совпадает с кадром захвата — без
        # «полускоростного» голоса и лишней переклейки.
        # Если запись открыта на 8000 Гц — читаем вдвое меньше байт (те же
        # 20 мс) и интерполируем x2 до 16000 Гц (_up2).
        jb = self._jb
        # v3.5.44: чтение в short[]-буфер, если проба показала, что этот JNI-путь
        # даёт живой звук (byte[] на части прошивок молча возвращает нули)
        use_short = _MIC_READ_SHORT[0]
        # v3.5.48: preferred-режим bb — rec.read(ByteBuffer,...) без маршалинга
        self._mode_bb = False
        self._pbb = None
        if _MIC_READ_BB[0]:
            try:
                from jnius import autoclass as _ac_bb
                self._pbb = _ac_bb("java.nio.ByteBuffer").allocate(
                    FRAME if self._in_rate == RATE else FRAME // 2)
                self._mode_bb = True
            except Exception:
                self._mode_bb = False
        if not self._mode_bb:
            if use_short:
                n = (FRAME if self._in_rate == RATE else FRAME // 2) // 2
                buf = jb.make_short(n)
            else:
                n = FRAME if self._in_rate == RATE else FRAME // 2
                buf = jb.make(n)
        while self._run:
            try:
                if self._mode_bb:
                    self._pbb.clear()
                    got = self._rec.read(self._pbb,
                                         FRAME if self._in_rate == RATE
                                         else FRAME // 2, 0)
                else:
                    got = self._rec.read(buf, 0, n, 0)   # 0 = READ_BLOCKING
            except Exception:
                time.sleep(0.05)
                continue
            if got <= 0:
                time.sleep(0.01)
                continue
            try:
                if self._mode_bb:
                    raw = bytes(self._pbb.array()[:got])
                else:
                    raw = (jb.captured_short(buf, got) if use_short
                           else jb.captured(buf, got))
                if self._in_rate != RATE:
                    raw = _up2(raw)
                self._push_in(raw)
            except Exception:
                time.sleep(0.01)

    def _play_loop(self):
        # НЕПРЕРЫВНОЕ воспроизведение: тянем из _VoiceOut кадр за кадром.
        # pull() мгновенно выдаёт либо реальный кадр, либо PLC/тишину, поэтому
        # поток никогда не ждёт сеть; write() в стриминговом AudioTrack сам
        # держит такт 20 мс, упираясь в свой внутренний буфер.
        # Если трек открыт на 8000 Гц — децимируем x2 (_down2) перед write().
        jb = self._jb
        while self._run:
            try:
                pcm = self._out.pull(FRAME)
                if self._out_rate != RATE:
                    pcm = _down2(pcm)
                self._track.write(jb.playable(pcm), 0, len(pcm))
            except Exception:
                time.sleep(0.02)

    def read(self):
        if self._rec is None:
            # микрофона нет — цикл звонка в это время шлёт keepalive и ждёт
            # ретрай: как только разрешение дадут, микрофон подключится
            raise AudioError(self.mic_error or "Микрофон недоступен")
        return _MicBuf.read(self)

    def play(self, pcm):
        self._out.push(pcm)

    def close(self):
        self._run = False
        try:
            if self._rec is not None:
                self._rec.stop()
                self._rec.release()
        except Exception:
            pass
        try:
            self._track.stop()
            self._track.release()
        except Exception:
            pass


# ---------------------------------------------------------------- выбор бэкенда

def get_audio():
    try:
        import sounddevice  # noqa: F401
    except Exception:
        sounddevice = None
    if sounddevice is not None:
        try:
            return _SDAudio()
        except Exception as e:
            # sounddevice есть, но звук не открылся (микрофон занят/нет устройства)
            raise AudioError("ПК: звук не открылся: " + str(e)[:140])
    try:
        _jni()
        jnius_ok = True
    except Exception:
        jnius_ok = False
    if jnius_ok:
        try:
            return _AndroidAudio()
        except AudioError:
            raise          # точная причина — покажем её в карточке звонка
        except Exception as e:
            raise AudioError("Android: аудио не открылось: " + str(e)[:140])
    raise AudioError("Нет звука. ПК: pip install sounddevice. "
                     "Android: дай приложению доступ к микрофону "
                     "в настройках Android")
# ----------------------------------------------------------------------
# ДИЗАЙН-СИСТЕМА
# ----------------------------------------------------------------------