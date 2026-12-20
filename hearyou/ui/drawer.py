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
import hashlib
import io
import os
import threading
import time
import traceback
from hearyou.audio import is_phone
from hearyou.common import ACCENT_BTN, AVATAR_PATH, CONFIG_PATH, DATA_HOME, HIST_PAGE, MUTED, OK, PEERS_PATH, VERSION, esc, load_json, load_store, read_enc_file, save_json, write_enc_file
from hearyou.design import AV_COLORS, BG, FIELD, GRAY_BTN, ROW, ROW_ACTIVE, RoundButton, SURFACE, TXT, TXT_MUTED, _avatar_square_jpeg, avatar_label, card_bg, divider, hint_label, icon_button, nick_color, photo_avatar, status_label, styled_button, styled_input
class DrawerMixin:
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
        try:
            cfg = load_json(CONFIG_PATH, {})
            if cfg.get("avatar_photo") and os.path.isfile(AVATAR_PATH):
                # v3.1.9: через BytesIO — без кэша текстур по имени файла
                self._my_avatar = CoreImage(
                    io.BytesIO(read_enc_file(AVATAR_PATH)),
                    ext="jpg", nocache=True)
        except Exception:
            self._my_avatar = None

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
        """v3.5.88: выбор фото профиля — СИСТЕМНЫЙ проводник ОС на всех
        платформах (ПК — диалог Windows/zenity, Android — SAF), как у кнопки
        «Файл». Встроенный Kivy-выборщик остался запасным вариантом."""
        if self.modal_open:
            return
        self._pick_image_os(
            "Выбрать фото или GIF для профиля",
            lambda p: self._set_avatar_photo(p))

    def _pick_image_os(self, title, cb):
        """v3.5.88: выбрать изображение через проводник ОС.
        cb(path) зовётся в Kivy-потоке; пользователь отменил — cb не зовётся."""
        try:
            from kivy.utils import platform as _plat
        except Exception:
            _plat = ""
        if _plat == "android":
            self._android_pick_image(cb)
            return
        native = self._native_pick_file()
        if native == "__cancel__":
            return
        if native:
            try:
                if os.path.isfile(native):
                    cb(native)
            except Exception:
                traceback.print_exc()
                self.set_conn("Файл недоступен", "bad")
            return
        self._show_image_chooser_fallback(cb)

    def _show_image_chooser_fallback(self, cb):
        """v3.5.88: запасной выборщик (Kivy FileChooser) с колбэком."""
        if self.modal_open:
            return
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
                                       lambda i: self._chooser_pick(fc, cb)))
        row.add_widget(self._modal_btn("Закрыть", GRAY_BTN,
                                       lambda i: self.close_modal()))
        self._show_modal("Выбрать изображение", [hnav, fc, row])

    def _chooser_pick(self, fc, cb):
        sel = list(getattr(fc, "selection", []) or [])
        if not sel:
            self.set_conn("Файл не выбран", "warn")
            return
        self.close_modal()
        cb(sel[0])

    def _android_pick_image(self, cb):
        """v3.5.88: системный проводник Android (SAF, ACTION_OPEN_DOCUMENT,
        image/* — включает фото и GIF). Механизм тот же, что у кнопки «Файл»
        (v3.5.43, проверен на устройстве владельца): результат копируется
        в кэш приложения фоновым потоком, колбэк — в Kivy-потоке."""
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
            try:
                _aact.unbind(on_activity_result=_res)
            except Exception:
                pass
            if req != 4246:
                return
            if res_code != -1 or data is None:
                self.set_conn("Файл не выбран", "warn")
                return
            self.set_conn("Копирую файл…", "")
            threading.Thread(
                target=self._image_saf_worker,
                args=(autoclass, ja, activity, data.getData(), cb),
                name="hy-img-saf", daemon=True).start()

        _aact.bind(on_activity_result=_res)
        try:
            activity.startActivityForResult(it, 4246)
        except Exception as e:
            traceback.print_exc()
            try:
                _aact.unbind(on_activity_result=_res)
            except Exception:
                pass
            self.set_conn("Проводник не открылся: " + str(e)[:60], "bad")

    def _image_saf_worker(self, autoclass, ja, activity, uri, cb):
        """v3.5.88: копия content:// URI выбранного изображения в кэш
        приложения (в фоне), затем cb(путь) в Kivy-потоке. Механизм копии —
        ровно из «Файл» (v3.5.51): FileChannel.transferFrom, Python трогает
        только готовый файл."""
        try:
            from hearyou.audio import _JavaBytes
            jb = _JavaBytes(autoclass, ja)
            resolver = activity.getContentResolver()
            src_size = -1
            try:
                cur = resolver.query(uri, None, None, None, None)
                if cur is not None:
                    try:
                        if cur.moveToFirst():
                            _oc = autoclass("android.provider.OpenableColumns")
                            idx = cur.getColumnIndex(_oc.SIZE)
                            if idx >= 0 and not cur.isNull(idx):
                                src_size = cur.getLong(idx)
                    finally:
                        cur.close()
            except Exception:
                src_size = -1
            cache = str(activity.getCacheDir().getAbsolutePath())
            out_dir = os.path.join(cache, "pick")
            os.makedirs(out_dir, exist_ok=True)
            out_path = os.path.join(out_dir, "imagepick")

            def _copy_java():
                Channels = autoclass("java.nio.channels.Channels")
                FOS = autoclass("java.io.FileOutputStream")
                inp = resolver.openInputStream(uri)
                copied = 0
                try:
                    for _attempt in range(3):
                        try:
                            fos = FOS(out_path)
                            try:
                                ch_out = fos.getChannel()
                                ch_in = Channels.newChannel(inp)
                                try:
                                    pos = 0
                                    while True:
                                        n = ch_out.transferFrom(ch_in, pos,
                                                                1 << 20)
                                        if n <= 0:
                                            break
                                        pos += n
                                    copied = pos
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
                            break
                        except Exception:
                            if _attempt == 2:
                                raise
                            time.sleep(0.05)
                            try:
                                inp.close()
                            except Exception:
                                pass
                            inp = resolver.openInputStream(uri)
                    return copied
                finally:
                    try:
                        inp.close()
                    except Exception:
                        pass

            def _copy_stream():
                inp = resolver.openInputStream(uri)
                copied = 0
                try:
                    buf = jb.make(49152)
                    with open(out_path, "wb") as f:
                        while True:
                            n = -1
                            for _try in range(3):
                                try:
                                    n = inp.read(buf, 0, 49152)
                                    break
                                except Exception:
                                    time.sleep(0.05)
                            if n <= 0:
                                break
                            f.write(jb.captured(buf, n))
                            copied += n
                    return copied
                finally:
                    try:
                        inp.close()
                    except Exception:
                        pass

            try:
                try:
                    _copy_java()
                except Exception:
                    traceback.print_exc()
                    _copy_stream()
                size = os.path.getsize(out_path)
                if src_size >= 0 and size != src_size:
                    _copy_java()
                    size = os.path.getsize(out_path)
                    if size != src_size:
                        raise IOError("копия %d из %d байт"
                                      % (size, src_size))
                if size <= 0:
                    raise IOError("пустая копия")
                Clock.schedule_once(lambda dt, p=out_path: cb(p))
            except Exception as e:
                traceback.print_exc()
                Clock.schedule_once(
                    lambda dt, m="Файл не скопировался: " + str(e)[:60]:
                        self.set_conn(m, "bad"))
        except Exception as e:
            traceback.print_exc()
            Clock.schedule_once(
                lambda dt, m="Файл не скопировался: " + str(e)[:60]:
                    self.set_conn(m, "bad"))

    # ------------------------------------------------------------- обои чата
    def _wall_file(self, key):
        """v3.5.88: путь к файлу обоев чата (jpg или gif) или None."""
        if not key:
            return None
        base = os.path.join(DATA_HOME, "wallpapers",
                            "wall_" + hashlib.md5(
                                key.encode("utf-8")).hexdigest()[:12])
        for ext in (".gif", ".jpg"):
            if os.path.isfile(base + ext):
                return base + ext
        return None

    def _set_wallpaper(self, key, path):
        """v3.5.88: установить локальные обои чата (видны ТОЛЬКО у себя).
        Фото — PIL, длинная сторона ≤1280, JPEG q88; GIF — файл целиком
        (анимация кадрами PIL + Clock)."""
        self.close_modal()
        try:
            wdir = os.path.join(DATA_HOME, "wallpapers")
            os.makedirs(wdir, exist_ok=True)
            base = os.path.join(DATA_HOME, "wallpapers",
                                "wall_" + hashlib.md5(
                                    key.encode("utf-8")).hexdigest()[:12])
            for ext in (".gif", ".jpg"):
                try:
                    if os.path.isfile(base + ext):
                        os.remove(base + ext)
                except Exception:
                    pass
            with open(path, "rb") as f:
                head = f.read(8)
            if head[:4] == b"GIF8":
                try:
                    if os.path.getsize(path) > 15 * 1024 * 1024:
                        raise RuntimeError("GIF больше 15 МБ")
                    import shutil
                    shutil.copyfile(path, base + ".gif")
                except Exception:
                    raise
            else:
                import PIL.Image as PImage
                im = PImage.open(path).convert("RGB")
                w, h = im.size
                side = max(w, h)
                if side > 1280:
                    k = 1280.0 / side
                    im = im.resize((max(1, int(w * k)),
                                    max(1, int(h * k))))
                im.save(base + ".jpg", format="JPEG", quality=88)
            self.set_conn("Обои установлены (видны только вам)", "ok")
        except Exception as e:
            traceback.print_exc()
            self.set_conn("Обои не установились: " + str(e)[:60], "bad")
            return
        if key == self.active_key:
            self._apply_wallpaper()

    def _clear_wallpaper(self, key):
        """v3.5.88: убрать локальные обои чата."""
        self.close_modal()
        base = os.path.join(DATA_HOME, "wallpapers",
                            "wall_" + hashlib.md5(
                                key.encode("utf-8")).hexdigest()[:12])
        for ext in (".gif", ".jpg"):
            try:
                if os.path.isfile(base + ext):
                    os.remove(base + ext)
            except Exception:
                pass
        self._wall_sig = None
        if key == self.active_key:
            self._apply_wallpaper()
        self.set_conn("Обои убраны", "ok")

    def _wall_stop_anim(self):
        ev = getattr(self, "_wall_ev", None)
        if ev is not None:
            try:
                ev.cancel()
            except Exception:
                pass
            self._wall_ev = None

    def _apply_wallpaper(self):
        """v3.5.88: показать обои активного чата за лентой сообщений.
        Рисуем в canvas.before msg_area — под всем содержимым. Фото —
        одна текстура CoreImage; GIF — кадры PIL + Clock. Cover-fit."""
        ma = getattr(self, "msg_area", None)
        if ma is None:
            return
        key = self.active_key
        f = self._wall_file(key)
        try:
            sig = (key, os.path.getmtime(f) if f else None)
        except Exception:
            sig = (key, None)
        if getattr(self, "_wall_sig", None) == sig \
                and getattr(self, "_wall_rect", None) is not None:
            return
        self._wall_sig = sig
        self._wall_stop_anim()
        rect = getattr(self, "_wall_rect", None)
        if rect is None:
            with ma.canvas.before:
                self._wall_col = Color(1, 1, 1, 0)
                self._wall_rect = Rectangle(pos=ma.pos, size=ma.size)
            rect = self._wall_rect
            ma.bind(pos=lambda i, p: self._wall_place(), size=lambda i, s:
                    self._wall_place())

        def _hide():
            self._wall_col.rgba = (1, 1, 1, 0)
            rect.texture = None

        if f is None:
            _hide()
            return
        try:
            with open(f, "rb") as fh:
                head = fh.read(4)
            if head == b"GIF8":
                import PIL.Image as PImage
                from kivy.graphics.texture import Texture
                im = PImage.open(f)
                try:
                    n = int(getattr(im, "n_frames", 1))
                except Exception:
                    n = 1
                n = max(1, min(n, 16))
                frames = []
                durs = []
                for i in range(n):
                    try:
                        im.seek(i)
                    except EOFError:
                        break
                    fr = im.convert("RGB")
                    w, h = fr.size
                    side = max(w, h)
                    if side > 720:
                        k = 720.0 / side
                        fr = fr.resize((max(1, int(w * k)),
                                        max(1, int(h * k))))
                    tex = Texture.create(size=fr.size)
                    tex.blit_buffer(fr.tobytes(), colorfmt="rgb",
                                    bufferfmt="ubyte")
                    frames.append(tex)
                    try:
                        durs.append(int(im.info.get("duration") or 100))
                    except Exception:
                        durs.append(100)
                if not frames:
                    _hide()
                    return
                self._wall_frames = frames
                self._wall_i = 0
                rect.texture = frames[0]
                self._wall_col.rgba = (1, 1, 1, 1)
                dur = max(0.05, min(0.5, (sum(durs) / float(len(durs)))
                                        / 1000.0))
                self._wall_ev = Clock.schedule_interval(self._wall_tick, dur)
            else:
                self._wall_frames = None
                tex = CoreImage(f, nocache=True).texture
                rect.texture = tex
                self._wall_col.rgba = (1, 1, 1, 1)
        except Exception:
            traceback.print_exc()
            _hide()
            return
        self._wall_place()

    def _wall_tick(self, dt):
        frames = getattr(self, "_wall_frames", None)
        if not frames:
            return
        self._wall_i = (getattr(self, "_wall_i", 0) + 1) % len(frames)
        rect = getattr(self, "_wall_rect", None)
        if rect is not None:
            rect.texture = frames[self._wall_i]

    def _wall_place(self):
        """v3.5.88: cover-fit обоев в области ленты."""
        ma = getattr(self, "msg_area", None)
        rect = getattr(self, "_wall_rect", None)
        if ma is None or rect is None:
            return
        tex = rect.texture
        aw, ah = ma.size
        rect.pos = ma.pos
        rect.size = (aw, ah)
        if tex is None:
            return
        tw, th = tex.size
        if tw <= 0 or th <= 0 or aw <= 0 or ah <= 0:
            return
        k = max(aw / float(tw), ah / float(th))
        dw, dh = tw * k, th * k
        rect.pos = (ma.x + (aw - dw) / 2.0, ma.y + (ah - dh) / 2.0)
        rect.size = (dw, dh)

    def _set_avatar_photo(self, path):
        try:
            data = _avatar_square_jpeg(path)
            write_enc_file(AVATAR_PATH, data)
            cfg = load_json(CONFIG_PATH, {})
            cfg["avatar_photo"] = True
            save_json(CONFIG_PATH, cfg)
            # v3.1.9: Kivy кэширует текстуры по имени файла — новый файл под
            # тем же путём (hearyou_avatar.jpg) возвращал СТАРУЮ картинку до
            # перезапуска. Строим CoreImage из байтов в памяти (nocache).
            self._my_avatar = CoreImage(
                io.BytesIO(read_enc_file(AVATAR_PATH)),
                ext="jpg", nocache=True)
            self.close_modal()
            self._apply_my_avatar_widgets()
            self.set_conn("Фото установлено", "ok")
            try:
                self.backend.push_my_prof()
            except Exception:
                pass
        except Exception:
            traceback.print_exc()
            self.set_conn("Не удалось открыть фото", "bad")

    def _clear_avatar_photo(self):
        try:
            if os.path.isfile(AVATAR_PATH):
                os.remove(AVATAR_PATH)
            cfg = load_json(CONFIG_PATH, {})
            cfg["avatar_photo"] = False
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
            core = CoreImage(io.BytesIO(base64.b64decode(b64)), ext="jpg")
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
        # v3.5.88: обои удалённого чата больше не нужны
        base = os.path.join(DATA_HOME, "wallpapers",
                            "wall_" + hashlib.md5(
                                key.encode("utf-8")).hexdigest()[:12])
        for ext in (".gif", ".jpg"):
            try:
                if os.path.isfile(base + ext):
                    os.remove(base + ext)
            except Exception:
                pass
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