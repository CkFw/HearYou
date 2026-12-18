# -*- coding: utf-8 -*-
# HEARYOU — приложение: экраны, цикл событий, состояние UI.


from kivy.app import App
from kivy.clock import Clock
from kivy.core.window import Window
from kivy.metrics import dp
from kivy.uix.boxlayout import BoxLayout
from kivy.uix.image import Image
import os
import sys
import time
import traceback
from hearyou.compat import _SOUND_OK, _TRAY_OK, pystray, winsound
from hearyou.audio import _SDAudio, is_phone
from hearyou.backend import Backend
from hearyou.common import (AVATAR_GIF_PATH, AVATAR_PATH, AVATAR_TEX_PATH,
                            CONFIG_PATH, DATA_HOME, NICK_RE, VERSION,
                            _RESOURCE_DIR, _SCRIPT_DIR, _bg_notify_cancel,
                            _bg_notify_start, boot_state_read, boot_state_write,
                            debug_log, ensure_file_dir, load_json, save_json)
from hearyou.design import ACCENT_BTN, BG, _apply_theme
from hearyou.ui.actions import ComposeMixin
from hearyou.ui.call_ui import CallUiMixin
from hearyou.ui.drawer import DrawerMixin
from hearyou.ui.feed import ChatViewMixin
from hearyou.ui.modals import ModalMixin
from hearyou.ui.net_events import EventsMixin
from hearyou.ui.screen_chat import ChatScreenMixin
from hearyou.ui.screen_register import RegScreenMixin
from hearyou.node import IMPORT_ERROR
class HearyouApp(RegScreenMixin, ChatScreenMixin, DrawerMixin, ChatViewMixin,
                 ComposeMixin, ModalMixin, CallUiMixin, EventsMixin, App):
    def build(self):
        # v3.0.1: версия всегда видна в заголовке окна (защита от запуска старой копии)
        try:
            self.title = "HEARYOU v" + VERSION
        except Exception:
            pass
        # v3.5.58: СТОРОЖ ЗАПУСКА. Ставим флаг «запускаюсь»; снимаем его через 12 с
        # после успешного старта (а также в on_pause/on_stop). Если при следующем
        # старте флаг ещё стоит — прошлый запуск упал или завис: тогда аварийный
        # режим — битая аватарка (частый виновник) сбрасывается, приложение
        # ГАРАНТИРОВАННО открывается.
        self._safe_boot = False
        try:
            st = boot_state_read()
            if st.get("booting"):
                crashes = int(st.get("crashes") or 0) + 1
                boot_state_write({"booting": True, "crashes": crashes})
                self._safe_boot = True
                debug_log("hearyou_error.txt",
                          "аварийный запуск: прошлый запуск упал (крах №%d) — "
                          "загрузку аватарки пропускаю" % crashes)
                # v3.5.63: файлы аватарки больше НЕ стираем — если падение
                # случилось ПОСЛЕ сохранения фото, данные валидны и просто
                # подхватятся при следующем обычном запуске. Цикл «упало —
                # не открывается» рвётся и без удаления: эту загрузку скипаем.
            else:
                boot_state_write({"booting": True, "crashes": 0})
        except Exception:
            traceback.print_exc()
        # v3.5.58: исключения в колбэках Kivy больше не убивают приложение —
        # пишем traceback в журнал и продолжаем работать
        try:
            from kivy.base import ExceptionManager

            def _hy_kivy_exc(exc):
                debug_log("hearyou_error.txt",
                          "Kivy callback: " + repr(exc) + "\n"
                          + traceback.format_exc())
                return True
            ExceptionManager.add_handler(_hy_kivy_exc)
        except Exception:
            pass
        try:
            import threading as _th

            def _hy_thread_exc(a):
                try:
                    nm = a.thread.name if a.thread is not None else "?"
                except Exception:
                    nm = "?"
                debug_log("hearyou_error.txt",
                          "Поток " + nm + ": "
                          + "".join(traceback.format_exception(
                              a.exc_type, a.exc_value, a.exc_traceback)))
            _th.excepthook = _hy_thread_exc
        except Exception:
            pass
        Clock.schedule_once(self._boot_ok, 12)
        # v3.5.63: отчёт показываем СРАЗУ (через 1.5 с), а не после 12-секундного
        # _boot_ok — раньше пользователь успевал снова выбрать фото и упасть,
        # не увидев отчёт ни разу
        if getattr(self, "_safe_boot", False):
            Clock.schedule_once(
                lambda dt: self._show_crash_report(), 1.5)
        Window.clearcolor = BG
        try:
            Window.softinput_mode = "below_target"
        except Exception:
            pass
        Window.bind(on_keyboard=self._on_back_key)
        # v3.5.32: Android — уведомление «работает в фоне» с кнопкой СТОП
        try:
            _bg_notify_start()
        except Exception:
            traceback.print_exc()
        # v2.8.1: на ПК не даём сжать окно в неюзабельное состояние
        if not is_phone():
            try:
                Window.minimum_width = dp(380)
                Window.minimum_height = dp(520)
            except Exception:
                pass
            # v3.5.55: ГАРАНТИЯ системной рамки (свернуть/развернуть/закрыть) —
            # даже если сохранённый ~/.kivy/config.ini говорит borderless=1
            # (Config.set в main.py перекрывает его до создания окна, это —
            # страховка на живом окне)
            try:
                Window.borderless = False
            except Exception:
                pass
            # v3.5.55: лого в заголовке окна И на панели задач. Иконка .exe —
            # это только файл в проводнике; живое окно SDL2 берёт иконку из
            # Window.set_icon (PNG). Без этого в таскбаре/заголовке стоял
            # стандартный логотип Kivy.
            try:
                _ic = os.path.join(_RESOURCE_DIR, "android_icon.png")
                if not os.path.isfile(_ic):
                    _ic = os.path.join(_SCRIPT_DIR, "android_icon.png")
                if os.path.isfile(_ic):
                    Window.set_icon(_ic)
                elif os.path.isfile(os.path.join(_RESOURCE_DIR, "icon.ico")):
                    # PNG не вшили (старая сборка) — конвертируем .ico в PNG
                    try:
                        from PIL import Image as _PILImage
                        _tmp = os.path.join(DATA_HOME, "hearyou_icon.png")
                        _PILImage.open(
                            os.path.join(_RESOURCE_DIR, "icon.ico")
                        ).save(_tmp, "PNG")
                        Window.set_icon(_tmp)
                    except Exception:
                        traceback.print_exc()
            except Exception:
                traceback.print_exc()
            # v3.5.2: перетаскивание файла из проводника прямо в чат
            try:
                Window.bind(on_dropfile=self._on_dropfile)
            except Exception:
                traceback.print_exc()

        # v3.1.0: своё фото-аватар из кэша
        # v3.5.76: грузим при ЛЮБОМ старте, включая аварийный. Раньше в
        # safe-boot загрузка пропускалась, а таймер через 10 с вслепую стирал
        # маркер — при этом файлы аватарки и cfg avatar_photo=True оставались
        # (v3.5.63), и следующий обычный старт грузил отравленную аватарку тем
        # же нативно падающим кодом — вылет-по-кругу возвращался со второго
        # перезапуска. Теперь маркер-ветка в _load_my_avatar всегда срабатывает
        # в build(): видит маркер — отключает аватарку, чистит файлы, снимает
        # маркер. Таймер-стиратель удалён — стирать маркер может только сама
        # загрузка.
        try:
            self._load_my_avatar()
        except Exception:
            self._my_avatar = None
        self.my_id = ""
        self.my_port = 0
        self.my_addr = ""
        self.ready_since = 0.0
        self.check_seq = 0
        self.nick_ev = None
        self._nick_state = None
        self.active_key = None
        self._chat_page_open = False
        self.modal_open = False
        self.modal_status = None
        self._modal_widgets = []
        self.menu_key = None
        self.call_open = False
        self._call_widgets = []
        self._call_timer_ev = None
        self._call_close_ev = None
        self._call_ui_watch = None
        self._mute_btn = None
        self._call_lvl = None
        self._call_lvl_col = None
        self._call_lvl_bg = None
        self._call_lvl_frac = 0.0
        self._call_lvl_w = 0.0
        self._spk_on = False
        self._spk_btn = None

        cfg = load_json(CONFIG_PATH, {})
        if not isinstance(cfg.get("audio_devices"), dict):
            cfg["audio_devices"] = {"in": -1, "out": -1}
        # v3.5.1: тема + акцент ДО создания виджетов; clearcolor — заново
        _apply_theme(str(cfg.get("theme") or "dark"),
                     str(cfg.get("accent") or "Фиолетовый"))
        try:
            Window.clearcolor = BG
        except Exception:
            pass
        _SDAudio.apply_settings(cfg)
        # v3.5.0: трей + уведомления (только ПК/Windows; на Android — заглушки)
        self._tray_icon = None
        self._tray_quit = False
        self._win_hidden = False
        self._last_notify = 0.0
        self._notif_count = 0
        _nmode = str(cfg.get("notify_mode") or "both")
        self._notify_mode = _nmode if _nmode in ("both", "nick", "count") \
            else "both"
        self._tray_minimize = bool(cfg.get("tray_minimize", True))
        self._notify_sound = bool(cfg.get("notify_sound", True))
        Window.bind(on_request_close=self._on_request_close)
        # v3.5.7: сброс счётчика уведомлений, когда окно снова в фокусе
        Window.bind(focus=self._on_win_focus)
        if (_TRAY_OK and sys.platform == "win32" and not is_phone()
                and self._tray_minimize):
            try:
                self._tray_start()
            except Exception:
                traceback.print_exc()
        nick = str(cfg.get("nick") or "")
        self._auto_login = (bool(NICK_RE.match(nick))
                            and bool(cfg.get("auto_login", True)))

        self.backend = Backend(self)
        if self._auto_login:
            # КРИТИЧНО: при автологине ник из конфига сразу в бэкенд.
            # Без этого my_nick остаётся "" — ретранслятор «подключен»,
            # но глухой: нет presence, нет подписки на want, E2E-ключ
            # строится от пустого ника и пир не может расшифровать.
            self.backend.my_nick = nick

        # v3.5.51: чаты восстанавливаются СРАЗУ при старте, а не только в
        # on_registered (который ждёт готовности сети). Раньше после
        # перезапуска боковая панель оставалась пустой до момента
        # подключения — выглядело как «чаты пропали после перезахода».
        try:
            self.backend.restore_sessions()
        except Exception:
            traceback.print_exc()

        # v3.5.52: на Android сразу определяемся с папкой файлов (Download/HearYou/files
        # при доступном хранилище) — раньше FILE_DIR переключалась только при первой
        # передаче, и до неё поиск/превью принятых файлов смотрели не туда.
        try:
            ensure_file_dir()
        except Exception:
            pass

        from kivy.uix.screenmanager import Screen, ScreenManager
        sm = ScreenManager()
        self.sm = sm
        reg = Screen(name="reg")
        reg.add_widget(self.build_reg_screen())
        sm.add_widget(reg)
        chat = Screen(name="chat")
        chat.add_widget(self.build_chat_screen())
        sm.add_widget(chat)
        sm.current = "chat" if self._auto_login else "reg"

        # v3.5.52: отрисовать восстановленные чаты СРАЗУ — restore_sessions() выше
        # наполняет backend.sessions, но refresh_chat_list() раньше вызывался только
        # по сетевым событиям (on_registered и пр.), и до коннекта боковая панель
        # оставалась пустой: «чаты пропадают после перезахода».
        try:
            self.refresh_chat_list()
        except Exception:
            traceback.print_exc()

        Clock.schedule_interval(self._drain, 0.05)
        Clock.schedule_interval(self._net_tick, 2.0)
        self.backend.start()
        return sm

    def _drain(self, dt):
        self.backend.drain(dt)

    def _on_back_key(self, win, keycode, *rest):
        # v2.3.0: «Назад» на Android закрывает модалку/drawer, а не выходит
        # из приложения; во время звонка не мешаем
        if keycode not in (27, 1001):
            return False
        if self.call_open:
            return False
        # v2.9.0: телефон — «Назад» возвращает из переписки к списку чатов
        if is_phone() and self._chat_page_open:
            self.close_chat_page()
            return True
        # v3.0.0: профиль закрывается «Назад» раньше модалок
        if getattr(self, "_prof_open", False):
            self.close_profile_screen()
            return True
        if self.modal_open:
            self.close_modal()
            return True
        # v2.8.1: на телефоне выход только двойным «Назад» — случайный тап
        # по системной кнопке не выкидывает из приложения
        if is_phone():
            now = time.time()
            if now - getattr(self, "_back_ts", 0.0) < 2.5:
                from kivy.base import stopTouchApp
                Clock.schedule_once(lambda dt: stopTouchApp(), 0)
                return True
            self._back_ts = now
            self.set_conn("Нажми «Назад» ещё раз, чтобы выйти", "warn")
            return True
        return False

    def _boot_ok(self, dt):
        """v3.5.58: приложение 12 секунд прожило — считаем запуск удачным."""
        try:
            boot_state_write({"booting": False, "crashes": 0})
        except Exception:
            pass
        if getattr(self, "_safe_boot", False):
            # v3.5.63: отчёт уже показан при старте — тут только статус
            try:
                self.set_conn("Аварийный запуск — скинь лог из отчёта", "warn")
            except Exception:
                pass

    def _crash_report_text(self):
        """v3.5.62: хвост журналов одним текстом — для экрана и для «Поделиться».
        v3.5.65: добавлен hearyou_native.txt — стек потоков при НАТИВНОМ креше
        (пишет faulthandler; без него нативный креш не оставляет следов)."""
        parts = []
        for fname in ("hearyou_native.txt", "hearyou_error.txt",
                      "hearyou_avatar_log.txt", "hearyou_logcat.txt"):
            try:
                with open(os.path.join(DATA_HOME, fname), "r",
                          encoding="utf-8", errors="replace") as f:
                    txt = f.read()[-1200:]
                if txt.strip():
                    parts.append("== " + fname + " ==" + chr(10) + txt)
            except Exception:
                pass
        return (chr(10) + chr(10)).join(parts) or "журналы пусты"

    def _show_crash_report(self):
        """v3.5.59: после аварийного запуска показываем хвост журналов на экране
        (можно заскринить и прислать) — вместо logcat/adb.
        v3.5.62: добавлена кнопка «Поделиться логом» — на Android открывает
        системное меню «поделиться текстом», на ПК копирует в буфер."""
        body = self._crash_report_text()
        from kivy.uix.label import Label as _KLabel
        from kivy.uix.scrollview import ScrollView as _SV
        lbl = _KLabel(text=body, markup=False, font_size=dp(11),
                      halign="left", valign="top",
                      size_hint=(1, None), height=dp(200),
                      color=(0.85, 0.87, 0.9, 1))
        lbl.bind(width=lambda i, w: setattr(i, "text_size", (w, None)))
        lbl.bind(texture_size=lambda i, s: setattr(i, "height", s[1]))
        sv = _SV(size_hint=(1, None), height=dp(330), bar_width=dp(2))
        sv.add_widget(lbl)
        row = BoxLayout(size_hint_y=None, height=dp(48), spacing=dp(8))
        row.add_widget(self._modal_btn("Поделиться логом", None,
                                       lambda i: self._share_log(body)))
        row.add_widget(self._modal_btn("Понятно", ACCENT_BTN,
                                       lambda i: self.close_modal()))
        self._show_modal("Отчёт после аварийного запуска", [sv, row])

    def _share_log(self, body):
        """v3.5.62: отправить журнал куда угодно (на Android — системное
        «поделиться», на ПК — буфер обмена)."""
        try:
            from kivy.core.clipboard import Clipboard
            Clipboard.copy(body)
        except Exception:
            pass
        try:
            from kivy.utils import platform as _plat
            if _plat == "android":
                from hearyou.audio import _jni
                autoclass, _ja = _jni()
                Intent = autoclass("android.content.Intent")
                JString = autoclass("java.lang.String")
                it = Intent(Intent.ACTION_SEND)
                it.setType("text/plain")
                it.putExtra(Intent.EXTRA_TEXT, JString(body))
                PyAct = autoclass("org.kivy.android.PythonActivity")
                PyAct.mActivity.startActivity(
                    Intent.createChooser(it, JString("Журнал HearYou")))
                self.set_conn("Журнал отправлен в «поделиться»", "ok")
                return
        except Exception:
            traceback.print_exc()
        self.set_conn("Журнал скопирован в буфер обмена", "ok")

    def on_pause(self):
        # v3.5.59: флаг «booting» здесь больше НЕ снимаем. Раньше он снимался —
        # и краш сразу после возврата из системного проводника (SAF) не
        # считался крахом: следующий старт шёл обычным путём и падал снова.
        return True

    def on_resume(self):
        # v3.5.59: вернулись в приложение (из проводника и т.п.) — снова под
        # наблюдением: если упадём в течение 12 с, следующий старт будет
        # аварийным сразу, а не со второй попытки
        try:
            boot_state_write({"booting": True,
                              "crashes": int(boot_state_read().get("crashes")
                                             or 0)})
        except Exception:
            pass
        try:
            Clock.unschedule(self._boot_ok)
        except Exception:
            pass
        Clock.schedule_once(self._boot_ok, 12)

    def on_stop(self):
        try:
            boot_state_write({"booting": False, "crashes": 0})
        except Exception:
            pass
        self._tray_stop()
        # v3.5.32: убрать фоновое уведомление Android при выходе
        try:
            _bg_notify_cancel()
        except Exception:
            pass
        try:
            self.backend.shutdown()
        except Exception:
            pass

    # ------------------------- v3.5.0: трей + уведомления Windows

    def _diag_line(self, text):
        """v3.5.53: строка в hearyou_diag.txt (вместе с 'tray:'-строками из
        _presence_loop это докажет, жив ли процесс, пока окно в трее)."""
        try:
            with open(os.path.join(DATA_HOME, "hearyou_diag.txt"), "a",
                      encoding="utf-8") as _f:
                _f.write(time.strftime("%H:%M:%S ") + text + "\n")
        except Exception:
            pass

    def _on_request_close(self, *args):
        """ПК: крестик окна сворачивает в трей (если включено), а не закрывает.
        Выход — через меню трея «Выход» или при выключенной опции."""
        if self._tray_quit or not self._tray_minimize \
                or not _TRAY_OK or sys.platform != "win32":
            return False
        # v3.5.53: прятать окно можно ТОЛЬКО если иконка трея реально жива.
        # Раньше pystray.run_detached мог упасть в exe (_tray_icon оставался
        # None), окно при этом пряталось — приложение «исчезало» целиком:
        # ни окна, ни иконки, юзер убивал процесс => собеседники не могли
        # доставить сообщения («закрыл в трей — не может отправить»). Теперь
        # если иконки нет — окно не прячем (пусть остаётся на экране).
        if getattr(self, "_tray_icon", None) is None:
            self._tray_start()
        if getattr(self, "_tray_icon", None) is None:
            self._diag_line("tray: иконка трея не поднялась — окно НЕ прячем")
            return False
        try:
            Window.hide()
            self._win_hidden = True
            self._diag_line("tray: окно спрятано в трей (процесс продолжает "
                            "работать, сеть активна)")
        except Exception:
            traceback.print_exc()
            return False
        return True

    def _tray_start(self):
        if self._tray_icon is not None or not _TRAY_OK:
            return
        try:
            menu = pystray.Menu(
                pystray.MenuItem("Открыть", self._tray_restore,
                                default=True),
                pystray.MenuItem("Выход", self._tray_exit))
            icon = pystray.Icon("HEARYOU", self._tray_image(),
                                "HEARYOU v" + VERSION, menu)
            icon.run_detached()
            self._tray_icon = icon
        except Exception:
            traceback.print_exc()

    def _tray_stop(self):
        icon = getattr(self, "_tray_icon", None)
        if icon is not None:
            try:
                icon.stop()
            except Exception:
                pass
        self._tray_icon = None

    def _tray_restore(self, *args):
        def _show():
            try:
                Window.show()
                # v3.5.53: известная беда SDL2 (kivy#2572) — после hide/show
                # окно возвращается чёрным/пустым, пока canvas не перерисуют.
                try:
                    Window.canvas.ask_update()
                except Exception:
                    pass
                self._win_hidden = False
                self._notif_count = 0
                self._tray_badge(0)
                self._diag_line("tray: окно показано из трея")
            except Exception:
                traceback.print_exc()
        # v3.5.7: Clock.mainthread в Kivy не существует — schedule_once
        # потокобезопасен и выполняет событие в главном потоке
        Clock.schedule_once(lambda dt: _show(), 0)

    def _popup_from_tray(self):
        """v3.5.8: входящий звонок/файл — поднять окно из трея
        (или мигнуть панелью задач, если окно просто без фокуса)."""
        try:
            if getattr(self, "_win_hidden", False):
                Window.show()
                # v3.5.53: перерисовать canvas после hide/show (kivy#2572)
                try:
                    Window.canvas.ask_update()
                except Exception:
                    pass
                self._win_hidden = False
                self._notif_count = 0
                self._tray_badge(0)
            self._win_flash()
        except Exception:
            traceback.print_exc()

    def _tray_exit(self, *args):
        self._tray_quit = True
        self._tray_stop()

        def _quit(dt):
            from kivy.base import stopTouchApp
            stopTouchApp()
        Clock.schedule_once(_quit, 0)

    def _tray_image(self):
        """Иконка трея: hearyou_icon.ico рядом с программой, иначе — рисуем
        PIL'ом фирменный пузырь со звуковой волной (как в иконке exe)."""
        from PIL import Image as PILImage, ImageDraw
        try:
            p = os.path.join(_RESOURCE_DIR, "icon.ico")
            if not os.path.isfile(p):
                p = os.path.join(_SCRIPT_DIR, "hearyou_icon.ico")
            if os.path.isfile(p):
                return PILImage.open(p).resize((64, 64))
        except Exception:
            traceback.print_exc()
        img = PILImage.new("RGBA", (64, 64), (0, 0, 0, 0))
        d = ImageDraw.Draw(img)
        d.rounded_rectangle([2, 2, 62, 62], radius=15, fill=(18, 20, 24, 255))
        d.ellipse([6, 10, 58, 46], fill=(124, 107, 240, 255))
        d.polygon([(14, 44), (14, 58), (30, 46)], fill=(124, 107, 240, 255))
        for x, h in zip((20, 26, 32, 38, 44), (8, 14, 20, 14, 8)):
            d.rounded_rectangle([x - 1, 28 - h // 2, x + 2, 28 + h // 2 + 1],
                                radius=2, fill=(255, 255, 255, 255))
        return img

    def _notify_incoming(self, sess, text, file_name=None):
        """Уведомление о входящем: только когда окно спрятано в трей или не
        в фокусе (юзер занят другим приложением). Троттлинг 1.5 с."""
        if not (getattr(self, "_win_hidden", False)
                or not getattr(Window, "focus", True)):
            return
        # v3.5.7: счётчик новых сообщений до троттлинга — каждое
        # сообщение попадает в бейдж иконки трея, сброс — при
        # показе окна или возврате фокуса
        self._notif_count = getattr(self, "_notif_count", 0) + 1
        self._tray_badge(self._notif_count)
        now = time.time()
        if now - self._last_notify < 1.5:
            return
        self._last_notify = now
        who = getattr(sess, "nick", None) or "HEARYOU"
        if file_name:
            preview = "Файл: " + str(file_name)
        else:
            preview = (text or "").replace("\n", " ").strip()[:140] \
                or "Сообщение"
        mode = getattr(self, "_notify_mode", "both")
        if mode == "count":
            title = "HEARYOU"
            msg = "Новых сообщений: %d" % self._notif_count
        elif mode == "nick":
            title = who
            msg = preview
        else:
            title = who
            msg = ("Новых: %d — " % self._notif_count) + preview
            if len(msg) > 180:
                msg = msg[:180]
        # v3.5.53: на Android уведомление уходит в шторку (ник отправителя
        # + превью сообщения/файла/ГС); там pystray-иконки нет и _tray_notify
        # всегда молча пропускал. android_notify сам вернёт False на ПК —
        # тогда работаем как раньше через тост трея.
        _shown = False
        try:
            from hearyou.notify_android import android_notify
            _shown = android_notify(title, msg)
        except Exception:
            traceback.print_exc()
        if not _shown:
            self._tray_notify(title, msg)
        self._win_flash()
        if self._notify_sound:
            self._msg_beep()

    def _tray_notify(self, title, msg):
        icon = getattr(self, "_tray_icon", None)
        if icon is None:
            return
        try:
            icon.notify(msg, title)
        except Exception:
            traceback.print_exc()

    def _tray_badge(self, n):
        """v3.5.7: счётчик новых сообщений прямо на иконке в трее
        (красный круг с числом); 0 — убрать бейдж."""
        icon = getattr(self, "_tray_icon", None)
        if icon is None or not _TRAY_OK:
            return
        try:
            img = self._tray_image()
            if n > 0:
                from PIL import ImageDraw
                d = ImageDraw.Draw(img)
                d.ellipse([36, 0, 64, 28], fill=(229, 72, 84, 255),
                          outline=(18, 20, 24, 255), width=3)
                txt = str(n) if n < 100 else "99+"
                f = None
                try:
                    from PIL import ImageFont
                    f = ImageFont.load_default(16)
                except Exception:
                    try:
                        from PIL import ImageFont
                        f = ImageFont.load_default()
                    except Exception:
                        f = None
                try:
                    d.text((50, 14), txt, fill=(255, 255, 255, 255),
                           font=f, anchor="mm")
                except Exception:
                    d.text((44, 6), txt, fill=(255, 255, 255, 255), font=f)
            icon.icon = img
        except Exception:
            traceback.print_exc()

    def _on_win_focus(self, win, focused):
        if focused:
            self._notif_count = 0
            self._tray_badge(0)

    def _msg_beep(self):
        if not _SOUND_OK:
            return
        try:
            winsound.MessageBeep()
        except Exception:
            pass

    def _win_flash(self):
        """Мигание кнопки на панели задач (FlashWindowEx) — привлекает
        внимание, даже если тосты выключены системно."""
        if sys.platform != "win32":
            return
        try:
            import ctypes
            user32 = ctypes.windll.user32
            hwnd = user32.FindWindowW(None, "HEARYOU v" + VERSION)
            if not hwnd:
                return

            class FLASHWINFO(ctypes.Structure):
                _fields_ = [("cbSize", ctypes.c_uint),
                            ("hwnd", ctypes.c_void_p),
                            ("dwFlags", ctypes.c_uint),
                            ("uCount", ctypes.c_uint),
                            ("dwTimeout", ctypes.c_uint)]

            info = FLASHWINFO(ctypes.sizeof(FLASHWINFO), hwnd,
                              0x00000003 | 0x0000000C, 0, 0)
            user32.FlashWindowEx(ctypes.byref(info))
        except Exception:
            pass

# ------------------------------------------------------------------ ЗАПУСК

# v3.5.32: ПК — один экземпляр программы (эксклюзивный файловый лок)
_SINGLE_LOCK_PATH = os.path.join(DATA_HOME, "hearyou.lock")
_SINGLE_LOCK_F = None


def _single_instance_acquire():
    """ПК: эксклюзивный лок hearyou.lock в DATA_HOME — если другой процесс
    HEARYOU уже держит его, второй запуск завершается. Android пропускает
    проверку (Pydroid держит один процесс, jnius там всегда есть). Лок
    освобождается ОС автоматически при завершении процесса."""
    global _SINGLE_LOCK_F
    try:
        import jnius  # noqa: F401 — есть только на Android
        return True
    except Exception:
        pass
    try:
        f = os.fdopen(os.open(_SINGLE_LOCK_PATH,
                              os.O_RDWR | os.O_CREAT, 0o644), "r+b")
        if os.name == "nt":
            import msvcrt
            f.seek(0)
            msvcrt.locking(f.fileno(), msvcrt.LK_NBLCK, 1)
        else:
            import fcntl
            fcntl.flock(f.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        f.seek(0)
        f.truncate()
        f.write(str(os.getpid()).encode("ascii"))
        f.flush()
        _SINGLE_LOCK_F = f
        return True
    except Exception:
        pid = ""
        try:
            with open(_SINGLE_LOCK_PATH, "rb") as fp:
                pid = fp.read(16).decode("ascii", "ignore").strip()
        except Exception:
            pass
        _single_instance_notify(pid)
        return False


def _single_instance_notify(pid):
    """Второй запуск на ПК: поднимаем существующее окно и сообщаем."""
    msg = ("HEARYOU уже запущен"
           + (" (PID " + pid + ")" if pid else "")
           + ".\nОкно в панели задач или в трее.")
    print(msg)
    if sys.platform != "win32":
        return
    try:
        import ctypes
        user32 = ctypes.windll.user32
        hwnd = user32.FindWindowW(None, "HEARYOU v" + VERSION)
        if hwnd:
            user32.ShowWindow(hwnd, 9)          # SW_RESTORE
            user32.SetForegroundWindow(hwnd)
    except Exception:
        pass
    try:
        import ctypes
        ctypes.windll.user32.MessageBoxW(
            None, msg, "HEARYOU v" + VERSION, 0x00000040)  # MB_ICONINFORMATION
    except Exception:
        pass


def main():
    print("HEARYOU v" + VERSION + ": старт")

    # v3.5.32: ПК — не даём запустить второй экземпляр
    if not _single_instance_acquire():
        raise SystemExit(0)

    if IMPORT_ERROR:
        # v2.6.1: librats ставится не везде (на Android готовых сборок нет) —
        # НЕ завершаемся: работаем в MQTT-режиме (чаты/звонки через релей).
        print("librats недоступен — режим ретранслятора (MQTT):", IMPORT_ERROR)
        try:
            with open(os.path.join(DATA_HOME, "hearyou_error.txt"),
                      "w", encoding="utf-8") as fp:
                fp.write("librats недоступен (режим ретранслятора): "
                         + IMPORT_ERROR)
        except Exception:
            pass

    # v3.5.83: называем виновника остановки loop. stopTouchApp вызывается
    # динамически (from kivy.base import stopTouchApp внутри функций kivy),
    # поэтому подмена атрибута модуля срабатывает. Единственный тихий путь
    # без stopTouchApp — «app_terminating» (SDL_APP_TERMINATING), его видно
    # по крошке «App.run() ВЕРНУЛСЯ» без предшествующего «stopTouchApp».
    try:
        import kivy.base as _kb

        _orig_stop = _kb.stopTouchApp

        def _logged_stop(*a, **k):
            try:
                debug_log("hearyou_error.txt",
                          "stopTouchApp вызван из:\n"
                          + "".join(traceback.format_stack()[:-1]))
            except Exception:
                pass
            return _orig_stop(*a, **k)

        _kb.stopTouchApp = _logged_stop
    except Exception:
        pass
    debug_log("hearyou_error.txt", "=== App.run() стартует ===")
    # v3.5.84: называем SDL-событие, остановившее loop. Логи v3.5.83
    # доказали: SIGABRT исчез (страховка работает), аватарка применяется
    # и грузится мгновенно, НО EventLoop тихо останавливается ~1 с после
    # создания текстуры аватарки — stopTouchApp в крошке вызван из finally
    # runTouchApp, т.е. quit кто-то поставил ДО него, молча. Единственный
    # тихий путь — _event_filter('app_terminating') (SDL_APP_TERMINATING,
    # активити уничтожается). Логируем ВСЕ события жизненного цикла.
    try:
        from kivy.core.window.window_sdl2 import WindowSDL as _WS

        _orig_ef = _WS._event_filter

        def _logged_ef(_self, action, *a, **k):
            try:
                if str(action).startswith("app_"):
                    debug_log("hearyou_error.txt",
                              "SDL event: " + str(action))
            except Exception:
                pass
            return _orig_ef(_self, action, *a, **k)

        _WS._event_filter = _logged_ef
    except Exception:
        pass
    try:
        HearyouApp().run()
    except BaseException:
        err = traceback.format_exc()
        print("HEARYOU: ОШИБКА:")
        print(err)
        try:
            with open(os.path.join(DATA_HOME, "hearyou_error.txt"),
                      "w", encoding="utf-8") as fp:
                fp.write(err)
        except Exception:
            pass
        try:
            input("[Нажми Enter чтобы закрыть] ")
        except Exception:            pass
    debug_log("hearyou_error.txt",
              "=== App.run() ВЕРНУЛСЯ (EventLoop остановлен) ===")
    # v3.5.84: снимок logcat ИМЕННО в момент остановки loop — из буфера ещё
    # живого процесса видно, кто уничтожил активити (java-исключение,
    # finish(), ActivityManager) — при следующем старте это уже вымыто.
    try:
        import subprocess as _spq
        _qout = _spq.run(["logcat", "-d"], stdout=_spq.PIPE,
                         stderr=_spq.DEVNULL,
                         timeout=6).stdout.decode("utf-8", "replace")
        if _qout.strip():
            _qtail = _qout[-60000:]
            from hearyou.common import DATA_HOME as _DHQ
            with open(os.path.join(_DHQ, "hearyou_quit_logcat.txt"),
                      "w", encoding="utf-8", errors="replace") as _fq:
                _fq.write(_qtail)
            try:
                from hearyou import andstore as _asq
                _asq.ms_append("hearyou_quit_logcat.txt", _qtail)
            except Exception:
                pass
    except Exception:
        pass
    # v3.5.83: НЕ даём интерпретатору финализироваться. Дамп краша v3.5.82
    # показал точный механизм «вылета при закрытии»: EventLoop.quit →
    # App.run() вернулся → CPython финализируется → ещё живое событие тапа
    # доходит до PyGILState_Ensure → take_gil видит tstate_must_exit →
    # PyThread_exit_thread → pthread_exit → TLS-деструктор libSDL2 зовёт
    # DetachCurrentThread на Java-потоке с живыми Java-кадрами → ART SIGABRT
    # «attempting to detach while still running code» → системный диалог
    # «приложение вылетело» при КАЖДОМ закрытии. Блокирующий сон держит
    # main-поток живым: активити уже доуничтожается своим ходом, процесс
    # остаётся кэшированным и убирается системой без краша.
    try:
        from kivy.utils import platform as _pf
        if _pf == "android":
            import time as _t
            while True:
                _t.sleep(60)
    except Exception:
        pass
