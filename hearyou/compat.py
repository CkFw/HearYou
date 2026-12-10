# -*- coding: utf-8 -*-
# HEARYOU — опциональные зависимости: всё, чего может не быть на
# конкретной платформе (Android/ПК). Каждый флаг *_OK говорит,
# доступна ли библиотека; код обязан проверять флаги, а не ловить
# ImportError в каждом модуле.


# v3.4.14 HY-OPUS: кодек Opus для голоса по MQTT-ретрансятору (опционально).
# На ПК достаточно "pip install opuslib" (нужна нативная libopus); где opuslib
# нет (Android) — автоматический фолбэк на прежнюю схему base64-PCM+zlib.
try:
    import opuslib
    _OPUS_OK = True
except Exception:
    opuslib = None
    _OPUS_OK = False

# v3.4.17: встроенный плеер видео/аудио работает только с ffpyplayer; без него
# Kivy подставляет null-провайдер (видео молча не играет) — заранее знаем это.
try:
    import ffpyplayer  # noqa: F401
    _VIDEO_OK = True
except Exception:
    ffpyplayer = None
    _VIDEO_OK = False

# v3.5.0: трей + уведомления Windows (pystray + winsound). Всё опционально:
# без pystray приложение работает как раньше — просто без сворачивания в трей.
try:
    import pystray  # noqa: F401
    _TRAY_OK = True
except Exception:
    pystray = None
    _TRAY_OK = False

try:
    import winsound  # noqa: F401
    _SOUND_OK = True
except Exception:
    winsound = None
    _SOUND_OK = False

try:
    import numpy as _np
except Exception:
    _np = None