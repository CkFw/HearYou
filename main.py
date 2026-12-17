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
