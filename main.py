#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""HEARYOU — точка входа.

Pydroid 3: открой этот файл и нажми ▶.
ПК:        python main.py
"""
import os
import traceback

# v3.5.59: хлебные крошки — сам факт запуска процесса в журнал (помогает
# отличить «не дошло до Python» от «упало в Kivy»)
try:
    from hearyou.common import VERSION as _V, debug_log as _dlog
    _dlog("hearyou_error.txt", "=== процесс запущен, v" + _V + " ===")
except Exception:
    pass

# v3.5.65: faulthandler — при НАТИВНОМ креше (SIGSEGV/SIGABRT внутри SDL, libjpeg,
# GL-драйвера) Python try/except бессилен и в hearyou_error.txt не попадает НИЧЕГО.
# faulthandler успевает записать стек ВСЕХ потоков в отдельный файл — по нему видно
# точное место смерти даже для нативного креша. Включается максимально рано.
try:
    import faulthandler as _fh_mod
    from hearyou.common import DATA_HOME as _DH, LOG_MIRROR_DIR as _LMD
    # v3.5.68: файл стека пишем в ПЕРВУЮ доступную внешнюю папку (Download
    # напрямую / Android/data — виден с ПК по USB); не вышло — в приватную
    _fh_file = None
    for _d in (_LMD,
               "/storage/emulated/0/Android/data/org.hearyou.hearyou/files/"
               "hearyou_logs", _DH):
        try:
            if _d != _DH and not os.path.isdir(_d):
                os.makedirs(_d)
            _fh_file = open(os.path.join(_d, "hearyou_native.txt"), "a",
                            encoding="utf-8", errors="replace")
            break
        except Exception:
            _fh_file = None
    if _fh_file is None:
        _fh_file = open(os.path.join(_DH, "hearyou_native.txt"), "a",
                        encoding="utf-8", errors="replace")
    _fh_mod.enable(_fh_file, all_threads=True)
except Exception:
    pass

# v3.5.68: снимок logcat при старте — в системном буфере остаётся нативный
# краш ПРЕДЫДУЩЕГО запуска (SIGSEGV/SIGABRT с адресами и библиотекой).
# Пишем в приватную папку и во все внешние зеркала.
def _dump_logcat_snapshot():
    try:
        import subprocess as _sp
        _out = _sp.run(["logcat", "-d", "-t", "400"], stdout=_sp.PIPE,
                       stderr=_sp.DEVNULL, timeout=6).stdout.decode(
                           "utf-8", "replace")
        if not _out.strip():
            return
        from hearyou.common import DATA_HOME as _DH2
        with open(os.path.join(_DH2, "hearyou_logcat.txt"), "w",
                  encoding="utf-8", errors="replace") as _f:
            _f.write(_out[-40000:])
        try:
            from hearyou.common import LOG_MIRROR_DIR as _LMD2, _LOG_MIRROR_ON
            if _LOG_MIRROR_ON:
                for _d2 in (_LMD2,
                            "/storage/emulated/0/Android/data/"
                            "org.hearyou.hearyou/files/hearyou_logs"):
                    try:
                        if not os.path.isdir(_d2):
                            os.makedirs(_d2)
                        with open(os.path.join(_d2, "hearyou_logcat.txt"),
                                  "w", encoding="utf-8",
                                  errors="replace") as _f2:
                            _f2.write(_out[-40000:])
                    except Exception:
                        pass
                try:
                    from hearyou import andstore as _as2
                    _as2.ms_append("hearyou_logcat.txt",
                                   _out[-4000:])
                except Exception:
                    pass
        except Exception:
            pass
    except Exception:
        pass

try:
    _dump_logcat_snapshot()
except Exception:
    pass


# v3.5.79: официальная семантика Android (source.android.com/docs/core/tests/debug):
# при НАТИВНОМ краше система сама пишет базовый дамп в logcat — сигнал (SIGSEGV/
# SIGABRT), fault addr и бэктрейс с именами .so-библиотек, в буфер crash (тег DEBUG)
# и в main (тег F libc). Python-оий try/except этот краш не ловит, faulthandler
# пишет только питоновские кадры (hearyou_native.txt), поэтому ИМЯ библиотеки, в
# которой умер процесс, достаётся только из logcat ПРЕДЫДУЩЕГО запуска. Вытаскиваем
# эти строки при старте и приклеиваем в hearyou_avatar_log.txt — его хвост с v3.5.73
# показывается в окне ошибки, так что имя библиотеки-убийцы видно прямо в попапе
# и в файле, который реально отправляют с телефона.
def _dump_native_crash_trace():
    try:
        import subprocess as _sp
        import re as _re
        _chunks = []
        for _cmd in (["logcat", "-d", "-b", "crash", "-t", "8000"],
                     ["logcat", "-d", "-t", "2500"]):
            try:
                _chunks.append(_sp.run(_cmd, stdout=_sp.PIPE,
                                       stderr=_sp.DEVNULL,
                                       timeout=6).stdout.decode("utf-8",
                                                                "replace"))
            except Exception:
                pass
        _pat = _re.compile(r"Fatal signal|SIGSEGV|SIGABRT|SIGBUS|SIGILL"
                           r"|F DEBUG|FATAL EXCEPTION|>>> "
                           r"|Build fingerprint|Abort message|backtrace:")
        _lines, _seen = [], set()
        for _txt in _chunks:
            for _ln in _txt.splitlines():
                if _pat.search(_ln) and _ln not in _seen:
                    _seen.add(_ln)
                    _lines.append(_ln)
        if not _lines:
            return
        try:
            _v = _V
        except Exception:
            _v = "?"
        _block = ("\n=== нативный краш ПРЕДЫДУЩЕГО запуска (вытащен из logcat "
                  "при старте, v" + _v + ") ===\n"
                  # v3.5.80: дамп пишется ЦЕЛИКОМ. Раньше брался хвост
                  # _lines[-120:] — а смысл всей выкладки в её ГОЛОВЕ:
                  # «Fatal signal», «Abort message», «>>> pid … >>>» и кадры
                  # #00-#20, где видно имя библиотеки-убийцы. Тумбстоун длиннее
                  # 120 строк, поэтому в hearyou_crash.txt попадали только
                  # безымянные «кишки» ART-интерпретатора (кадры #99+), и
                  # виновника по логу найти было нельзя.
                  + "\n".join(_lines)
                  + "\n=== конец дампа нативного краша ===\n")
        try:
            from hearyou.common import DATA_HOME as _DH3
            _targets = [os.path.join(_DH3, "hearyou_avatar_log.txt"),
                        os.path.join(_DH3, "hearyou_crash.txt")]
            try:
                from hearyou.common import LOG_MIRROR_DIR as _LMD3, \
                    _LOG_MIRROR_ON as _LON3
                if _LON3:
                    _targets.append(os.path.join(_LMD3, "hearyou_crash.txt"))
                    _targets.append(os.path.join(
                        "/storage/emulated/0/Android/data/org.hearyou.hearyou"
                        "/files/hearyou_logs", "hearyou_crash.txt"))
            except Exception:
                pass
            for _i, _t in enumerate(_targets):
                try:
                    if _i == 0:
                        with open(_t, "a", encoding="utf-8",
                                  errors="replace") as _f:
                            _f.write(_block)
                    else:
                        with open(_t, "w", encoding="utf-8",
                                  errors="replace") as _f:
                            _f.write(_block)
                except Exception:
                    pass
            # v3.5.81: зеркало дампа через MediaStore.Downloads. Прямой путь
            # Download/hearyou_logs на Android 11+ (scoped storage) молча не
            # пишется, а Android/data проводники не показывают — поэтому
            # «никакого лога нет». ms_append кладёт файл в Download/
            # hearyou_logs БЕЗ разрешений, виден любым проводником и по USB.
            try:
                from hearyou import andstore as _as3
                _as3.ms_append("hearyou_crash.txt", _block)
            except Exception:
                pass
        except Exception:
            pass
    except Exception:
        pass


try:
    _dump_native_crash_trace()
except Exception:
    pass


def _android_request_permissions():
    # v3.5.39: Android 6.0+ — опасные разрешения запрашиваются в рантайме.
    # В манифесте их мало: без запроса AudioRecord.getState() != 1 (не работает
    # микрофон: звонки и голосовые), Camera.open() кидает Exception (нет вебки).
    # В Pydroid 3 это делал сам Pydroid, в APK — обязаны мы.
    try:
        from android.permissions import Permission, request_permissions
    except Exception:
        return
    try:
        request_permissions([
            Permission.RECORD_AUDIO,
            Permission.CAMERA,
            # v3.5.48: нужен для копии файла в Download/HearYou на Android < 10
            # (MediaStore.Downloads там нет). На Android 10+ система его игнорирует.
            Permission.WRITE_EXTERNAL_STORAGE,
            # v3.5.53: Android 13+ — без этого разрешения уведомления в шторке
            # не показываются вовсе (молча отбрасываются системой)
            Permission.POST_NOTIFICATIONS,
        ])
    except Exception:
        pass


def _show_fatal(exc):
    err = "".join(traceback.format_exception(type(exc), exc, exc.__traceback__))
    traceback.print_exc()
    try:
        from hearyou.common import DATA_HOME
        with open(os.path.join(DATA_HOME, "hearyou_error.txt"),
                  "w", encoding="utf-8") as fp:
            fp.write(err)
    except Exception:
        pass
    try:
        from kivy.app import App
        from kivy.core.window import Window
        from kivy.uix.label import Label
        from kivy.uix.scrollview import ScrollView

        class _FatalApp(App):
            def build(self):
                Window.clearcolor = (0.07, 0.08, 0.09, 1)
                lbl = Label(text="[color=#ff6b6b][b]HEARYOU: ОШИБКА ЗАПУСКА[/b][/color]\n\n"
                                 + err.replace("&", "&amp;").replace("<", "&lt;")
                                      .replace("[", "&lbrack;"),
                            markup=True,
                            size_hint=(1, None),
                            halign="left",
                            valign="top")
                lbl.bind(width=lambda *a: setattr(lbl, "text_size",
                                                  (lbl.width, None)))
                lbl.bind(texture_size=lambda *a: setattr(lbl, "height",
                                                         lbl.texture_size[1]))
                sv = ScrollView()
                sv.add_widget(lbl)
                return sv

        _FatalApp().run()
    except Exception:
        pass


def _kivy_window_config():
    # v3.5.55: на ПК — ОБЫЧНОЕ окно с системной рамкой (свернуть/развернуть/
    # закрыть). Раньше сохранённый ~/.kivy/config.ini мог держать
    # fullscreen=1/borderless (от прошлых запусков/других программ) — и окно
    # HEARYOU открывалось без рамки. Config.set ДО создания окна перекрывает
    # сохранённый конфиг на этот запуск. На Android не трогаем (там свой
    # полноэкранный режим и эти ключи ни к чему).
    try:
        import jnius  # noqa: F401
        return  # Android — не трогаем
    except Exception:
        pass
    try:
        from kivy.config import Config
        Config.set("graphics", "fullscreen", "0")
        Config.set("graphics", "borderless", "0")
        Config.set("graphics", "resizable", "1")
    except Exception:
        pass


if __name__ == "__main__":
    _kivy_window_config()
    try:
        from hearyou.ui.app import main
    except Exception as exc:
        _show_fatal(exc)
    else:
        _android_request_permissions()
        try:
            main()
        except Exception as exc:
            _show_fatal(exc)
