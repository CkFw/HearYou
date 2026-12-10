# -*- coding: utf-8 -*-
# HEARYOU — интерфейс звонков: карточка поверх чата (аватар, статус, кнопки).


from kivy.clock import Clock
from kivy.core.image import Image as CoreImage
from kivy.graphics import Color
from kivy.graphics import Ellipse
from kivy.graphics import Line
from kivy.graphics import Rectangle
from kivy.graphics import RoundedRectangle
from kivy.metrics import dp
from kivy.uix.anchorlayout import AnchorLayout
from kivy.uix.boxlayout import BoxLayout
from kivy.uix.floatlayout import FloatLayout
from kivy.uix.image import Image
from kivy.uix.label import Label
from kivy.uix.widget import Widget
import io
import threading
import time
import traceback
from hearyou.audio import FRAME, _jni, circle_gif_bytes, circle_wav_of, is_phone, vm_play_worker
from hearyou.common import ACCENT_BTN, OK, VM_RATE, esc
from hearyou.design import GRAY_BTN, GREEN_BTN, Scrim, TXT, TXT_MUTED, avatar_label, card_bg, img_pil, photo_avatar, styled_button
GREEN = (0.2902, 0.8706, 0.502, 1)   # #4ADE80
RED = (0.9725, 0.4431, 0.4431, 1)    # #F87171
GRAY = (0.2275, 0.2549, 0.3137, 1)   # #3A4150


class CallBubble(FloatLayout):
    """v3.5.17: плавающий кружок свернутого звонка. Перетаскивается
    пальцем/мышью в пределах экрана, тап (без заметного сдвига) возвращает
    фуллскрин-звонок через колбэк on_tap."""
    TAP_SLOP = 10  # px (далее dp) — сдвиг больше этого = перетаскивание

    def __init__(self, nick="", photo=None, on_tap=None,
                 d=None, avd=None, **kw):
        super(CallBubble, self).__init__(**kw)
        # v3.5.18: размер настраивается. По умолчанию крупный кружок 64dp
        # (запасная позиция в углу), а при сворачивании на строку чата —
        # маленький 48dp, соразмерный аватару в боковой панели.
        d = dp(64) if d is None else d
        avd = dp(46) if avd is None else avd
        # v3.5.19: КРИТИЧНО — без size_hint=(None, None) FloatLayout
        # (chat_root) растягивает кружок с дефолтного size_hint=(1, 1) на всё
        # окно: тёмный эллипс заливает экран почти непрозрачной вуалью,
        # зелёное кольцо становится гигантским, а аватар уезжает в центр
        # экрана. Размер держим строго фиксированным.
        self.size_hint = (None, None)
        self.size = (d, d)
        self.on_tap = on_tap
        self._down = None
        self._moved = False
        with self.canvas.before:
            Color(0.04, 0.06, 0.09, 0.94)
            self._bg = Ellipse(pos=self.pos, size=self.size)
            Color(0.2902, 0.8706, 0.502, 0.95)
            self._ring = Line(circle=(self.center_x, self.center_y,
                                      self.width / 2.0 - dp(2.5)),
                              width=dp(2))
        self.bind(pos=self._sync, size=self._sync)
        if photo is not None:
            av = photo_avatar(photo, avd)
        else:
            av = avatar_label(nick or " ", avd)
        av.size_hint = (None, None)
        av.size = (avd, avd)
        av.pos_hint = {"center_x": 0.5, "center_y": 0.5}
        self.add_widget(av)

    def _sync(self, i, _v=None):
        self._bg.pos = i.pos
        self._bg.size = i.size
        self._ring.circle = (i.center_x, i.center_y,
                             i.width / 2.0 - dp(2.5))

    def on_touch_down(self, touch):
        if getattr(touch, "is_mouse_scrolling", False):
            return False
        if not self.collide_point(*touch.pos):
            return False
        touch.grab(self)
        self._down = (touch.x, touch.y, self.x, self.y)
        self._moved = False
        return True

    def on_touch_move(self, touch):
        if touch.grab_current is not self or self._down is None:
            return False
        dx = touch.x - self._down[0]
        dy = touch.y - self._down[1]
        if not self._moved and (abs(dx) > dp(self.TAP_SLOP)
                                or abs(dy) > dp(self.TAP_SLOP)):
            self._moved = True
        if self._moved:
            p = self.parent
            nx = self._down[2] + dx
            ny = self._down[3] + dy
            if p is not None:
                nx = max(dp(4), min(nx, p.width - self.width - dp(4)))
                ny = max(dp(4), min(ny, p.height - self.height - dp(4)))
            self.pos = (nx, ny)
        return True

    def on_touch_up(self, touch):
        if touch.grab_current is not self:
            return False
        touch.ungrab(self)
        was_tap = (self._down is not None and not self._moved)
        self._down = None
        if was_tap and self.on_tap is not None:
            self.on_tap()
        return True


class CallUiMixin:
    # ---------------------------------------------------------------- старт
    def start_call(self):
        if self.call_open:
            return
        be = self.backend
        key = self.active_key
        sess = be.sessions.get(key) if key else None
        if sess is None:
            self.set_conn("Сначала выбери чат", "warn")
            return
        be.call_peer(key)

    # ---------------------------------------------------------------- карточка
    def _open_call_card(self, status_text):
        # отменяем отложенное автозакрытие прошлой карточки (гонка таймеров)
        if self._call_close_ev is not None:
            try:
                self._call_close_ev.cancel()
            except Exception:
                pass
            self._call_close_ev = None
        self._close_call_card()
        widgets = []

        scrim = Scrim(cb=lambda *a: None)   # блокирует касания к чату
        self.chat_root.add_widget(scrim)
        widgets.append(scrim)

        be = self.backend
        call = be.call or {}
        sess = be.sessions.get(call.get("key"))
        nick = sess.nick if sess else ""

        phone = is_phone()
        # v3.5.17: звонок на ВЕСЬ экран приложения (как настройки) вместо
        # плавающей карточки 300x340 / 360x470
        card = BoxLayout(orientation="vertical", size_hint=(1, 1))
        card_bg(card, radius=(0,))
        head = BoxLayout(size_hint=(1, None), height=dp(56),
                         padding=[dp(14), dp(8), dp(14), dp(8)])
        ttl = Label(markup=True, text="[b]Звонок[/b]", color=TXT,
                    font_size=dp(18), halign="left", valign="middle")
        ttl.bind(size=lambda i, s: setattr(i, "text_size", s))
        head.add_widget(ttl)
        mbtn = styled_button("Свернуть", GRAY_BTN, size_hint=(None, 1),
                             width=dp(118))
        mbtn.bind(on_release=lambda i: self._minimize_call())
        head.add_widget(mbtn)
        card.add_widget(head)
        body = BoxLayout(orientation="vertical", size_hint=(1, 1),
                         padding=[dp(20), dp(6)], spacing=dp(8))
        card.add_widget(body)

        # v3.1.8: если у пира есть фото — показываем его, а не буквенный круг
        _avd = dp(150) if phone else dp(120)
        _pphoto = self.peer_photo(nick) if nick else None
        if _pphoto is not None:
            av = photo_avatar(_pphoto, _avd)
        else:
            av = avatar_label(nick, _avd)
        av.pos_hint = {"center_x": 0.5}
        self._call_av = av
        self._call_av_size = _avd
        self._call_card = card
        vbox = BoxLayout(size_hint=(1, None), height=dp(1), opacity=0,
                         padding=[dp(2)])
        with vbox.canvas.before:
            Color(0.04, 0.06, 0.09, 1)
            self._vid_bg = RoundedRectangle(pos=vbox.pos, size=vbox.size,
                                            radius=(dp(14),))
            Color(0.2902, 0.8706, 0.502, 0.85)
            self._vid_border = Line(rounded_rectangle=(0, 0, 1, 1, dp(14)),
                                    width=dp(1.2))
        vbox.bind(pos=self._vid_geom, size=self._vid_geom)
        self._vid_img = Image(fit_mode="contain")
        vbox.add_widget(self._vid_img)   # v2.6.10: ИСПРАВЛЕНО. С v2.5.0
        # картинка не добавлялась в бокс — текстура рисовалась «в пустоту»,
        # поэтому видео было чёрным квадратом с рамкой
        self._vid_box = vbox
        self._vid_shown = False
        # v3.5.23: фуллскрин видео собеседника (демка/вебка) — тап по
        # мини-видео разворачивает кадры на весь экран приложения
        self._vid_full = False
        self._vid_full_ov = None
        self._vid_full_img = None
        self._vid_full_bg = None
        self._vid_img.bind(on_touch_down=self._vid_img_touch)
        body.add_widget(Widget(size_hint_y=1))
        body.add_widget(vbox)
        body.add_widget(av)
        body.add_widget(Widget(size_hint_y=None, height=dp(6)))

        nick_lbl = Label(markup=True,
                         text="[b]" + esc(nick) + "[/b]",
                         color=TXT,
                         font_size=dp(22) if phone else dp(18),
                         size_hint_y=None,
                         height=dp(32) if phone else dp(26))
        body.add_widget(nick_lbl)

        self.call_status = Label(markup=True, text=esc(status_text),
                                 color=TXT_MUTED,
                                 font_size=dp(15) if phone else dp(14),
                                 size_hint_y=None,
                                 height=dp(26) if phone else dp(22))
        body.add_widget(self.call_status)

        self.call_timer = Label(markup=True, text="",
                                color=(0.70, 0.76, 0.82, 1),
                                font_size=dp(13), size_hint_y=None,
                                height=dp(20))
        body.add_widget(self.call_timer)

        # v2.0.0 HY-БАР: индикатор «запаса связи» — глубина джиттер-буфера.
        # Показывает, сколько звука (кадров по 50 мс) лежит в баке: пока бар
        # зелёный, краткие сбои сети вообще не слышны — звук играет из запаса.
        lvl = BoxLayout(size_hint=(1, None), height=dp(10),
                        padding=[dp(2), dp(3)])
        with lvl.canvas.before:
            Color(0, 0, 0, 0.40)
            self._call_lvl_bg = RoundedRectangle(pos=lvl.pos, size=lvl.size,
                                                 radius=(dp(3),))
            self._call_lvl_col = Color(*GREEN_BTN)
            self._call_lvl = Rectangle(pos=lvl.pos, size=(0, dp(4)))
        self._call_lvl_frac = 0.0
        self._call_lvl_w = 0.0
        lvl.bind(pos=self._lvl_sync, size=self._lvl_sync)
        body.add_widget(lvl)
        self._call_lvl_holder = lvl
        body.add_widget(Widget(size_hint_y=1))

        foot = AnchorLayout(size_hint=(1, None),
                            height=dp(185) if phone else dp(72),
                            padding=[dp(16), dp(8)])
        self.call_btn_box = BoxLayout(
            size_hint=(None, None),
            width=min(dp(560), self.chat_root.width - dp(32)),
            height=dp(165) if phone else dp(46),
            spacing=dp(10),
            orientation="vertical" if phone else "horizontal")
        foot.add_widget(self.call_btn_box)
        card.add_widget(foot)
        self._spk_on = False
        self._cam_ui_on = False

        self.chat_root.add_widget(card)
        widgets.append(card)

        self._call_widgets = widgets
        self._call_min = False
        self._call_bubble = None
        self.call_open = True
        # сторож карточки: если звонок исчез из бэкенда, а событие потерялось —
        # принудительно закрываем, чтобы карточка не висла вечно
        if self._call_ui_watch is None:
            self._call_ui_watch = Clock.schedule_interval(self._call_watch, 1.0)

    def _call_watch(self, dt):
        if not self.call_open:
            return
        if self.backend.call is None and self._call_close_ev is None:
            self._close_call_card()

    def _close_call_card(self):
        if self._call_ui_watch is not None:
            try:
                self._call_ui_watch.cancel()
            except Exception:
                pass
            self._call_ui_watch = None
        if self._call_timer_ev is not None:
            try:
                self._call_timer_ev.cancel()
            except Exception:
                pass
            self._call_timer_ev = None
        for w in self._call_widgets:
            p = w.parent
            if p is not None:
                p.remove_widget(w)
            try:
                w.clear_widgets()
            except Exception:
                pass
        self._call_widgets = []
        # v3.5.17: убрать плавающий кружок свернутого звонка
        bub = getattr(self, "_call_bubble", None)
        if bub is not None:
            p = bub.parent
            if p is not None:
                p.remove_widget(bub)
        self._call_bubble = None
        self._call_min = False
        self.call_open = False
        self._call_lvl = None
        self._call_lvl_col = None
        self._call_lvl_frac = 0.0
        if self._call_close_ev is not None:
            try:
                self._call_close_ev.cancel()
            except Exception:
                pass
            self._call_close_ev = None
        self._vid_shown = False
        self._cam_ui_on = False
        self._vid_err_shown = False
        # v3.5.23: убрать оверлей фуллскрина, если был открыт
        ov = getattr(self, "_vid_full_ov", None)
        if ov is not None:
            p = ov.parent
            if p is not None:
                p.remove_widget(ov)
        self._vid_full = False
        vbox = getattr(self, "_vid_box", None)
        if vbox is not None:
            vbox.opacity = 0
            vbox.height = dp(1)
        if getattr(self, "_vid_img", None) is not None:
            self._vid_img.texture = None
        self._call_card = None
        self._keep_screen_on(False)

    # ---------------------------------------------- v3.5.18: аватарка звонка
    def _call_bubble_target(self, key):
        """Центр строки чата пира в боковой панели (в координатах chat_root).
        None — строка не найдена или не видна на экране (сайдбар скрыт,
        строка уехала за пределы, телефон в другом режиме)."""
        try:
            row = (getattr(self, "_chat_rows", {}) or {}).get(key)
            r = self.chat_root
            if row is None or row.parent is None or r is None:
                return None
            cx, cy = row.to_window(row.center_x, row.center_y)
            lx, ly = r.to_widget(cx, cy)
            if (lx < -dp(10) or lx > r.width + dp(10)
                    or ly < -dp(10) or ly > r.height + dp(10)):
                return None
            return (lx, ly)
        except Exception:
            return None

    def _place_call_bubble(self):
        """Поставить кружок свернутого звонка на строку чата собеседника
        (маленькая аватарка, как в боковой панели); если строки нет на
        экране — запасная позиция в правом верхнем углу, как раньше."""
        bub = getattr(self, "_call_bubble", None)
        if bub is None:
            return
        be = self.backend
        key = (be.call or {}).get("key")
        c = self._call_bubble_target(key)
        if c is None:
            c = (max(dp(8), self.chat_root.width - dp(84)),
                 max(dp(8), self.chat_root.height - dp(110)))
        bub.pos = (c[0] - bub.width / 2.0, c[1] - bub.height / 2.0)

    def _minimize_call(self, *a):
        # v3.5.17/3.5.18: свернуть звонок в маленькую аватарку на строке
        # чата собеседника (или в правый верхний угол, если строки нет на
        # экране). Звук, таймер и статусы живут: панель просто убирается
        # с экрана и возвращается по тапу (call_open не сбрасывается).
        if not self.call_open or getattr(self, "_call_min", False):
            return
        # v3.5.23: при сворачивании звонка фуллскрин-видео возвращаем в карточку
        self._vid_set_full(False)
        self._call_min = True
        for w in list(self._call_widgets):
            p = w.parent
            if p is not None:
                p.remove_widget(w)
        be = self.backend
        call = be.call or {}
        sess = be.sessions.get(call.get("key"))
        nick = sess.nick if sess else ""
        # v3.5.18: маленькая аватарка (48dp, как в боковой панели) — садится
        # ровно на строку чата собеседника; строки нет на экране — правый
        # верхний угол, как раньше. Тап по аватарке возвращает фуллскрин.
        bub = CallBubble(nick=nick,
                         photo=self.peer_photo(nick) if nick else None,
                         on_tap=self._restore_call,
                         d=dp(48), avd=dp(38))
        self._call_bubble = bub
        self._place_call_bubble()
        self.chat_root.add_widget(bub)

    def _restore_call(self, *a):
        # v3.5.17: тап по кружку — вернуть фуллскрин-панель звонка
        if not getattr(self, "_call_min", False):
            return
        self._call_min = False
        bub = getattr(self, "_call_bubble", None)
        if bub is not None:
            p = bub.parent
            if p is not None:
                p.remove_widget(bub)
            self._call_bubble = None
        # порядок важен: сначала завеса, потом панель (z-порядок)
        for w in self._call_widgets:
            self.chat_root.add_widget(w)
        # v3.5.23: если до сворачивания смотрели видео — оверлей снова наверх
        self._vid_raise_full()

    def _set_call_buttons(self, state):
        box = self.call_btn_box
        box.clear_widgets()
        self._mute_btn = None
        self._spk_btn = None
        phone = is_phone()
        fnt = dp(15) if phone else dp(13)

        def add(text, color, cb):
            b = styled_button(text, color, size_hint=(1, 1), font_size=fnt)
            b.bind(on_release=cb)
            box.add_widget(b)

        if state == "in":
            add("Ответить", GREEN, lambda i: self.backend.accept_call())
            add("Отклонить", RED, lambda i: self.backend.reject_call())
        elif state == "out":
            add("Отменить", RED, lambda i: self.backend.hangup())
        elif state == "active":
            self._mute_btn = styled_button("Микрофон: вкл", GRAY,
                                           size_hint=(1, 1), font_size=fnt)
            self._mute_btn.bind(on_release=lambda i: self._toggle_mute())
            android = self._activity() is not None
            cam_on = getattr(self, "_cam_ui_on", False)

            def add_cam():
                b = styled_button(
                    "Видео: вкл" if cam_on else "Видео: выкл",
                    GREEN if cam_on else GRAY,
                    size_hint=(1, 1), font_size=fnt)
                b.bind(on_release=lambda i: self._toggle_video_btn())
                box.add_widget(b)

            def add_scr():
                # v3.5.8: демка экрана — ПК (WebRTC или релей)
                # и телефон (MediaProjection -> релей)
                scr_on = bool((self.backend.call or {}).get("scr_on"))
                sb = styled_button(
                    "Экран: вкл" if scr_on else "Экран: выкл",
                    GREEN if scr_on else GRAY,
                    size_hint=(1, 1), font_size=fnt)
                sb.bind(on_release=lambda i: self._toggle_screen_btn())
                box.add_widget(sb)

            if phone and android:
                row = BoxLayout(size_hint_y=None, height=dp(52),
                                spacing=dp(10))
                row.add_widget(self._mute_btn)
                self._spk_btn = styled_button("Динамик: выкл", GRAY,
                                              size_hint=(1, 1), font_size=fnt)
                self._spk_btn.bind(on_release=lambda i: self._toggle_speaker())
                row.add_widget(self._spk_btn)
                box.add_widget(row)
                add_cam()
                # v3.5.39: кнопку «Экран» на телефоне убрали — с targetSdk 34
                # MediaProjection требует foreground-сервис типа mediaProjection,
                # без него Android всегда кидает SecurityException («Android не
                # дал запись»). Вернуть после реализации сервиса.
                add("Завершить", RED, lambda i: self.backend.hangup())
            else:
                box.add_widget(self._mute_btn)
                if android:
                    self._spk_btn = styled_button(
                        "Динамик: выкл", GRAY, size_hint=(1, 1), font_size=fnt)
                    self._spk_btn.bind(
                        on_release=lambda i: self._toggle_speaker())
                    box.add_widget(self._spk_btn)
                add_cam()
                add_scr()
                add("Завершить", RED, lambda i: self.backend.hangup())

    # ---------------------------------------------------------------- события
    def on_call_outgoing(self, key, cid):
        self._keep_screen_on(True)
        self._open_call_card("Вызов…")
        self._set_call_buttons("out")

    def on_call_incoming(self, key, cid):
        self._popup_from_tray()
        self._keep_screen_on(True)
        self._open_call_card("Входящий звонок")
        self._set_call_buttons("in")

    def on_call_active(self, key, cid):
        if not self.call_open:
            self._open_call_card("Соединено")
        _key = str((self.backend.call or {}).get("key", ""))
        self.call_status.text = (
            "[color=" + OK + "]Соединено (релей)[/color]"
            if _key.startswith("mqtt:")
            else "[color=" + OK + "]Соединено (P2P)[/color]")
        self._set_call_buttons("active")
        if self._call_timer_ev is None:
            self._call_timer_ev = Clock.schedule_interval(self._call_tick, 1.0)

    def on_call_ended(self, key, why):
        if self.call_open:
            self.call_status.text = esc(why)
            self._call_close_ev = Clock.schedule_once(
                lambda dt: self._close_call_card(), 1.2)
        else:
            self.set_conn(why, "warn")

    def on_call_status(self, text, kind=""):
        if self.call_open and self.call_status is not None:
            # ошибки (нет микрофона, нет звука) — крупно и красно, чтобы их
            # видно было
            self.call_status.color = ((0.9725, 0.4431, 0.4431, 1) if kind == "bad"
                                      else TXT_MUTED)
            self.call_status.text = esc(text)
        else:
            self.set_conn(text, kind)

    # ---------------------------------------------------------------- кнопки
    def _activity(self):
        try:
            autoclass, _ja = _jni()
        except Exception:
            return None
        for cls, attr in (("org.kivy.android.PythonActivity", "mActivity"),
                          ("ru.iiec.pydroid3.PydroidActivity", "mActivity"),
                          ("ru.iiec.pydroid3.MainActivity", "mActivity")):
            try:
                act = getattr(autoclass(cls), attr, None)
            except Exception:
                act = None
            if act is not None:
                return act
        return None

    def _keep_screen_on(self, on):
        # v2.3.0: не гасить экран во время звонка (FLAG_KEEP_SCREEN_ON)
        act = self._activity()
        if act is None:
            return
        try:
            win = act.getWindow()
            if win is None:
                return
            if on:
                win.addFlags(128)
            else:
                win.clearFlags(128)
        except Exception:
            pass

    def _toggle_speaker(self):
        self._spk_on = not bool(getattr(self, "_spk_on", False))
        act = self._activity()
        if act is not None:
            try:
                am = act.getSystemService("audio")
                if am is not None:
                    am.setSpeakerphoneOn(self._spk_on)
            except Exception:
                pass
        if self._spk_btn is not None:
            self._spk_btn.text = ("Динамик: вкл" if self._spk_on
                                  else "Динамик: выкл")
            self._spk_btn.fill = ACCENT_BTN if self._spk_on else GRAY

    def _toggle_mute(self):
        mute = self.backend.toggle_mute()
        if self._mute_btn is not None:
            self._mute_btn.text = "Микрофон: выкл" if mute else "Микрофон: вкл"
            self._mute_btn.fill = RED if mute else GRAY

    def _toggle_video_btn(self):
        on = self.backend.toggle_camera()
        self._cam_ui_on = bool(on)
        if self.call_open:
            self._set_call_buttons("active")
        return on

    def _toggle_screen_btn(self):
        """v3.5.4: кнопка «Экран» в звонке (ПК)."""
        on = self.backend.toggle_screen()
        if self.call_open:
            self._set_call_buttons("active")
        return on

    def on_screen_state(self, on):
        """v3.5.4: демонстрация экрана собеседника завершилась — свернуть окно."""
        if not on and getattr(self, "_vid_shown", False):
            self._vid_shown = False
            # v3.5.23: закрыть фуллскрин, если видео смотрели на весь экран
            self._vid_set_full(False)
            vbox = getattr(self, "_vid_box", None)
            if vbox is not None:
                vbox.opacity = 0
                vbox.height = dp(1)
            img = getattr(self, "_vid_img", None)
            if img is not None:
                img.texture = None
            av = getattr(self, "_call_av", None)
            d = getattr(self, "_call_av_size", None)
            if av is not None and d:
                av.opacity = 1
                av.size_hint = (None, None)
                av.size = (d, d)
        if self.call_open:
            self._set_call_buttons("active")

    def on_video_state(self, on):
        self._cam_ui_on = bool(on)
        if not on and getattr(self, "_vid_shown", False):
            self._vid_shown = False
            # v3.5.23: закрыть фуллскрин, если видео смотрели на весь экран
            self._vid_set_full(False)
            vbox = getattr(self, "_vid_box", None)
            if vbox is not None:
                vbox.opacity = 0
                vbox.height = dp(1)
            img = getattr(self, "_vid_img", None)
            if img is not None:
                img.texture = None
            av = getattr(self, "_call_av", None)
            d = getattr(self, "_call_av_size", None)
            if av is not None and d:
                av.opacity = 1
                av.size_hint = (None, None)
                av.size = (d, d)
        if self.call_open:
            self._set_call_buttons("active")

    def on_peer_video(self, on):
        """v2.6.7: собеседник включил/выключил свою камеру (сигнал a=="video")."""
        if not on and getattr(self, "_vid_shown", False):
            self._vid_shown = False
            # v3.5.23: закрыть фуллскрин, если видео смотрели на весь экран
            self._vid_set_full(False)
            vbox = getattr(self, "_vid_box", None)
            if vbox is not None:
                vbox.opacity = 0
                vbox.height = dp(1)
            img = getattr(self, "_vid_img", None)
            if img is not None:
                img.texture = None
            av = getattr(self, "_call_av", None)
            d = getattr(self, "_call_av_size", None)
            if av is not None and d:
                av.opacity = 1
                av.size_hint = (None, None)
                av.size = (d, d)
        if self.call_open:
            self._set_call_buttons("active")

    def on_video_frame(self, jpeg):
        if not self.call_open or not jpeg:
            return
        # v3.5.23: в режиме фуллскрина кадры идут в оверлей
        img = (getattr(self, "_vid_full_img", None)
               if getattr(self, "_vid_full", False)
               else getattr(self, "_vid_img", None))
        if img is None:
            img = getattr(self, "_vid_img", None)
        if img is None:
            return
        # v2.6.8: два пути отрисовки. На Android первым идёт прямой
        # PIL -> rgba-текстура OpenGL: CoreImage/img_pil на Pydroid умеет
        # отдавать текстуру, которая рисуется чёрной. На ПК — наоборот.
        try:
            from kivy.utils import platform as _plat
            _android = (_plat == "android")
        except Exception:
            _android = False
        order = (["pil", "ci"] if _android else ["ci", "pil"])
        tex = None
        err1 = err2 = None
        used = "?"
        for which in order:
            try:
                if which == "ci":
                    from kivy.core.image import Image as CoreImage
                    tex = CoreImage(io.BytesIO(jpeg), ext="jpg",
                                    nocache=True).texture
                else:
                    from kivy.graphics.texture import Texture
                    import PIL.Image as _PIL
                    im = _PIL.open(io.BytesIO(jpeg))
                    im = im.convert("RGBA").transpose(_PIL.FLIP_TOP_BOTTOM)
                    if not getattr(self, "_vid_ext_logged", False):
                        self._vid_ext_logged = True
                        try:
                            g = im.convert("L")
                            print("[VID] яркость кадра: min=%s max=%s"
                                  % g.getextrema())
                        except Exception:
                            pass
                    tex = Texture.create(size=im.size, colorfmt="rgba")
                    tex.blit_buffer(im.tobytes(), colorfmt="rgba",
                                    bufferfmt="ubyte")
                used = which
                break
            except Exception as e:
                if order[0] == which:
                    err1 = e
                else:
                    err2 = e
        if tex is None:
            if not getattr(self, "_vid_err_shown", False):
                self._vid_err_shown = True
                print("[VID] кадр получен, но не отрисовался: "
                      "%r / %r" % (err1, err2))
                try:
                    self.set_conn("Кадры видео не отображаются", "warn")
                except Exception:
                    pass
            return
        if not getattr(self, "_vid_dec_logged", False):
            self._vid_dec_logged = True
            print("[VID] декодер: %s" % used)
        img.texture = tex
        img.canvas.ask_update()   # v2.6.7: явная перерисовка
        if not self._vid_shown:
            try:
                self._vid_shown = True
                vbox = getattr(self, "_vid_box", None)
                if vbox is None:
                    print("[VID] нет _vid_box — карточка звонка старая?")
                    return
                inner_w = max(vbox.width - dp(4), dp(10))
                h = min(inner_w * 3.0 / 4.0, dp(230))
                vbox.height = h + dp(4)
                vbox.opacity = 1
                av = getattr(self, "_call_av", None)
                d = getattr(self, "_call_av_size", dp(120))
                if av is not None:
                    av.opacity = 0
                    av.size_hint = (None, None)
                    av.size = (av.width, 0)
                # v3.5.17: панель звонка фуллскрин — место под видео есть
                # всегда, ресайз карточки больше не нужен
                self._vid_geom(vbox)
                print("[VID] окно видео: box=%dx%d op=%.1f tex=%s"
                      % (vbox.width, vbox.height, vbox.opacity,
                         (tex.width, tex.height)))
            except Exception as e:
                print("[VID] ошибка разворачивания видео-окна: %r" % (e,))

    def _vid_geom(self, i, _v=None):
        bg = getattr(self, "_vid_bg", None)
        ln = getattr(self, "_vid_border", None)
        if bg is not None:
            bg.pos = i.pos
            bg.size = i.size
        if ln is not None:
            ln.rounded_rectangle = (i.x, i.y, i.width, i.height, dp(14))

    # ---------------- v3.5.23: фуллскрин видео собеседника ----------------
    def _vid_img_touch(self, w, touch):
        """Тап по мини-видео в карточке звонка — развернуть на весь экран."""
        if not getattr(self, "_vid_shown", False):
            return False
        if getattr(self, "_vid_full", False):
            return False
        if getattr(self, "_call_min", False):
            return False
        if w.collide_point(*touch.pos):
            self._vid_set_full(True)
            return True
        return False

    def _vid_set_full(self, on):
        """v3.5.23: развернуть/свернуть видео собеседника на весь экран.

        Полноэкранный режим — чёрный оверлей поверх всего chat_root, в него
        идёт тот же поток кадров (демка или вебка собеседника). Тап по видео
        или кнопка «Свернуть» возвращает обычный размер (обратно в дефолт
        можно всегда)."""
        if on == bool(getattr(self, "_vid_full", False)):
            return
        r = self.chat_root
        if r is None:
            return
        if on:
            ov = getattr(self, "_vid_full_ov", None)
            if ov is None:
                ov = FloatLayout(size_hint=(1, 1))
                with ov.canvas.before:
                    Color(0, 0, 0, 1)
                    self._vid_full_bg = Rectangle(pos=ov.pos, size=ov.size)
                ov.bind(pos=self._vid_full_geom, size=self._vid_full_geom)
                fim = Image(fit_mode="contain")
                fim.bind(on_touch_down=self._vid_full_touch)
                ov.add_widget(fim)
                btn = styled_button("Свернуть", GRAY_BTN,
                                    size_hint=(None, None),
                                    size=(dp(120), dp(36)),
                                    pos_hint={"right": 0.99, "top": 0.99})
                btn.bind(on_release=lambda i: self._vid_set_full(False))
                ov.add_widget(btn)
                self._vid_full_ov = ov
                self._vid_full_img = fim
            fim = self._vid_full_img
            mimg = getattr(self, "_vid_img", None)
            if fim is not None and mimg is not None:
                fim.texture = mimg.texture
                fim.canvas.ask_update()
            r.add_widget(ov)
            self._vid_full = True
            # мини-видео в карточке прячем (оверлей закрывает её целиком)
            vbox = getattr(self, "_vid_box", None)
            if vbox is not None:
                vbox.opacity = 0
                vbox.height = dp(1)
        else:
            ov = getattr(self, "_vid_full_ov", None)
            if ov is not None:
                p = ov.parent
                if p is not None:
                    p.remove_widget(ov)
            self._vid_full = False
            # вернуть кадры в мини-окно карточки, если видео ещё идёт
            fim = getattr(self, "_vid_full_img", None)
            mimg = getattr(self, "_vid_img", None)
            if mimg is not None and fim is not None:
                mimg.texture = fim.texture
                mimg.canvas.ask_update()
            if getattr(self, "_vid_shown", False):
                vbox = getattr(self, "_vid_box", None)
                if vbox is not None:
                    inner_w = max(vbox.width - dp(4), dp(10))
                    h = min(inner_w * 3.0 / 4.0, dp(230))
                    vbox.height = h + dp(4)
                    vbox.opacity = 1
                    self._vid_geom(vbox)

    def _vid_full_touch(self, w, touch):
        """Тап по фуллскрин-видео — вернуть обычный размер."""
        if (getattr(self, "_vid_full", False)
                and w.collide_point(*touch.pos)):
            self._vid_set_full(False)
            return True
        return False

    def _vid_full_geom(self, i, _v=None):
        bg = getattr(self, "_vid_full_bg", None)
        if bg is not None:
            bg.pos = i.pos
            bg.size = i.size

    def _vid_raise_full(self):
        """Поднять оверлей фуллскрина наверх (после восстановления звонка)."""
        if not getattr(self, "_vid_full", False):
            return
        ov = getattr(self, "_vid_full_ov", None)
        r = self.chat_root
        if ov is not None and r is not None and ov.parent is r:
            r.remove_widget(ov)
            r.add_widget(ov)

    # ------------------------------------------------ v3.5.26: фото

    def _img_open_full(self, path):
        """v3.5.26: открыть фото/кружок на весь экран приложения.
        Чёрный оверлей поверх chat_root, тап по фото или «Свернуть» —
        закрыть. GIF играем сами (v3.5.27): PIL декодирует кадры в текстуры,
        Clock их листает — Kivy-провайдер GIF глючит (белый экран на части
        файлов, bad transparency mask). Нет PIL — Kivy-путь; PIL есть, но
        не декодировался — чёрный фон оверлея (v3.5.28)."""
        r = self.chat_root
        if r is None:
            return
        ov = getattr(self, "_img_full_ov", None)
        if ov is None:
            ov = FloatLayout(size_hint=(1, 1))
            with ov.canvas.before:
                Color(0, 0, 0, 1)
                self._img_full_bg = Rectangle(pos=ov.pos, size=ov.size)
            ov.bind(pos=self._img_full_geom, size=self._img_full_geom)
            fim = Image(fit_mode="contain", nocache=True)
            fim.bind(on_touch_down=self._img_full_touch)
            ov.add_widget(fim)
            btn = styled_button("Свернуть", GRAY_BTN,
                                size_hint=(None, None),
                                size=(dp(120), dp(36)),
                                pos_hint={"right": 0.99, "top": 0.99})
            btn.bind(on_release=lambda i: self._img_close_full())
            ov.add_widget(btn)
            self._img_full_ov = ov
            self._img_full_img = fim
        fim = self._img_full_img
        # v3.5.27: GIF показываем своим проигрывателем (PIL -> текстуры);
        # Kivy-загрузку GIF не используем — на части файлов белый экран.
        # Нет PIL/не декодировался — падаем на обычный Kivy-путь.
        self._img_anim_stop()
        self._circle_audio_stop()   # v3.5.30: звук предыдущего кружка — стоп
        if str(path).lower().endswith(".gif"):
            fim.source = ""
            fim.texture = None
            r.add_widget(ov)
            self._img_full = True
            if not self._img_anim_start(path):
                # v3.5.28: белый экран — это Kivy-GIF-загрузчик; отдаём ему
                # файл ТОЛЬКО если PIL отсутствует вовсе. Иначе — чёрный фон.
                if img_pil() is None:
                    fim.source = path
                    try:
                        fim.reload()
                    except Exception:
                        pass
                    fim.canvas.ask_update()
        else:
            fim.source = path
            try:
                fim.reload()
            except Exception:
                pass
            fim.canvas.ask_update()
            r.add_widget(ov)
            self._img_full = True

    def _img_full_touch(self, w, touch):
        """Тап по фуллскрин-фото — закрыть."""
        if (getattr(self, "_img_full", False)
                and w.collide_point(*touch.pos)):
            self._img_close_full()
            return True
        return False

    def _img_close_full(self, *a):
        """Свернуть фуллскрин-фото."""
        ov = getattr(self, "_img_full_ov", None)
        if ov is not None:
            p = ov.parent
            if p is not None:
                p.remove_widget(ov)
        self._img_full = False
        self._img_anim_stop()   # v3.5.27: стоп кадрового проигрывателя GIF
        self._circle_audio_stop()   # v3.5.30: стоп звука кружка
        fim = getattr(self, "_img_full_img", None)
        if fim is not None:
            try:
                fim.anim_reset(False)
            except Exception:
                pass
            fim.source = ""
            fim.texture = None

    def _img_anim_start(self, path):
        """v3.5.27: свой проигрыватель GIF на фуллскрине: PIL декодирует кадры
        в текстуры, Clock их листает (длительность кадра — из GIF, зажата в
        30..500 мс). Бюджет видеопамяти 48 МБ: тяжёлые GIF ужимаются до 720
        по большей стороне и/или прореживаются. Прозрачные кадры
        композитим на чёрный (голый convert("RGB") у P-кадров с transparency
        даёт белый фон), битые кадры пропускаем — играем что успели, один
        кадр показываем статично. False — совсем не декодировался (нет PIL,
        битый файл); Kivy-загрузчику GIF не отдаём почти никогда — он и
        есть белый экран (v3.5.28)."""
        try:
            from PIL import Image as PILImage
            from kivy.graphics.texture import Texture
            try:
                _FLIP = PILImage.Transpose.FLIP_TOP_BOTTOM
            except AttributeError:
                _FLIP = PILImage.FLIP_TOP_BOTTOM  # v3.5.29: старые Pillow

            def _gif_rgb(fsrc):
                # v3.5.28: прозрачные кадры — на чёрный RGB (фон оверлея
                # тоже чёрный); маска — L-канал, без «bad transparency mask»
                if fsrc.mode == "RGB":
                    return fsrc
                try:
                    rgba = fsrc.convert("RGBA")
                    bg = PILImage.new("RGB", rgba.size, (0, 0, 0))
                    bg.paste(rgba, mask=rgba.getchannel("A"))
                    return bg
                except Exception:
                    return fsrc.convert("RGB")

            # v3.5.30: у кружка после GIF-трейлера лежит хвост HYA1+wav
            # (звук) — PIL отдаём только GIF-часть, хвост играет плеер
            wav = circle_wav_of(path)
            gif_raw = circle_gif_bytes(path)
            if gif_raw is None:
                return False
            im = PILImage.open(io.BytesIO(gif_raw))
            n = int(getattr(im, "n_frames", 1))
            im.seek(0)
            w, h = im.size
            sc = min(1.0, 720.0 / float(max(w, h)))
            W = max(int(w * sc) // 2 * 2, 2)
            H = max(int(h * sc) // 2 * 2, 2)
            maxf = max(2, min(n, int(48 * 1024 * 1024 // (W * H * 3))))
            stride = max(1, n // maxf)
            texs = []
            durs = []
            for i in range(0, n, stride):
                try:
                    im.seek(i)
                    fr = _gif_rgb(im)
                except Exception:
                    break  # v3.5.28: битый кадр — играем то, что успели
                if fr.size != (W, H):
                    fr = fr.resize((W, H))
                # v3.5.29: PIL хранит строки сверху-вниз, GL-текстура Kivy —
                # снизу-вверх; без переворота кадр на фуллскрине вверх ногами
                fr = fr.transpose(_FLIP)
                tex = Texture.create(size=(W, H), colorfmt="rgb")
                tex.blit_buffer(fr.tobytes(), colorfmt="rgb",
                                bufferfmt="ubyte")
                texs.append(tex)
                durs.append(float(im.info.get("duration") or 100.0))
                if len(texs) >= maxf:
                    break
            try:
                im.close()
            except Exception:
                pass
            # v3.5.30: звук кружка — параллельно с кадрами
            if wav and hasattr(self, "_circle_audio_start"):
                self._circle_audio_start(wav)
            if len(texs) < 2:
                if not texs:
                    return False
                # v3.5.28: один кадр — статичная текстура, Kivy-GIF не нужен
                self._img_anim_tex = texs
                self._img_anim_i = 0
                self._img_anim_ev = None
                _fim = getattr(self, "_img_full_img", None)
                if _fim is not None:
                    _fim.texture = texs[0]
                return True
            self._img_anim_tex = texs
            self._img_anim_i = 0
            fim = getattr(self, "_img_full_img", None)
            if fim is not None:
                fim.texture = texs[0]
            step = max(0.03, min(0.5, sum(durs) / len(durs) / 1000.0))
            self._img_anim_ev = Clock.schedule_interval(
                self._img_anim_tick, step)
            return True
        except Exception:
            traceback.print_exc()
            return False

    def _img_anim_tick(self, dt):
        """v3.5.27: кадр анимации — следующий; после закрытия фуллскрина
        проигрыватель гасит сам себя."""
        texs = getattr(self, "_img_anim_tex", None)
        if (not texs or not getattr(self, "_img_full", False)
                or getattr(self, "_img_anim_ev", None) is None):
            self._img_anim_stop()
            return
        self._img_anim_i = (self._img_anim_i + 1) % len(texs)
        fim = getattr(self, "_img_full_img", None)
        if fim is not None:
            fim.texture = texs[self._img_anim_i]

    def _img_anim_stop(self):
        """v3.5.27: стоп проигрывателя GIF (Clock + текстуры)."""
        ev = getattr(self, "_img_anim_ev", None)
        if ev is not None:
            ev.cancel()
        self._img_anim_ev = None
        self._img_anim_tex = None
        self._img_anim_i = 0

    # ------------------- v3.5.30: звук кружка на фуллскрине

    def _circle_audio_start(self, wav):
        """Звук кружка: vm_play_worker в отдельном потоке (wav-контейнер из
        аудио-хвоста HYA1) + Clock-фолбэк автостопа по длительности."""
        self._circle_audio_stop()
        if not wav:
            return
        dur = max(0.5, (len(wav) - 44) / 2.0 / float(VM_RATE))
        st = {"stop": False, "data": wav, "err": "", "pos": 0.0,
              "speed": 1.0, "pos0": 0.0, "seek": None, "thr": None}
        thr = threading.Thread(target=vm_play_worker, args=(st,),
                               name="hy-circle-aud", daemon=True)
        st["thr"] = thr
        self._circle_play = st
        thr.start()
        self._circle_ev = Clock.schedule_once(
            self._circle_audio_done, dur + 0.3)

    def _circle_audio_done(self, dt):
        st = getattr(self, "_circle_play", None)
        if st is None or st.get("stop"):
            return
        st["stop"] = True
        self._circle_play = None
        self._circle_ev_stop()

    def _circle_ev_stop(self):
        ev = getattr(self, "_circle_ev", None)
        if ev is not None:
            ev.cancel()
        self._circle_ev = None

    def _circle_audio_stop(self, *a):
        """Стоп звука кружка (поток + Clock-фолбэк)."""
        self._circle_ev_stop()
        st = getattr(self, "_circle_play", None)
        if st is not None:
            st["stop"] = True
            thr = st.get("thr")
            if thr is not None:
                try:
                    thr.join(timeout=1.0)
                except Exception:
                    pass
            self._circle_play = None

    def _img_full_geom(self, i, _v=None):
        bg = getattr(self, "_img_full_bg", None)
        if bg is not None:
            bg.pos = i.pos
            bg.size = i.size

    def _lvl_sync(self, i, _v=None):
        # v2.0.0: геометрия HY-БАРа следует за раскладкой карточки
        bg = getattr(self, "_call_lvl_bg", None)
        fr = getattr(self, "_call_lvl", None)
        if bg is None or fr is None:
            return
        bg.pos = i.pos
        bg.size = i.size
        self._call_lvl_w = max(i.width - dp(4), 0.0)
        fr.pos = (i.x + dp(2), i.y + dp(3))
        fr.size = (self._call_lvl_w * self._call_lvl_frac, dp(4))

    def _call_tick(self, dt):
        call = self.backend.call
        if call is None or call.get("state") != "active" \
                or not call.get("started"):
            return
        s = int(time.time() - call["started"])
        if self.call_timer is not None:
            self.call_timer.text = "%02d:%02d" % (s // 60, s % 60)
        if call.get("wrtc_on") and self.call_status is not None:
            _t = "[color=" + OK + "]WebRTC P2P (Opus)[/color]"
            if self.call_status.text != _t:
                self.call_status.text = _t
        # v2.0.0 HY-БАР: сколько кадров (по 20 мс) ждёт в джиттер-буфере.
        # Зелёный >= 15 кадров (300 мс), жёлтый >= 8, красный — бак пуст.
        fr = getattr(self, "_call_lvl", None)
        if fr is not None:
            audio = call.get("audio")
            depth = 0
            if audio is not None:
                oq = getattr(audio, "_out_q", None)
                if oq is not None:
                    depth = len(oq) + len(getattr(audio, "_residual",
                                                  b"")) // FRAME
            self._call_lvl_frac = max(0.0, min(1.0, depth / 25.0))
            if depth >= 15:
                self._call_lvl_col.rgba = (0.2902, 0.8706, 0.502, 1)
            elif depth >= 8:
                self._call_lvl_col.rgba = (0.9843, 0.749, 0.1412, 1)
            else:
                self._call_lvl_col.rgba = (1.0, 0.42, 0.42, 1)
            fr.size = (self._call_lvl_w * self._call_lvl_frac, dp(4))

# ----------------------------------------------------------------------
# UI: модальные окна
# ----------------------------------------------------------------------