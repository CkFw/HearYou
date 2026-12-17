# -*- coding: utf-8 -*-
# HEARYOU — выдвижная панель: профиль, список чатов, новый чат.


from kivy.animation import Animation
from kivy.clock import Clock
from kivy.core.image import Image as CoreImage
from kivy.graphics import Color
from kivy.graphics import Rectangle
from kivy.metrics import dp
from kivy.uix.anchorlayout import AnchorLayout
from kivy.uix.boxlayout import BoxLayout
from kivy.uix.gridlayout import GridLayout
from kivy.uix.label import Label
from kivy.uix.scrollview import ScrollView
from kivy.uix.widget import Widget
import base64
import io
import os
import threading
import time
from hashlib import md5
import traceback
from hearyou.audio import is_phone
from hearyou.common import (ACCENT_BTN, AVATAR_GIF_PATH, AVATAR_LOAD_MARKER,
                            AVATAR_PATH, AVATAR_TEX_PATH, CONFIG_PATH,
                            DATA_HOME, HIST_PAGE, MUTED, OK, PEERS_PATH,
                            VERSION, debug_log, esc, load_json, load_store,
                            read_enc_file, save_json, write_enc_file)
from hearyou.design import (AV_COLORS, AnimatedAvatar, BG, FIELD, GRAY_BTN,
                            ON_ANDROID, ROW, ROW_ACTIVE, RoundButton, SURFACE,
                            TXT, TXT_MUTED, _avatar_gif, _avatar_square_jpeg,
                            avatar_convert_android, avatar_label,
                            avatar_read_bytes, avatar_texture_from_jpeg,
                            avatar_texture_java, card_bg, divider,
                            hint_label, icon_button, nick_color, photo_avatar,
                            status_label, styled_button, styled_input)
class DrawerMixin:
    def _avlog(self, msg):
        """v3.5.58: пошаговый журнал аватарки (hearyou_avatar_log.txt) — по нему
        видно, на каком шаге зависло/упало, если такое повторится."""
        debug_log("hearyou_avatar_log.txt", msg)

    def _show_error_popup(self, err):
        """v3.5.69: ошибка фото — всплывающее окно с текстом. Раньше ошибка
        молча писалась в статус-строку, которую никто не видит (жалоба:
        «жму Выбрать — и ничего не происходит»)."""
        try:
            from kivy.core.window import Window
            _w = Window.width - dp(60)
        except Exception:
            _w = dp(280)
        try:
            from kivy.uix.popup import Popup
            from kivy.uix.label import Label
            txt = "Не удалось открыть фото:\n" + repr(err)[:400]
            # v3.5.73: хвост аватарочного лога прямо в окне — скриншот
            # этого окна заменяет файл hearyou_avatar_log.txt.
            try:
                _lp = os.path.join(DATA_HOME, "hearyou_avatar_log.txt")
                if os.path.isfile(_lp):
                    with open(_lp, "r", encoding="utf-8",
                              errors="replace") as _f:
                        _tail = _f.read()[-1000:]
                    txt += "\n\n--- лог (последние строки) ---\n" + _tail
            except Exception:
                pass
            lbl = Label(text=txt, halign="left", valign="top",
                        text_size=(_w, None))
            Popup(title="Фото не установлено", content=lbl,
                  size_hint=(0.95, None), height=dp(260)).open()
        except Exception:
            pass

    def _build_sidebar(self, root, phone):
        """v2.9.0: панель чатов. ПК — всегда видна слева (280dp),
        телефон — отдельный экран на всю ширину."""
        w = root.width if phone else dp(280)
        self._sb_w = w
        d = BoxLayout(orientation="vertical", size_hint=(None, 1), width=w,
                      pos=(0, 0), padding=[dp(12), dp(12)], spacing=dp(10))
        # v3.1.8: на телефоне разделительную линию НЕ рисуем. Она ставится
        # только биндингом pos, который на телефоне не срабатывает (drawer
        # всегда в (0,0)), и оставалась в позиции момента сборки
        # (root.width=100 по умолчанию) — тонкая белая вертикальная линия
        # у левого края экрана.
        self._drawer_ln = None
        with d.canvas.before:
            Color(*SURFACE)
            self._drawer_bg = Rectangle(pos=d.pos, size=d.size)
            if not phone:
                Color(1, 1, 1, 0.06)
                self._drawer_ln = Rectangle(pos=(w - dp(1), 0),
                                            size=(dp(1), 1))

        def _dpos(i, p):
            self._drawer_bg.pos = p
            ln = self._drawer_ln
            if ln is not None:
                ln.pos = (p[0] + i.width - dp(1), p[1])

        def _dsize(i, s):
            self._drawer_bg.size = s
            ln = self._drawer_ln
            if ln is not None:
                ln.size = (dp(1), s[1])

        d.bind(pos=_dpos, size=_dsize)
        self.drawer = d

        # ---- v3.0.0: минимум — свой аватар (тап -> профиль) и кнопка «+»
        top = BoxLayout(size_hint=(1, None), height=dp(52), spacing=dp(10))
        # v3.1.4: если своё фото установлено — сразу показываем его в панели
        # (раньше после перезапуска в панели оставался цветной кружок,
        # а фото было только на экране профиля)
        core = getattr(self, "_my_avatar", None)
        if core is not None:
            av = photo_avatar(core, dp(48))
            av.pos_hint = {"center_y": 0.5}
            # у фото-аватара нет внутренней метки — добавляем пустую, чтобы
            # on_node_ready/on_registered могли спокойно писать .text
            av.add_widget(Label(text="", size_hint=(1, 1),
                                pos_hint={"x": 0, "y": 0}, opacity=0))
        else:
            av = avatar_label(self.backend.my_nick or "", dp(48))
            av.pos_hint = {"center_y": 0.5}
            try:
                av._av_col.rgba = self._my_acolor()
            except Exception:
                pass
        self._drawer_av = av
        self.drawer_avatar = av.children[0]

        def _open_prof(w, touch):
            if w.collide_point(*touch.pos):
                self.open_profile_screen()
                return True
            return False
        av.bind(on_touch_down=_open_prof)
        top.add_widget(av)
        top.add_widget(Widget(size_hint=(1, 1)))
        plus = icon_button("+", ACCENT_BTN, font=26)
        plus.size_hint_y = None
        plus.height = dp(48)
        plus.bind(on_release=lambda i: self.new_chat())
        self.new_chat_btn = plus
        top.add_widget(plus)
        d.add_widget(top)

        d.add_widget(divider())

        # ---- список чатов
        cap = status_label()
        cap.text = "[b]ЧАТЫ[/b]"
        cap.color = TXT_MUTED
        d.add_widget(cap)
        scroll = ScrollView(do_scroll_x=False, bar_width=dp(3),
                            bar_color=(1, 1, 1, 0.15))
        self.chat_list_grid = GridLayout(cols=1, size_hint_y=None,
                                         spacing=dp(4), padding=[0, dp(2)])
        self.chat_list_grid.bind(minimum_height=self.chat_list_grid.setter(
            "height"))
        scroll.add_widget(self.chat_list_grid)
        # v3.5.18: прокрутка списка — аватарка свернутого звонка едет вместе
        # со строкой чата
        scroll.bind(scroll_y=lambda i, v: self._place_call_bubble()
                    if getattr(self, "_call_min", False) else None)
        d.add_widget(scroll)

        root.add_widget(d)

    # ---------------------------------------------------------------- открыть/закрыть
    # ------------------- v2.9.0: навигация «список чатов ↔ переписка»
    def open_chat_page(self, *a):
        """Телефон: простое вкл/выкл. Список чатов прячется ЦЕЛИКОМ,
        страница выезжает справа над чистым фоном — боковая панель
        позади чата не видна вообще (v3.2.1)."""
        if not is_phone() or self._chat_page_open:
            return
        self._chat_page_open = True
        r = self.chat_root
        try:
            self.drawer.opacity = 0
        except Exception:
            pass
        Animation(x=r.x, d=0.22, t="out_quad").start(self.conv_page)

    def close_chat_page(self, *a):
        """Телефон: вернуться к списку чатов."""
        if not is_phone() or not self._chat_page_open:
            return
        self._chat_page_open = False
        try:
            self.msg_input.focus = False
        except Exception:
            pass
        r = self.chat_root
        # v3.2.1: список возвращается сразу — страница уезжает поверх него
        try:
            self.drawer.opacity = 1
        except Exception:
            pass
        Animation(x=r.x + r.width, d=0.22, t="out_quad").start(self.conv_page)

    # --------------------------------------- v3.0.0: панель, профиль, аватар
    def toggle_sidebar(self, *a):
        """ПК: показать/скрыть панель чатов."""
        if is_phone() or getattr(self, "chat_root", None) is None:
            return
        self._sb_visible = not getattr(self, "_sb_visible", True)
        self._pc_sync()

    def _my_acolor(self):
        """Цвет своего аватара: сохранённый выбор или по хешу ника."""
        try:
            idx = int(load_json(CONFIG_PATH, {}).get("avatar_color", -1))
        except Exception:
            idx = -1
        if 0 <= idx < len(AV_COLORS):
            return AV_COLORS[idx]
        try:
            return nick_color(self.backend.my_nick or "")
        except Exception:
            return AV_COLORS[0]

    def _pick_acolor(self, idx):
        """Выбор цвета аватара в профиле — применяется сразу."""
        cfg = load_json(CONFIG_PATH, {})
        cfg["avatar_color"] = int(idx)
        save_json(CONFIG_PATH, cfg)
        # v3.1.4: при установленном фото цвет не применяем — иначе Color
        # тинтует (перекрашивает) саму фотографию
        if getattr(self, "_my_avatar", None) is None:
            for w in (getattr(self, "_prof_av", None),
                      getattr(self, "_drawer_av", None)):
                try:
                    w._av_col.rgba = AV_COLORS[int(idx)]
                except Exception:
                    pass
        try:
            self.backend.push_my_prof()
        except Exception:
            pass

    # ------------------ v3.1.0: фото-аватар (выбор файла, применение, кэш)
    def _load_my_avatar(self):
        self._my_avatar = None
        self._avlog("старт: загрузка аватарки")
        # v3.5.71: защита от вылета-по-кругу. Native-краш при загрузке try/except
        # не ловит: если приложение умерло ПРИ прошлой загрузке аватарки, маркер
        # остался — на этом старте аватарку отключаем и чистим, чтобы приложение
        # вообще запустилось (иначе Android перезапускает его по кругу).
        try:
            if os.path.isfile(AVATAR_LOAD_MARKER):
                os.remove(AVATAR_LOAD_MARKER)
                self._avlog("старт: ПРОПУСК аватарки — прошлый старт умер при её "
                            "загрузке, сбрасываю флаги и файлы")
                cfg = load_json(CONFIG_PATH, {})
                cfg["avatar_photo"] = False
                cfg["avatar_gif"] = False
                save_json(CONFIG_PATH, cfg)
                for _p in (AVATAR_PATH, AVATAR_GIF_PATH, AVATAR_TEX_PATH):
                    try:
                        os.remove(_p)
                    except Exception:
                        pass
                return
            with open(AVATAR_LOAD_MARKER, "w") as f:
                f.write("loading")
        except Exception:
            pass
        try:
            cfg = load_json(CONFIG_PATH, {})
            if cfg.get("avatar_photo") and os.path.isfile(AVATAR_PATH):
                # v3.1.9: через BytesIO — без кэша текстур по имени файла
                # v3.5.56: GIF-аватар грузим из реального файла — Kivy крутит
                # анимацию GIF только из файла (BytesIO не анимируется)
                if (cfg.get("avatar_gif") and os.path.isfile(AVATAR_GIF_PATH)
                        and not ON_ANDROID):   # v3.5.67: на телефоне без PIL-анимации
                    # v3.5.57: проверяем, что GIF-кэш валиден, прежде чем отдать
                    # его нативному загрузчику (битый файл ронял приложение)
                    try:
                        with open(AVATAR_GIF_PATH, "rb") as f:
                            head = f.read(6)
                    except Exception:
                        head = b""
                    if head[:4] == b"GIF8":
                        try:
                            from PIL import Image
                            with Image.open(AVATAR_GIF_PATH) as im:
                                im.load()
                            # v3.5.66: свой плеер кадров (PIL + Texture), БЕЗ
                            # нативного декодера SDL_image, который падал нативно
                            self._my_avatar = AnimatedAvatar(AVATAR_GIF_PATH)
                        except Exception:
                            self._my_avatar = None
                            cfg["avatar_gif"] = False
                    else:
                        cfg["avatar_gif"] = False
                if self._my_avatar is None:
                    data = read_enc_file(AVATAR_PATH)
                    # v3.5.57: PIL-проверка перед CoreImage — битый/обрезанный JPEG
                    # (например, приложение убили посреди записи) валит нативный
                    # загрузчик segfault'ом при запуске. Лечим: файл прочь, флаги
                    # в false, приложение стартует без аватарки.
                    ok = False
                    if ON_ANDROID:
                        # v3.5.67: на телефоне БЕЗ Pillow — проверяем только
                        # JPEG-сигнатуру; декодирует системный CoreImage ниже
                        ok = data[:3] == b"\xff\xd8\xff"
                    else:
                        try:
                            from PIL import Image
                            with Image.open(io.BytesIO(data)) as im:
                                # v3.5.57: именно полная декодация (load), verify()
                                # пропускает обрезанные JPEG
                                im.load()
                            ok = True
                        except Exception:
                            ok = False
                    if ok:
                        # v3.5.71: на Android — java-декодер + GL-текстура, БЕЗ
                        # SDL_image/CoreImage и БЕЗ PIL (оба роняли процесс)
                        try:
                            self._my_avatar = avatar_texture_from_jpeg(
                                data, log=self._avlog)
                        except Exception:
                            traceback.print_exc()
                            self._my_avatar = None
                        try:
                            os.remove(AVATAR_LOAD_MARKER)
                        except Exception:
                            pass
                    else:
                        self._avlog("старт: JPEG-аватарка битая — сбрасываю")
                        try:
                            os.remove(AVATAR_PATH)
                        except Exception:
                            pass
                        cfg["avatar_photo"] = False
                        cfg["avatar_gif"] = False
                    if not cfg.get("avatar_photo"):
                        try:
                            save_json(CONFIG_PATH, cfg)
                        except Exception:
                            pass
        except Exception:
            self._my_avatar = None
        # v3.5.71: дошли до конца живыми — маркер больше не нужен
        try:
            os.remove(AVATAR_LOAD_MARKER)
        except Exception:
            pass

    def _swap_av_widget(self, old, new):
        if old is None or new is None:
            return
        p = old.parent
        if p is None:
            return
        ph = old.pos_hint
        # v3.1.4: сохраняем позицию в children родителя. add_widget без
        # индекса вставляет новый виджет в children[0], а для BoxLayout это
        # ПОСЛЕДНИЙ слот раскладки — поэтому в панели аватар «перепрыгивал»
        # в конец ряда (менялся местами с кнопкой «+»).
        idx = p.children.index(old)
        p.remove_widget(old)
        if ph:
            new.pos_hint = dict(ph)
        p.add_widget(new, index=idx)

    def _apply_my_avatar_widgets(self):
        core = getattr(self, "_my_avatar", None)
        prof = getattr(self, "_prof_av", None)
        if prof is not None:
            if core is not None:
                new = photo_avatar(core, dp(92))
            else:
                new = avatar_label(self.backend.my_nick or "", dp(92))
                try:
                    new._av_col.rgba = self._my_acolor()
                except Exception:
                    pass

            def _tap(w, touch):
                if w.collide_point(*touch.pos):
                    self._open_avatar_picker()
                    return True
                return False
            new.bind(on_touch_down=_tap)
            self._swap_av_widget(prof, new)
            self._prof_av = new
        dav = getattr(self, "_drawer_av", None)
        if dav is not None:
            if core is not None:
                new = photo_avatar(core, dp(48))
            else:
                new = avatar_label(self.backend.my_nick or "", dp(48))
                try:
                    new._av_col.rgba = self._my_acolor()
                except Exception:
                    pass

            def _tap2(w, touch):
                if w.collide_point(*touch.pos):
                    self.open_profile_screen()
                    return True
                return False
            new.bind(on_touch_down=_tap2)
            self._swap_av_widget(dav, new)
            self._drawer_av = new

    def _open_avatar_picker(self):
        """Выбор файла фото (ПК: домашняя папка/Pictures; Android: DCIM и т.п.).
        v3.5.56: на ПК сначала НАТИВНЫЙ проводник ОС (тот же механизм, что у
        «Файл» — Windows-диалог в worker-потоке / zenity); Kivy-выборщик остаётся
        запасным вариантом, если системного диалога нет."""
        if self.modal_open:
            return
        try:
            from kivy.utils import platform as _plat
        except Exception:
            _plat = ""
        if _plat != "android":
            native = self._native_pick_file(
                title="Выбрать фото или GIF для профиля", imgfilter=True)
            if native == "__cancel__":
                return
            if native:
                self._set_avatar_photo(native)
                return
        # v3.5.64: SAF-проводник (уход в системную activity) на телефоне БОЛЬШЕ НЕ
        # используется. У владельца репозитория он стабильно валил приложение при
        # возврате: пока открыта чужая activity, процесс приложения на паузе — и
        # система (или OEM-убийца фона на Xiaomi/Huawei и т.п.) убивает его; на
        # возврате мёртвый процесс перезапускается и падает. Известная боль
        # p4a/Kivy (python-for-android#1844, kivy#5309). В v1.0.0 аватарка ставилась
        # встроенным FileChooserListView БЕЗ выхода из приложения — и на его телефоне
        # это работало. Возвращаем именно его: GIF-фильтр на месте, путь из
        # /storage/emulated/0 на телефоне доступен (WRITE_EXTERNAL_STORAGE в правах).
        # SAF-метод _android_pick_avatar оставлен в коде, но не вызывается.
        start = os.path.expanduser("~")
        for cand in (os.path.expanduser("~/Pictures"),
                     "/storage/emulated/0/DCIM/Camera",
                     "/storage/emulated/0/Pictures",
                     "/storage/emulated/0/Download",
                     "/storage/emulated/0",
                     os.path.expanduser("~/DCIM")):
            if cand and os.path.isdir(cand):
                start = cand
                break
        try:
            from kivy.uix.filechooser import FileChooserListView
        except Exception:
            self.set_conn("Не удалось открыть выбор файлов", "bad")
            return
        fc = FileChooserListView(path=start, size_hint=(1, None),
                                 height=dp(300),
                                 filters=["*.jpg", "*.jpeg", "*.png",
                                          "*.gif", "*.webp", "*.bmp"])
        # v3.1.3: навигация — «вверх», «домой» и выбор диска (ПК) / быстрые
        # папки (Android). Без неё из домашней папки не добраться до других
        # дисков, а подняться выше стартовой папки вообще невозможно.
        def _go(p):
            try:
                if p and os.path.isdir(p):
                    fc.path = p
            except Exception:
                pass

        nav = BoxLayout(size_hint=(None, 1), spacing=dp(6))
        nav.bind(minimum_width=nav.setter("width"))
        hnav = ScrollView(size_hint=(1, None), height=dp(36),
                          do_scroll_y=False, bar_width=dp(2))
        hnav.add_widget(nav)
        # v3.1.5: прежние символы-эмодзи (стрелка вверх, домик) в шрифте
        # Kivy (Roboto) отсутствуют — Windows рисует пустые квадраты (tofu).
        nav.add_widget(self._nav_btn("Вверх", GRAY_BTN, lambda i: _go(
            os.path.dirname(os.path.normpath(str(fc.path))))))
        nav.add_widget(self._nav_btn("Дом", GRAY_BTN,
                                     lambda i: _go(os.path.expanduser("~"))))
        places = []
        try:
            if hasattr(os, "listdrives"):
                places = [d for d in os.listdrives() if os.path.isdir(d)]
        except Exception:
            places = []
        if not places and not is_phone():
            places = [chr(c) + ":\\" for c in range(65, 91)
                      if os.path.isdir(chr(c) + ":\\")]
        if not places:
            places = [d for d in ("/storage/emulated/0/DCIM/Camera",
                                  "/storage/emulated/0/Pictures",
                                  "/storage/emulated/0/Download",
                                  "/storage/emulated/0")
                      if os.path.isdir(d)]
        for dr in places:
            short = dr.rstrip("\\/")
            if len(short) == 2 and short[1] == ":":
                label = short            # «C:», «D:», …
            else:
                label = os.path.basename(short) or short
            nav.add_widget(self._nav_btn(label, FIELD,
                                         lambda i, q=dr: _go(q)))
        row = BoxLayout(size_hint_y=None, height=dp(48), spacing=dp(8))
        row.add_widget(self._modal_btn("Выбрать", ACCENT_BTN,
                                       lambda i: self._pick_avatar_file(fc)))
        row.add_widget(self._modal_btn("Закрыть", GRAY_BTN,
                                       lambda i: self.close_modal()))
        self._show_modal("Установить фото", [hnav, fc, row])

    def _android_pick_avatar(self):
        """v3.5.57: системный проводник Android (SAF, ACTION_OPEN_DOCUMENT).
        На всех версиях Android, без разрешений (доступ даёт сам выборщик).
        GIF тоже приходит — mime image/* включает image/gif."""
        self._avlog("saf: открываю системный проводник")
        try:
            from hearyou.audio import _jni
            autoclass, ja = _jni()
            import android.activity as _aact
        except Exception as e:
            self.set_conn("Проводник недоступен: " + str(e)[:60], "bad")
            return
        activity = None
        for cls in ("org.kivy.android.PythonActivity",
                    "ru.iiec.pydroid3.PydroidActivity",
                    "ru.iiec.pydroid3.MainActivity"):
            try:
                activity = getattr(autoclass(cls), "mActivity", None)
            except Exception:
                activity = None
            if activity is not None:
                break
        if activity is None:
            self.set_conn("Android-activity не найдена", "bad")
            return
        Intent = autoclass("android.content.Intent")
        it = Intent(Intent.ACTION_OPEN_DOCUMENT)
        it.setType("image/*")
        it.addCategory(Intent.CATEGORY_OPENABLE)

        def _res(req, res_code, data):
            if req != 4245:
                return
            try:
                _aact.unbind(on_activity_result=_res)
            except Exception:
                pass
            # v3.5.60: p4a вызывает on_activity_result в UI-потоке ANDROID, а не в
            # Kivy-потоке. В этом колбэке нельзя трогать ни виджеты, ни файлы —
            # именно здесь крашилось сразу после возврата из проводника.
            # Забираем только результат и перекидываем всю работу в Kivy-поток
            # с секундной отсрочкой: SDL в это время восстанавливает GL-поверхность.
            uri = data.getData() if (res_code == -1 and data is not None) else None

            # v3.5.62: даже Clock.schedule_once не зовём из UI-потока Android —
            # у рабочей кнопки «Файл» Clock трогается только из фоновых потоков.
            # Зеркалим ровно эту схему: тихий поток ждёт секунду и передаёт
            # эстафету в Kivy-поток.
            def _later(u=uri):
                try:
                    time.sleep(1.0)
                except Exception:
                    pass
                Clock.schedule_once(
                    lambda dt: self._avatar_saf_result(autoclass, activity, u,
                                                       res_code), 0)
            threading.Thread(target=_later,
                             name="hy-avatar-saf-launch", daemon=True).start()

        _aact.bind(on_activity_result=_res)
        try:
            activity.startActivityForResult(it, 4245)
        except Exception as e:
            traceback.print_exc()
            try:
                _aact.unbind(on_activity_result=_res)
            except Exception:
                pass
            self.set_conn("Проводник не открылся: " + str(e)[:60], "bad")

    def _avatar_saf_result(self, autoclass, activity, uri, res_code):
        """v3.5.60: продолжение SAF-выбора — уже в Kivy-потоке (см. _res).
        v3.5.61: починено — в v3.5.60 bind+startActivityForResult случайно
        остались внутри этого метода, и проводник не открывался вовсе."""
        if uri is None:
            self._avlog("saf: фото не выбрано (код %s)" % res_code)
            self.set_conn("Фото не выбрано", "warn")
            return
        self._avlog("saf: фото выбрано, копирую")
        self.set_conn("Копирую фото…", "")
        threading.Thread(target=self._avatar_saf_worker,
                         args=(autoclass, activity, uri),
                         name="hy-avatar-saf", daemon=True).start()

    def _avatar_saf_worker(self, autoclass, activity, uri):
        """v3.5.57: копия content:// в кэш приложения — Java-каналами
        (FileChannel.transferFrom, как у кнопки «Файл» в v3.5.51: переливание
        байтов через pyjnius давало битые копии на части прошивок). Потом —
        обычная обработка аватарки из готового файла."""
        self._avlog("saf: воркер копии стартовал")
        try:
            resolver = activity.getContentResolver()
            name = None
            src_size = -1
            try:
                cur = resolver.query(uri, None, None, None, None)
                if cur is not None:
                    try:
                        if cur.moveToFirst():
                            _oc = autoclass("android.provider.OpenableColumns")
                            idx = cur.getColumnIndex(_oc.DISPLAY_NAME)
                            if idx >= 0:
                                name = cur.getString(idx)
                            idx = cur.getColumnIndex(_oc.SIZE)
                            if idx >= 0 and not cur.isNull(idx):
                                src_size = cur.getLong(idx)
                    finally:
                        cur.close()
            except Exception:
                name = None
                src_size = -1
            name = os.path.basename(str(name or ""))[:80] or "photo"
            ext = os.path.splitext(name)[1].lower()
            if ext not in (".jpg", ".jpeg", ".png", ".gif", ".webp", ".bmp"):
                ext = ""   # разберёмся по содержимому в _set_avatar_photo
            cache = str(activity.getCacheDir().getAbsolutePath())
            out_dir = os.path.join(cache, "avatar")
            os.makedirs(out_dir, exist_ok=True)
            out_path = os.path.join(out_dir, "pick" + ext)

            def _copy_java():
                Channels = autoclass("java.nio.channels.Channels")
                FOS = autoclass("java.io.FileOutputStream")
                inp = resolver.openInputStream(uri)
                try:
                    fos = FOS(out_path)
                    try:
                        ch_out = fos.getChannel()
                        ch_in = Channels.newChannel(inp)
                        try:
                            pos = 0
                            while True:
                                n = ch_out.transferFrom(ch_in, pos, 1 << 20)
                                if n <= 0:
                                    break
                                pos += n
                        finally:
                            try:
                                ch_in.close()
                            except Exception:
                                pass
                            try:
                                ch_out.close()
                            except Exception:
                                pass
                    finally:
                        try:
                            fos.close()
                        except Exception:
                            pass
                finally:
                    try:
                        inp.close()
                    except Exception:
                        pass

            for _attempt in range(3):
                try:
                    _copy_java()
                    break
                except Exception:
                    if _attempt == 2:
                        raise
                    time.sleep(0.05)
            size = os.path.getsize(out_path)
            self._avlog("saf: копия готова %s (%d байт, ожидалось %s)"
                        % (out_path, size, src_size))
            if src_size >= 0 and size != src_size:
                _copy_java()
                size = os.path.getsize(out_path)
                if size != src_size:
                    raise IOError("копия %d из %d байт — источник не читается"
                                  % (size, src_size))
            # без расширения определяем тип по магическим байтам
            if not ext:
                with open(out_path, "rb") as f:
                    head = f.read(8)
                if head[:4] == b"GIF8":
                    out_path += ".gif"
                elif head[:3] == b"\xff\xd8\xff":
                    out_path += ".jpg"
                else:
                    out_path += ".png"
                os.rename(os.path.join(out_dir, "pick"), out_path)
        except Exception as e:
            traceback.print_exc()
            self._avlog("saf: ОШИБКА копии: " + repr(e)[:200])
            Clock.schedule_once(
                lambda dt, m="Фото не скопировалось: " + str(e)[:60]:
                    self.set_conn(m, "bad"))
            return
        # v3.5.60: отсрочка — даём приложению устаканиться после возврата из
        # проводника, прежде чем трогать PIL и UI
        Clock.schedule_once(
            lambda dt, p=out_path: self._set_avatar_photo(p), 0.5)

    def _pick_avatar_file(self, fc):
        sel = list(getattr(fc, "selection", []) or [])
        if not sel:
            self.set_conn("Сначала тапни по файлу в списке", "warn")
            self._avlog("выбор: нажали Выбрать, но файл не отмечен")
            return
        self._avlog("выбран файл: " + str(sel[0]))
        self._set_avatar_photo(sel[0])

    def _set_avatar_photo(self, path):
        if ON_ANDROID:
            # v3.5.74: восстановлен РОВНО поток v3.5.38 (файл-эталон от владельца),
            # который работал на телефоне: сырые байты -> enc-файл -> cfg ->
            # текстура из памяти -> виджеты, ВСЁ синхронно на UI-потоке.
            # В 3.5.38 на Android в этом пути не было ни Pillow, ни pyjnius.
            # Все «улучшения» v3.5.56-3.5.73 (PIL-воркер, java-декод,
            # ExifInterface, ByteBuffer-текстуры, фоновые потоки + pyjnius)
            # только ломали то, что работало. python open первым — как в 3.5.38
            # по прямому пути; java/MediaStore фолбэки только если open не смог.
            try:
                try:
                    _sz = os.path.getsize(str(path))
                except Exception:
                    _sz = -1
                self._avlog("применение: файл %s (%d байт)"
                            % (str(path)[-80:], _sz))
                p = str(path)
                is_gif = p.lower().endswith(".gif")
                # v3.5.75: маркер и на этапе ПРИМЕНЕНИЯ. Нативный краш try/except
                # не ловит: если процесс умрёт посреди применения, при следующем
                # старте _load_my_avatar увидит маркер и отключит аватарку —
                # вылет-по-кругу стал невозможен в принципе, с ПЕРВОГО перезапуска.
                try:
                    with open(AVATAR_LOAD_MARKER, "w") as f:
                        f.write("apply")
                except Exception:
                    pass
                self.set_conn("Обрабатываю фото…", "")
                if is_gif:
                    # v3.5.78: гифка на телефоне — БОЛЬШЕ не отклонение. Первый кадр
                    # декодирует РОДНОЙ java-декодер BitmapFactory (как у видеокружков),
                    # без Pillow, результат — обычный JPEG 256px. В v3.5.38 GIF-путь
                    # требовал Pillow (в APK его не было), с 3.5.74 гифки просто
                    # отклонялись со статусом. Порченые/битые гифки мимо java-декода
                    # не пройдут — упадут с питоновской ошибкой в popup, без segfault.
                    self._avlog("применение: gif -> первый кадр java-декодером "
                                "(BitmapFactory), БЕЗ Pillow")
                    data = avatar_convert_android(p, size=256, quality=85,
                                                  log=self._avlog)
                else:
                    self._avlog("применение: читаю файл в память")
                    data = avatar_read_bytes(p, log=self._avlog)
                self._avlog("применение: пишу enc-файл (%d байт)" % len(data))
                write_enc_file(AVATAR_PATH, data)
                cfg = load_json(CONFIG_PATH, {})
                cfg["avatar_photo"] = True
                cfg["avatar_gif"] = False
                save_json(CONFIG_PATH, cfg)
                self._avlog("применение: текстура из памяти (как в 3.5.38)")
                self._my_avatar = avatar_texture_from_jpeg(data,
                                                           log=self._avlog)
                try:
                    self.close_modal()
                except Exception:
                    traceback.print_exc()
                try:
                    self._apply_my_avatar_widgets()
                except Exception:
                    traceback.print_exc()
                self.set_conn("Фото установлено", "ok")
                self._avlog("применение: готово")
                # v3.5.75: дошли живыми — маркер применения больше не нужен
                try:
                    os.remove(AVATAR_LOAD_MARKER)
                except Exception:
                    pass

                def _push_bg():
                    try:
                        self.backend.push_my_prof()
                    except Exception:
                        pass
                threading.Thread(target=_push_bg,
                                 name="hy-prof-push", daemon=True).start()
            except Exception as _e:
                traceback.print_exc()
                self._avlog("применение: ОШИБКА " + repr(_e)[:200])
                # v3.5.75: python-ошибка — маркер применения снимаем сразу
                try:
                    os.remove(AVATAR_LOAD_MARKER)
                except Exception:
                    pass
                self.set_conn("Не удалось открыть фото", "bad")
                self._show_error_popup(_e)
            return
        self._set_avatar_photo_pc(path)

    def _set_avatar_photo_pc(self, path):
        # v3.5.57: конвертация (Pillow) ушла в фоновый поток — большое фото на
        # UI-потоке подвешивало приложение (на телефоне выглядело как «зависло»)
        self.set_conn("Обрабатываю фото…", "")
        self._avlog("конвертация: передано в фон " + str(path))
        threading.Thread(target=self._avatar_convert_worker,
                         args=(str(path),),
                         name="hy-avatar-conv", daemon=True).start()

    def _avatar_convert_worker(self, path):
        try:
            self._avlog("конвертация: началась")
            # v3.5.56: .gif — анимированный квадратный GIF (Pillow), остальное —
            # как раньше, квадратный JPEG
            is_gif = path.lower().endswith(".gif")
            if ON_ANDROID:
                # v3.5.67: на телефоне конвертация РОДНЫМ Java-декодером,
                # ПОЛНОСТЬЮ БЕЗ Pillow — сборка PIL в APK валила процесс нативно
                # (мгновенный вылет при выборе любого фото/GIF в v3.5.56-3.5.66).
                # Тот же Java-путь, что у кружочков, которые работают.
                self._avlog("конвертация: Java-декодер (BitmapFactory), БЕЗ Pillow")
                data = avatar_convert_android(path, log=self._avlog)
                if is_gif:
                    # GIF на телефоне -> статичный первый кадр (анимация жила на PIL)
                    self._avlog("конвертация: GIF -> статичный первый кадр "
                                "(анимация на телефоне отключена)")
                    is_gif = False
            elif is_gif:
                data = _avatar_gif(path, log=self._avlog)
            else:
                data = _avatar_square_jpeg(path, log=self._avlog)
        except Exception:
            traceback.print_exc()
            self._avlog("конвертация: ОШИБКА (см. hearyou_error.txt)")
            Clock.schedule_once(
                lambda dt: self.set_conn("Не удалось открыть фото", "bad"), 0)
            return
        self._avlog("конвертация: готово, %d байт (gif=%s)" % (len(data), is_gif))
        Clock.schedule_once(
            lambda dt: self._avatar_apply(path, is_gif, data), 0)

    def _avatar_apply(self, path, is_gif, data):
        # v3.5.60: развязка. Сначала ТОЛЬКО файлы и cfg — если даже упадём дальше
        # нативно, следующий старт поднимет аватарку из этих же данных (они
        # проверяются PIL в _load_my_avatar). Вся UI-часть — отдельным тиком.
        try:
            self._avlog("применение: пишу enc-файл")
            write_enc_file(AVATAR_PATH, data)
            if is_gif:
                # v3.5.56: GIF-анимация живёт в plaintext-кэше — Kivy крутит
                # кадры только из реального файла. Пир получает те же байты
                # через prof-синхронизацию (av) и делает свой такой же кэш.
                with open(AVATAR_GIF_PATH, "wb") as f:
                    f.write(data)
                self._avlog("применение: gif-кэш записан")
            else:
                # v3.5.59: текстура из файла, не из BytesIO (см. _load_my_avatar)
                with open(AVATAR_TEX_PATH, "wb") as f:
                    f.write(data)
                self._avlog("применение: tex-кэш записан")
            # v3.5.60: cfg пишем сразу после файлов — цикл «упало — не
            # открывается» рвётся независимо от того, что случится в UI-тике
            cfg = load_json(CONFIG_PATH, {})
            cfg["avatar_photo"] = True
            cfg["avatar_gif"] = bool(is_gif)
            save_json(CONFIG_PATH, cfg)
            self.set_conn("Применяю фото…", "")
            self._avlog("применение: файлы готовы, UI отдельным тиком")
            Clock.schedule_once(
                lambda dt: self._avatar_finish_ui(is_gif, data), 1.0)
        except Exception:
            traceback.print_exc()
            self._avlog("применение: ОШИБКА (см. hearyou_error.txt)")
            self.set_conn("Не удалось открыть фото", "bad")

    def _avatar_finish_ui(self, is_gif, data):
        """v3.5.60: UI-часть применения аватарки — отдельный тик, каждый шаг
        со своей страховкой. Падение любого шага больше не убивает файлы,
        сохранённые в _avatar_apply, и не роняет приложение целиком.
        v3.5.63: JPEG-текстура строится из байтов в памяти — ТОЧНО так, как в
        v1.0.0, которая на телефоне работала (файл-путь из v3.5.59 вернули).
        v3.5.65: JPEG-текстура строится PIL'ом + Texture.blit_buffer, МИМО
        системного декодера SDL_image — если крешел нативно он, теперь до него
        дело не доходит. v3.5.66: GIF тоже больше НЕ на CoreImage — свой плеер
        AnimatedAvatar (PIL-кадры + Texture), SDL_image на пути аватарки
        не остаётся вообще нигде."""
        try:
            self._avlog("применение: создаю текстуру")
            if is_gif:
                # v3.5.66: свой плеер кадров (PIL + Texture.blit_buffer) вместо
                # нативного декодера SDL_image (CoreImage), который падал нативно
                self._my_avatar = AnimatedAvatar(AVATAR_GIF_PATH)
            else:
                self._my_avatar = avatar_texture_from_jpeg(data)
            self._avlog("применение: текстура готова")
        except Exception:
            traceback.print_exc()
            # фото уже сохранено и уйдёт пиром — просто показываем инициалы
            self._my_avatar = None
            self._avlog("применение: CoreImage не создался — покажу инициалы")
        try:
            self.close_modal()
        except Exception:
            traceback.print_exc()
            self._avlog("применение: close_modal упал (см. hearyou_error.txt)")
        try:
            self._apply_my_avatar_widgets()
            self._avlog("применение: виджеты обновлены")
        except Exception:
            traceback.print_exc()
            self._avlog("применение: виджеты не обновились (см. hearyou_error.txt)")
        self.set_conn("Фото установлено", "ok")
        # v3.5.58: отправка профиля пиром ушла из UI-потока в фон — сетевая
        # операция на UI-потоке могла подвешивать приложение
        def _push_bg():
            try:
                self.backend.push_my_prof()
            except Exception:
                pass
        threading.Thread(target=_push_bg,
                         name="hy-prof-push", daemon=True).start()
        self._avlog("применение: готово")
    def _clear_avatar_photo(self):
        try:
            if os.path.isfile(AVATAR_PATH):
                os.remove(AVATAR_PATH)
            # v3.5.56: убрать и GIF-кэш, чтобы не остался от старого аватара
            try:
                if os.path.isfile(AVATAR_GIF_PATH):
                    os.remove(AVATAR_GIF_PATH)
            except Exception:
                pass
            # v3.5.59: убрать и tex-кэш JPEG
            try:
                if os.path.isfile(AVATAR_TEX_PATH):
                    os.remove(AVATAR_TEX_PATH)
            except Exception:
                pass
            cfg = load_json(CONFIG_PATH, {})
            cfg["avatar_photo"] = False
            cfg["avatar_gif"] = False
            save_json(CONFIG_PATH, cfg)
            self._my_avatar = None
            self._apply_my_avatar_widgets()
            self.set_conn("Фото убрано", "ok")
            try:
                self.backend.push_my_prof()
            except Exception:
                pass
        except Exception:
            self.set_conn("Не удалось убрать фото", "bad")

    def peer_photo(self, nick):
        """v3.1.0: фото пира из кэша (CoreImage или None)."""
        cache = getattr(self, "_peer_photo_cache", None)
        if cache is None:
            cache = {}
            self._peer_photo_cache = cache
        if nick in cache:
            return cache[nick]
        e = load_store(PEERS_PATH, {}).get(nick) or {}
        b64 = str(e.get("pav") or "")
        if not b64:
            return None
        try:
            raw = base64.b64decode(b64)
        except Exception:
            cache[nick] = None
            return None
        if raw[:4] == b"GIF8":
            # v3.5.66: GIF-аватар пира — plaintext-кэш-файл + свой плеер кадров
            # (photo_avatar подпишется на on_texture)
            try:
                p = os.path.join(DATA_HOME, "av_peer_"
                                 + md5(nick.encode("utf-8")).hexdigest()[:10]
                                 + ".gif")
                if not os.path.isfile(p):
                    with open(p, "wb") as f:
                        f.write(raw)
                if ON_ANDROID:
                    # v3.5.77: на телефоне БЕЗ CoreImage/SDL_image и БЕЗ Pillow —
                    # первый кадр GIF декодирует BitmapFactory (как у видеокружков)
                    with open(p, "rb") as f:
                        _raw = f.read()
                    core = avatar_texture_java(_raw)
                else:
                    # v3.5.66: свой плеер кадров (PIL + Texture.blit_buffer)
                    from PIL import Image as _PI
                    with _PI.open(p) as _im:
                        _im.load()
                    core = AnimatedAvatar(p)
            except Exception:
                core = None
        else:
            try:
                # v3.5.66: и JPEG пира через PIL + Texture.blit_buffer — МИМО
                # системного декодера SDL_image
                core = avatar_texture_from_jpeg(raw)
            except Exception:
                core = None
        cache[nick] = core
        return core

    def open_profile_screen(self):
        """v3.0.0: профиль на весь экран — аватар, описание, адрес, настройки."""
        if self.call_open or getattr(self, "_prof_open", False):
            return
        self.close_modal()
        r = self.chat_root
        if r is None:
            return
        self._prof_open = True
        be = self.backend
        pf = BoxLayout(orientation="vertical",
                       padding=[dp(12), dp(10)], spacing=dp(6))
        with pf.canvas.before:
            Color(*BG)
            pf._bg = Rectangle(pos=pf.pos, size=pf.size)
        pf.bind(pos=lambda i, p: setattr(i._bg, "pos", p),
                size=lambda i, s: setattr(i._bg, "size", s))
        self._prof_screen = pf

        hrow = BoxLayout(size_hint=(1, None), height=dp(48), spacing=dp(8))
        back = icon_button("<", font=22)
        back.bind(on_release=lambda i: self.close_profile_screen())
        hrow.add_widget(back)
        ttl = Label(markup=True, text="[b]Профиль[/b]",
                    color=TXT, font_size=dp(17), halign="left",
                    valign="middle")
        ttl.bind(width=lambda i, w: setattr(i, "text_size", (w, None)))
        hrow.add_widget(ttl)
        pf.add_widget(hrow)

        sc = ScrollView(do_scroll_x=False, bar_width=dp(3),
                        bar_color=(1, 1, 1, 0.15))
        inner = BoxLayout(orientation="vertical", size_hint_y=None,
                          padding=[dp(4), dp(10)], spacing=dp(12))
        inner.bind(minimum_height=inner.setter("height"))
        sc.add_widget(inner)
        pf.add_widget(sc)

        card = BoxLayout(orientation="vertical", size_hint=(None, None),
                         size=(dp(320), dp(282)), spacing=dp(10),
                         padding=[dp(14), dp(12)],
                         pos_hint={"center_x": 0.5})
        card_bg(card, radius=(16,))
        core = getattr(self, "_my_avatar", None)
        if core is not None:
            av = photo_avatar(core, dp(92))
        else:
            av = avatar_label(be.my_nick or "", dp(92))
            try:
                av._av_col.rgba = self._my_acolor()
            except Exception:
                pass
        self._prof_av = av

        def _tap_av(w, touch):
            if w.collide_point(*touch.pos):
                self._open_avatar_picker()
                return True
            return False
        av.bind(on_touch_down=_tap_av)
        avh = AnchorLayout(size_hint=(1, None), height=dp(96))
        avh.add_widget(av)
        card.add_widget(avh)
        nick = Label(markup=True,
                     text="[b]" + esc(be.my_nick or "—") + "[/b]",
                     color=TXT, font_size=dp(20), halign="center",
                     valign="middle", size_hint_y=None, height=dp(28))
        card.add_widget(nick)
        cap = status_label()
        cap.text = "Цвет аватара"
        cap.halign = "center"
        card.add_widget(cap)
        # v3.1.4: ряд цветов по центру карточки — BoxLayout с
        # size_hint=(1, ..) прижимал точки к левому краю (ряд уезжал
        # влево на (292-240)/2 = 26dp от центра)
        crah = AnchorLayout(size_hint=(1, None), height=dp(36))
        crow = BoxLayout(size_hint=(None, None),
                         size=(dp(6 * 30 + 5 * 12), dp(36)), spacing=dp(12))
        for idx, col in enumerate(AV_COLORS):
            dot = RoundButton(radius=15, size_hint=(None, None),
                              size=(dp(30), dp(30)), fill=col)
            dot.bind(on_release=lambda i, _i=idx: self._pick_acolor(_i))
            crow.add_widget(dot)
        crah.add_widget(crow)
        card.add_widget(crah)
        prow = BoxLayout(size_hint=(1, None), height=dp(40), spacing=dp(8))
        pset = styled_button("Установить фото", ACCENT_BTN,
                             size_hint=(1, None), height=dp(40),
                             font_size=dp(12), radius=dp(12))
        pset.bind(on_release=lambda i: self._open_avatar_picker())
        prow.add_widget(pset)
        pdel = styled_button("Убрать фото", GRAY_BTN,
                             size_hint=(1, None), height=dp(40),
                             font_size=dp(12), radius=dp(12))
        pdel.bind(on_release=lambda i: self._clear_avatar_photo())
        prow.add_widget(pdel)
        card.add_widget(prow)
        inner.add_widget(card)

        self._prof_nat = status_label()
        self._prof_nat.halign = "center"
        try:
            self._prof_nat.text = be.nat_line() + "\n" + be.mqtt_line()
        except Exception:
            self._prof_nat.text = ""
        inner.add_widget(self._prof_nat)

        bio_cap = status_label()
        bio_cap.text = "[b]О себе[/b]"
        inner.add_widget(bio_cap)
        self._prof_bio = styled_input(multiline=True, size_hint=(1, None),
                                      height=dp(84), font_size=dp(14))
        self._prof_bio.text = str(load_json(CONFIG_PATH, {}).get("bio") or "")
        inner.add_widget(self._prof_bio)

        bsave = styled_button(
            "Сохранить описание",
            ACCENT_BTN, size_hint=(1, None), height=dp(48),
            font_size=dp(14), radius=dp(14))
        bsave.bind(on_release=lambda i: self.save_my_bio())
        inner.add_widget(bsave)

        baddr = styled_button(
            "Скопировать мой адрес",
            GRAY_BTN, size_hint=(1, None), height=dp(48),
            font_size=dp(14), radius=dp(14))
        baddr.bind(on_release=lambda i: self.copy_addr())
        inner.add_widget(baddr)

        bset = styled_button(
            "Настройки",
            GRAY_BTN, size_hint=(1, None), height=dp(48),
            font_size=dp(14), radius=dp(14))
        bset.bind(on_release=lambda i: self.open_audio_settings())
        inner.add_widget(bset)

        ver = status_label()
        ver.halign = "center"
        ver.text = "HEARYOU v" + VERSION
        inner.add_widget(ver)

        r.add_widget(pf)
        pf.opacity = 0
        Animation(opacity=1, d=0.15).start(pf)

    def close_profile_screen(self, *a):
        pf = getattr(self, "_prof_screen", None)
        if pf is not None:
            try:
                self.chat_root.remove_widget(pf)
            except Exception:
                pass
        self._prof_screen = None
        self._prof_open = False
        self._prof_av = None
        self._prof_nat = None
        self._prof_bio = None

    def save_my_bio(self):
        bio = getattr(self, "_prof_bio", None)
        cfg = load_json(CONFIG_PATH, {})
        cfg["bio"] = (bio.text or "").strip() if bio is not None else ""
        save_json(CONFIG_PATH, cfg)
        self.set_conn("Описание сохранено", "ok")
        try:
            self.backend.push_my_prof()
        except Exception:
            pass

    def _pages_sync(self, *a):
        """Телефон: обе страницы на всю ширину окна."""
        r = self.chat_root
        w = r.width
        self.drawer.width = w
        self.conv_page.width = w
        self.conv_page.x = r.x + (0 if self._chat_page_open else w)
        # v3.2.1: список всегда прижат к левому краю (видимость
        # управляется только opacity в open/close_chat_page)
        self.drawer.x = r.x

    def _pc_sync(self, *a):
        """ПК: сайдбар слева фиксированной ширины, переписка справа.
        v3.0.0: панель можно скрыть кнопкой «≡» в шапке диалога."""
        r = self.chat_root
        vis = getattr(self, "_sb_visible", True)
        self.drawer.width = self._sb_w
        self.drawer.x = r.x if vis else r.x - self._sb_w
        off = self._sb_w if vis else 0
        self.conv_page.width = r.width - off
        self.conv_page.x = r.x + off
        # v3.5.18: сайдбар скрыли/показали — строка уехала за экран или
        # вернулась, переставляем аватарку свернутого звонка
        if getattr(self, "_call_min", False):
            self._place_call_bubble()

    # ---------------------------------------------------------------- список
    def refresh_chat_list(self):
        # v3.5.16: коалесинг — при серийных событиях (несколько пиров
        # онлайн/оффлайн, пачка сообщений) список чатов пересобирается
        # один раз за кадр, а не на каждое событие (полный clear_widgets
        # + пересоздание всех строк). Нужна синхронная пересборка —
        # зовите _refresh_chat_list_now.
        if getattr(self, "_cl_pending", False):
            return
        self._cl_pending = True
        Clock.schedule_once(lambda dt: self._refresh_chat_list_now(), 0)

    def _refresh_chat_list_now(self):
        self._cl_pending = False
        grid = getattr(self, "chat_list_grid", None)
        if grid is None:
            return
        be = self.backend
        grid.clear_widgets()
        # v3.5.18: карта "ключ сессии -> строка списка" — по ней свернутый
        # звонок садится аватаркой ровно на строку чата собеседника
        self._chat_rows = {}
        sessions = sorted(be.sessions.values(), key=lambda s: -s.last_active)
        if not sessions:
            empty = hint_label("Пока нет чатов.\nНажми «+ Новый чат»")
            empty.size_hint_y = None
            empty.height = dp(90)
            grid.add_widget(empty)
            return
        for s in sessions:
            row = styled_button("", ROW if s.key != self.active_key
                                else ROW_ACTIVE,
                                size_hint_y=None, height=dp(64),
                                radius=dp(14))
            row.bind(on_release=lambda i, k=s.key: self.switch_chat(k))
            inner = BoxLayout(padding=[dp(10), dp(8)], spacing=dp(10))
            pphoto = self.peer_photo(s.nick)
            if pphoto is not None:
                av = photo_avatar(pphoto, dp(44), online=s.online)
            else:
                av = avatar_label(s.nick, dp(44), online=s.online)
            # v3.1.1: аватар строго по центру строки — AnchorLayout не
            # зависит от выравнивания size_hint_y=None-детей в BoxLayout.
            avh = AnchorLayout(size_hint=(None, 1), width=dp(44))
            avh.add_widget(av)
            inner.add_widget(avh)

            mid = BoxLayout(orientation="vertical", size_hint=(1, 1),
                            spacing=dp(2))
            # v3.1.1: метки заполняют mid, text_size=(w, h) центрирует текст
            nl = Label(markup=True, text="[b]" + esc(s.nick) + "[/b]",
                       color=TXT, font_size=dp(15),
                       halign="left", valign="middle")
            nl.bind(size=lambda i, s: setattr(i, "text_size", s))
            pl = Label(markup=True,
                       text="[color=" + MUTED + "]" + esc(s.preview())
                       + "[/color]",
                       font_size=dp(12), halign="left", valign="middle")
            pl.bind(size=lambda i, s: setattr(i, "text_size", s))
            mid.add_widget(nl)
            mid.add_widget(pl)
            inner.add_widget(mid)

            badge = Label(markup=True,
                          text="[color=" + OK + "][b]" + str(s.unread)
                          + "[/b][/color]" if s.unread else "",
                          size_hint=(None, 1), width=dp(20), font_size=dp(14))
            inner.add_widget(badge)

            dots = styled_button("···", (0, 0, 0, 0),
                                 size_hint=(None, 1), width=dp(44),
                                 font_size=dp(18), radius=dp(10))
            dots.color = TXT_MUTED
            dots.bind(on_release=lambda i, k=s.key: self.open_chat_menu(k))
            inner.add_widget(dots)

            row.add_widget(inner)
            # v3.1.2: Kivy-Button не раскладывает дочерние виджеты (это не
            # Layout), поэтому inner навсегда оставался 100x100 в левом
            # нижнем углу строки: аватар вылезал за верх строки, ник и
            # превью сжимались в нулевую ширину и переносились «столбиком»
            # по одной букве, а «···» уезжала в середину строки.
            inner.size = row.size
            row.bind(size=inner.setter("size"))
            grid.add_widget(row)
            self._chat_rows[s.key] = row
        # v3.5.18: свернутый звонок "прилип" к строке чата — после пересборки
        # списка строка могла переехать (сортировка по last_active), двигаем
        # аватарку вслед за ней
        if getattr(self, "_call_min", False):
            self._place_call_bubble()

    # ---------------------------------------------------------------- действия
    def new_chat(self):
        self.close_chat_page()
        self.open_new_chat()

    def delete_chat(self, key):
        self.close_chat_page()
        self.backend.delete_session(key)
        # v2.9.2: удалили активный чат — снова «ничего не выбрано»
        if self.active_key == key:
            self.active_key = None
            self.update_title()
            self.update_send_btn()
            self.rebuild_messages()

    def switch_chat(self, key):
        self.active_key = key
        sess = self.backend.sessions.get(key)
        if sess is not None:
            sess.unread = 0
            self.backend.mark_read(key)
        # очистить поле ввода при смене чата (иначе чужой текст/«?» висят)
        try:
            self.msg_input.text = ""
        except AttributeError:
            pass
        self._live_stop()
        self._live_hide()
        # v3.5.37: смена чата закрывает модалку прежнего чата (аудио-плеер,
        # меню, просмотр файла) — иначе она оставалась висеть над новым чатом
        try:
            self.close_modal()
        except AttributeError:
            pass
        self.update_title()
        # v3.4.5: новый чат — лента снова показывает последние HIST_PAGE
        self._hist_limit = HIST_PAGE
        self._hist_anchor_ts = None
        self.rebuild_messages()
        self.update_send_btn()
        self.refresh_chat_list()
        # v2.9.0: телефон — после выбора чата показываем переписку
        self.open_chat_page()

# ----------------------------------------------------------------------
# UI: события сети
# ----------------------------------------------------------------------