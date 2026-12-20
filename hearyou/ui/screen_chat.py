# -*- coding: utf-8 -*-
# HEARYOU — главный экран: шапка (меню, аватар пира, имя, статус, звонок,
# новый чат), лента сообщений, панель ввода.


from kivy.clock import Clock
from kivy.core.window import Window
from kivy.graphics import Color
from kivy.graphics import Rectangle
from kivy.metrics import dp
from kivy.uix.anchorlayout import AnchorLayout
from kivy.uix.boxlayout import BoxLayout
from kivy.uix.floatlayout import FloatLayout
from kivy.uix.gridlayout import GridLayout
from kivy.uix.label import Label
from kivy.uix.scrollview import ScrollView
from hearyou.audio import is_phone
from hearyou.common import ACCENT_BTN, OK
from hearyou.design import BG, GRAY_BTN, GREEN_BTN, SURFACE, TXT, _btn_text, _set_icon_a, avatar_label, gear_button, hint_label, icon_button, status_label, styled_input, vector_icon
class _RootFL(FloatLayout):
    """v2.9.0: свайп вправо на телефоне возвращает из переписки к чатам."""

    def __init__(self, app=None, **kw):
        super(_RootFL, self).__init__(**kw)
        self.app = app

    def on_touch_move(self, touch):
        app = self.app
        if (app is not None
                and not getattr(touch, "is_mouse_scrolling", True)
                and not app.modal_open
                # v3.5.17: при СВЕРНУТОМ звонке свайп работает (фуллскрин-звонок
                # по-прежнему блокирует, чтобы не листнуть чат случайно)
                and not (app.call_open
                         and not getattr(app, "_call_min", False))
                and is_phone()
                and getattr(app, "_chat_page_open", False)):
            tot_dx = touch.sx - getattr(touch, "ox", touch.sx)
            tot_dy = touch.sy - getattr(touch, "oy", touch.sy)
            if tot_dx > 0.12 and abs(tot_dy) < abs(tot_dx) * 0.8:
                app.close_chat_page()
                return True
        return super(_RootFL, self).on_touch_move(touch)


class LogScroll(ScrollView):
    """v2.8.1: тап по ленте убирает клавиатуру (поведение мессенджеров),
    при этом тап честно доходит до пузырей и кнопок ГС."""

    app = None

    def on_touch_down(self, touch):
        app = self.app
        if (app is not None
                and not getattr(touch, "is_mouse_scrolling", False)):
            ti = getattr(app, "msg_input", None)
            if ti is not None and ti.focus:
                ti.focus = False
        return super(LogScroll, self).on_touch_down(touch)


class _CoverVL(BoxLayout):
    """v2.9.2: завеса «выбери чат» — пока чат не выбран, закрывает правую
    панель целиком и перехватывает все касания (ни звонка, ни ввода)."""

    def on_touch_down(self, touch):
        # v3.1.6: отключённая завеса НЕ должна глотать касания. Kivy в
        # Widget.on_touch_down при disabled + collide_point возвращает True,
        # поэтому невидимая завеса (opacity 0, disabled=True) после выбора
        # чата съедала ВСЕ касания над перепиской: нельзя было листать,
        # писать, звонить и слушать ГС.
        if self.disabled:
            return False
        if self.collide_point(*touch.pos):
            return True
        return super(_CoverVL, self).on_touch_down(touch)


class ChatScreenMixin:
    def build_chat_screen(self):
        root = _RootFL(self)
        self.chat_root = root
        phone = is_phone()

        # v2.9.0: страница переписки (шапка + лента + ввод).
        # ПК — стоит справа от постоянного сайдбара;
        # телефон — выезжает справа поверх списка чатов.
        # v2.9.2: обёртка — настоящая переписка + завеса «выбери чат»
        conv_wrap = FloatLayout(size_hint=(None, 1))
        self.conv_page = conv_wrap
        # v3.1.1: БАГ-ФИКС. FloatLayout позиционирует детей ТОЛЬКО по pos_hint;
        # без {"x": 0, "y": 0} main оставался в (0,0) ОКНА, пока conv_wrap
        # уезжал на x=280 — весь диалог рендерился под сайндбаром.
        main = BoxLayout(orientation="vertical", pos_hint={"x": 0, "y": 0})
        conv_wrap.add_widget(main)
        if phone:
            conv_wrap.pos = (Window.width, 0)

        # Тень у левого края страницы переписки — только для ПК (панель
        # стоит рядом с сайдбаром). На телефоне страница выезжает над
        # чистым фоном (список скрыт), тень не нужна вовсе (v3.2.1).
        with conv_wrap.canvas.before:
            self._conv_shc1 = Color(0, 0, 0, 0.0)
            self._conv_sh1 = Rectangle(size=(dp(3), 1))
            self._conv_shc2 = Color(0, 0, 0, 0.0)
            self._conv_sh2 = Rectangle(size=(dp(8), 1))

        def _conv_sh(i, p):
            self._conv_sh1.pos = (p[0] - dp(3), p[1])
            self._conv_sh2.pos = (p[0] - dp(11), p[1])

        def _conv_shs(i, s):
            self._conv_sh1.size = (dp(3), s[1])
            self._conv_sh2.size = (dp(8), s[1])

        conv_wrap.bind(pos=_conv_sh, size=_conv_shs)
        if not phone:
            self._conv_shc1.rgba = (0, 0, 0, 0.22)
            self._conv_shc2.rgba = (0, 0, 0, 0.10)

        # ---- шапка (тёмная панель с тонкой нижней границей)
        # v3.2.0: на телефоне поля и промежутки меньше — кнопки не выезжают
        header = BoxLayout(size_hint=(1, None),
                           height=dp(60) if is_phone() else dp(64),
                           padding=[dp(6) if is_phone() else dp(8), dp(6)],
                           spacing=dp(6) if is_phone() else dp(8))
        with header.canvas.before:
            Color(*SURFACE)
            self._hdr_bg = Rectangle(pos=header.pos, size=header.size)
            Color(1, 1, 1, 0.05)
            self._hdr_ln = Rectangle(pos=(header.x, header.y),
                                     size=(header.width, dp(1)))
        header.bind(
            pos=lambda i, p: (setattr(self._hdr_bg, "pos", p),
                              setattr(self._hdr_ln, "pos", (p[0], p[1]))),
            size=lambda i, s: (setattr(self._hdr_bg, "size", s),
                               setattr(self._hdr_ln, "size", (s[0], dp(1)))))

        # v2.9.0: телефон — «назад» к списку чатов; ПК — сайдбар и так виден
        if phone:
            # v3.2.0: 40dp вместо 48 — больше места имени пира
            back = icon_button("<", width=40, font=20)
            back.bind(on_release=lambda i: self.close_chat_page())
            header.add_widget(back)
        else:
            # v3.0.0: ПК — показать/скрыть панель чатов
            # v3.1.7: "≡" (U+2261) — tofu в шрифте Kivy; надёжный текст «Чаты»
            burger = icon_button("Чаты", width=64, font=14)
            burger.bind(on_release=lambda i: self.toggle_sidebar())
            header.add_widget(burger)

        # аватар активного чата (обновляется из update_title)
        # v3.2.0: 38dp на телефоне
        self.header_av_holder = AnchorLayout(
            size_hint=(None, 1),
            width=dp(38) if is_phone() else dp(44))
        header.add_widget(self.header_av_holder)

        # имя + статус соединения (как в Telegram)
        tblock = BoxLayout(orientation="vertical", size_hint=(1, 1),
                           spacing=dp(1))
        self.chat_title = Label(markup=True, halign="left", valign="middle",
                                text="[b]HEARYOU[/b]", color=TXT,
                                font_size=dp(17), size_hint=(1, 1))
        # v3.1.1: text_size=(w, h) — valign центрирует заголовок по высоте шапки
        self.chat_title.bind(size=lambda i, s: setattr(i, "text_size", s))
        self.conn_label = status_label()
        self.conn_label.text = "Подключение…"
        tblock.add_widget(self.chat_title)
        tblock.add_widget(self.conn_label)
        header.add_widget(tblock)

        # v3.2.2: БАГФИКС двойного dp — icon_button сам применяет dp()
        # к width/font, поэтому сюда передаются СЫРЫЕ числа. Раньше
        # dp(60) превращалось на телефоне в 60*density*density px
        # («Звонок» был 240px вместо 120px и зажимал имя пира).
        # v3.5.35: вместо текста «Звонок» — векторная трубка, кнопка уже
        call_btn = icon_button("", GREEN_BTN,
                               width=40 if is_phone() else 48)
        vector_icon(call_btn, "phone", color=_btn_text(GREEN_BTN))
        call_btn.bind(on_release=lambda i: self.start_call())
        header.add_widget(call_btn)
        # v3.0.0: шестерёнка настроек в шапке диалога
        # v3.2.0: «...» 40dp на телефоне — не выезжает за правый край
        hdr_gear = gear_button(40 if is_phone() else 48)
        hdr_gear.bind(on_release=lambda i: self.open_audio_settings())
        header.add_widget(hdr_gear)
        main.add_widget(header)

        # ---- лента сообщений (FloatLayout: скролл)
        # v3.5.8: плашку «Новые сообщения» убрали — лента всегда
        # едет вниз к новому сообщению
        # v3.1.1: pos_hint — иначе scroll остаётся в (0,0) окна при переносе
        # msg_area (лента уезжала вниз под панель ввода).
        scroll = LogScroll(bar_width=dp(4), do_scroll_x=False,
                           bar_color=(1, 1, 1, 0.15),
                           pos_hint={"x": 0, "y": 0})
        scroll.app = self
        self.msg_scroll = scroll
        # v3.2.0: на телефоне промежутки больше — пузыри не слипаются
        # v3.2.2: единая логика отступов (телефон и ПК): базовый зазор
        # ленты 2dp, а «воздух» между разными авторами даёт BubbleRow
        # (+4dp сверху/снизу у одиночного). Итог: в группе ~2dp,
        # между авторами ~10dp. Раньше padding+spacing складывались
        # и давали на телефоне до 32dp пустоты между сообщениями.
        self.log_grid = GridLayout(cols=1, size_hint_y=None,
                                   spacing=dp(2),
                                   padding=[dp(10), dp(10)])
        self.log_grid.bind(minimum_height=self.log_grid.setter("height"))
        scroll.add_widget(self.log_grid)
        msg_area = FloatLayout()
        msg_area.add_widget(scroll)
        self.msg_area = msg_area   # v3.5.88: обои чата рисуются в его canvas
        main.add_widget(msg_area)

        # ---- панель ввода
        # v3.2.0: на телефоне уже — больше места полю ввода
        input_row = BoxLayout(size_hint=(1, None),
                              height=dp(56) if is_phone() else dp(62),
                              padding=[dp(6) if is_phone() else dp(10), dp(7)],
                              spacing=dp(6) if is_phone() else dp(8))
        with input_row.canvas.before:
            Color(*SURFACE)
            self._inp_bg = Rectangle(pos=input_row.pos, size=input_row.size)
            Color(1, 1, 1, 0.05)
            self._inp_ln = Rectangle(pos=(input_row.x, input_row.top),
                                     size=(input_row.width, dp(1)))
        input_row.bind(
            pos=lambda i, p: (setattr(self._inp_bg, "pos", p),
                              setattr(self._inp_ln, "pos",
                                      (p[0], p[1] + i.height - dp(1)))),
            size=lambda i, s: (setattr(self._inp_bg, "size", s),
                               setattr(self._inp_ln, "size", (s[0], dp(1)))))

        # v3.5.22: отдельная левая кнопка ГС убрана — запись ГС теперь
        # только через адаптивную кнопку отправки справа (пустое поле +
        # тап = микрофон, зажал = запись). Атрибуты оставлены (None)
        # для совместимости старых ссылок.
        self._vm_mic_btn = None
        self._vm_icon = None

        # v3.2.4: кнопка отправки файла (v3.4.8 — векторная иконка документа)
        fb_btn = icon_button("", GRAY_BTN,
                             width=42 if is_phone() else 48)
        vector_icon(fb_btn, "file", bg=GRAY_BTN)
        fb_btn.bind(on_release=lambda i: self.open_file_picker())
        input_row.add_widget(fb_btn)

        # подсказка — только ASCII (без «…»): на части систем глиф «…» в
        # TextInput рисуется как «?»; font_size задаём сразу при создании
        self.msg_input = styled_input(hint_text="Сообщение...",
                                      font_size=dp(16))
        self.msg_input.bind(on_text_validate=lambda i: self.try_send())
        self.msg_input.bind(text=self._on_text_changed)
        self.msg_input.text = ""
        input_row.add_widget(self.msg_input)

        # v3.2.2: сырое число (dp применит icon_button) — было dp(dp(42))
        # v3.5.21: адаптивная кнопка. v3.5.26 — hold + переключение:
        # поле пустое — лицо «ГС», зажал — запись ГС, отпустил — стоп
        # и отправка; короткий тап — лицо «Кружок», зажал — камера
        # пишет кружок (до 15 с), отпустил — GIF уходит как файл.
        # Есть текст — всегда лицо «Отправить».
        send = icon_button("»", ACCENT_BTN,
                           width=42 if is_phone() else 48)
        vector_icon(send, "mic")
        _set_icon_a(send, 0.0)
        send.bind(on_press=lambda i: self._send_btn_press())
        send.bind(on_release=lambda i: self._send_btn_release())
        self.send_btn = send
        self._send_mic_mode = False
        self._mic_press_ev = None
        self._mic_held = False
        self._vm_from_send = False
        # v3.5.26: кружок (видеосообщение) + фикс лица при запуске: пока
        # поле пустое, на кнопке сразу «ГС», а не «Отправить»
        self._vmv = None
        self._vmv_ev = None
        self._vmv_aud = None   # v3.5.30: параллельная запись звука кружка
        self._update_send_face()
        input_row.add_widget(send)
        # v3.4.11: строка живого статуса собеседника над панелью ввода
        self.live_label = Label(markup=True, halign="left", valign="middle",
                                color=OK, font_size=dp(12),
                                size_hint_y=None, height=dp(0), opacity=0,
                                text="")
        self.live_label.bind(
            width=lambda i, w: setattr(i, "text_size", (w, None)))
        main.add_widget(self.live_label)
        # v3.5.30: бар «Ответ: …» над панелью ввода (свайп влево по сообщению)
        self._reply_to = None
        rbar = BoxLayout(size_hint=(1, None), height=dp(0),
                         padding=[dp(12), dp(4)], spacing=dp(8), opacity=0)
        with rbar.canvas.before:
            Color(*SURFACE)
            self._reply_bg = Rectangle(pos=rbar.pos, size=rbar.size)
        rbar.bind(pos=lambda i, p: setattr(self._reply_bg, "pos", p),
                  size=lambda i, s: setattr(self._reply_bg, "size", s))
        self._reply_lbl = Label(markup=True, color=TXT, font_size=dp(12),
                                halign="left", valign="middle", text="")
        self._reply_lbl.bind(
            width=lambda i, w: setattr(i, "text_size", (w, None)))
        rbar.add_widget(self._reply_lbl)
        xbtn = icon_button("x", GRAY_BTN, width=30, font=14)
        xbtn.bind(on_release=lambda i: self._cancel_reply())
        rbar.add_widget(xbtn)
        self._reply_bar = rbar
        main.add_widget(self._reply_bar)
        main.add_widget(input_row)

        # v2.3.0: адаптация к софт-клавиатуре и изменению размера окна
        try:
            Window.bind(keyboard_height=self._on_kb_height)
        except Exception:
            pass
        Window.bind(size=self._on_win_resize)

        # ---- модалка (состояние)
        self.modal_open = False
        self.modal_status = None
        self._modal_widgets = []
        self.menu_key = None
        # v3.2.4: строки-файлы (ts -> BubbleRow) для прогресса передачи
        self._file_rows = {}

        # ---- поле ника/адреса пира (живёт без родителя, использует модалка)
        self.peer_input = styled_input(hint_text="ник или IP:PORT",
                                       size_hint_y=None, height=dp(48))
        self.peer_input.bind(on_text_validate=lambda i: self.try_connect())

        # ---- v2.9.2: завеса «выбери чат» — видна, пока нет выбранного чата
        veil = _CoverVL(orientation="vertical",
                        pos_hint={"x": 0, "y": 0})
        with veil.canvas:
            Color(*BG)
            veil._bg = Rectangle(pos=veil.pos, size=veil.size)
        veil.bind(pos=lambda i, p: setattr(i._bg, "pos", p),
                  size=lambda i, s: setattr(i._bg, "size", s))
        vcenter = AnchorLayout()
        vbox = BoxLayout(orientation="vertical", size_hint=(None, None),
                         size=(dp(300), dp(150)), spacing=dp(14))
        vav = AnchorLayout(size_hint=(1, None), height=dp(76))
        vav.add_widget(avatar_label("HY", dp(76)))
        vlb = hint_label(
            ("Выбери чат слева или создай новый\n"
             "кнопкой «+ Новый чат»") if not phone
            else "Выбери чат в списке или создай новый\nкнопкой «+»")
        # v3.1.1: иначе блок «аватар + подсказка» прибивался к низу vbox
        vlb.size_hint_y = 1
        vlb.bind(size=lambda i, s: setattr(i, "text_size", s))
        vbox.add_widget(vav)
        vbox.add_widget(vlb)
        vcenter.add_widget(vbox)
        veil.add_widget(vcenter)
        conv_wrap.add_widget(veil)
        self._nochat_veil = veil

        # ---- v2.9.0: страница чатов (сайдбар)
        self._build_sidebar(root, phone)
        # v3.1.8: conv_wrap добавляем ПОСЛЕ сайдбара — Kivy рисует
        # добавленных позже детей ПОВЕРХ. На телефоне сайдбар занимает всю
        # ширину окна, и переписка выезжала ПОД него: пользователь видел
        # только список чатов, сама переписка не была видна никогда.
        root.add_widget(conv_wrap)  # v2.9.3 hotfix: main уже внутри conv_wrap

        # ---- геометрия страниц
        if phone:
            root.bind(size=self._pages_sync, pos=self._pages_sync)
            Clock.schedule_once(self._pages_sync, 0)
        else:
            root.bind(size=self._pc_sync, pos=self._pc_sync)
            Clock.schedule_once(self._pc_sync, 0)
        return root

    def _on_kb_height(self, win, h):
        # софт-клавиатура появилась: below_target уже поднимает окно,
        # мы только возвращаем фокус ленты на последние сообщения
        if h and self._near_bottom():
            Clock.schedule_once(self._scroll_bottom, 0.15)

    def _on_win_resize(self, *a):
        Clock.schedule_once(self._rewrap_bubbles, 0.12)

    def _rewrap_bubbles(self, dt):
        grid = getattr(self, "log_grid", None)
        if grid is None:
            return
        for ch in list(grid.children):
            if hasattr(ch, "_rewrap"):
                ch._rewrap()

# ----------------------------------------------------------------------
# UI: лента сообщений
# ----------------------------------------------------------------------