# -*- coding: utf-8 -*-
# HEARYOU — дизайн-система: палитра, скруглённые кнопки, поля, аватары,
# статусы, пузыри сообщений. Все визуальные примитивы собраны здесь.


# ---------------------------------------------------------------- палитра

# v2.8.0: редизайн — нейтральная тёмная база + фиолетовый primary

from hashlib import md5
from kivy.app import App
from kivy.clock import Clock
from kivy.core.image import Image as CoreImage
from kivy.core.window import Window
from kivy.graphics import Color
from kivy.graphics import Ellipse
from kivy.graphics import Line
from kivy.graphics import PopMatrix
from kivy.graphics import PushMatrix
from kivy.graphics import Rectangle
from kivy.graphics import Rotate
from kivy.graphics import RoundedRectangle
from kivy.metrics import dp
from kivy.properties import ListProperty, ObjectProperty
from kivy.event import EventDispatcher
from kivy.uix.boxlayout import BoxLayout
from kivy.uix.button import Button
from kivy.uix.floatlayout import FloatLayout
from kivy.uix.image import Image
from kivy.uix.label import Label
from kivy.uix.textinput import TextInput
from kivy.uix.widget import Widget
import hashlib
import io
import os
import threading
import time
import traceback
from hearyou.audio import is_phone, vm_dur_sec, vm_fallback_wave, vm_load_wave_ts, vm_sec_dur, vm_speed_label
from hearyou.common import ACCENT, FG, FILE_DIR, FILE_IMG_EXT, FILE_PREFIX, IMG_THUMB_MAX, MUTED, VM_BAR_OFF, VM_BAR_ON, VM_PREFIX, _RESOURCE_DIR, _SCRIPT_DIR, _THUMB_PIL, _markup_unesc, clean_text, ensure_file_dir, esc, file_disp_name, file_final_path, file_find_local, file_parse, link_markup
BG = (0.0706, 0.0784, 0.0941, 1)      # #121418 фон окна
SURFACE = (0.098, 0.1098, 0.1333, 1)  # #191C22 шапка, панель ввода, drawer
CARD = (0.1216, 0.1373, 0.1686, 1)    # #1F232B карточки, строки списка чатов
FIELD = (0.1451, 0.1647, 0.2039, 1)   # #252A34 поля ввода в покое
FIELD_FOCUS = (0.1765, 0.2, 0.251, 1)  # #2D3340 поле в фокусе
ICON_BG = (0.1529, 0.1725, 0.2118, 1)  # #272C36 круглые кнопки-иконки
ACCENT_BTN = (0.4863, 0.4196, 0.9412, 1)   # #7C6BF0 primary (фиолетовый)
ACCENT_HOVER = (0.5451, 0.4863, 0.9647, 1)  # #8B7CF6 нажатие на primary
GREEN_BTN = (0.2902, 0.8706, 0.502, 1)     # #4ADE80 позвонить / ответить
RED_BTN = (0.9725, 0.4431, 0.4431, 1)      # #F87171 завершить / удалить
GRAY_BTN = (0.2275, 0.2549, 0.3137, 1)     # #3A4150 mute, второстепенные
ROW = (0.1216, 0.1373, 0.1686, 1)      # #1F232B строка списка чатов (v3.5.39: была почти невидимой (1,1,1,0.03))
ROW_ACTIVE = (0.1843, 0.2118, 0.3882, 1)   # #2F3663 выбранный чат (v3.5.40: был #23294A — темнее обычной строки, на телефоне выглядел «прозрачной» невидимой строкой)
ONLINE_DOT = (0.2902, 0.8706, 0.502, 1)    # #4ADE80 точка «в сети»
OFFLINE_DOT = (0.4196, 0.4471, 0.502, 1)   # #6B7280 точка «не в сети»
TXT = (0.9059, 0.9176, 0.9373, 1)     # #E7EAEF основной текст
TXT_MUTED = (0.5412, 0.5725, 0.6353, 1)    # #8A92A2 превью, подписи
TXT_MUTED_HEX = "#8A92A2"                   # тот же цвет для [color=...] markup
HINT_COL = (0.3529, 0.3843, 0.4471, 1)     # #5A6272 плейсхолдеры
BUBBLE_MINE = (0.4275, 0.3608, 0.9608, 1)  # #6D5CF5 фон своего пузыря
BUBBLE_THEIR = (0.149, 0.1686, 0.2118, 1)  # #262B36 фон чужого пузыря
BUBBLE_TIME_MINE = (1, 1, 1, 0.70)         # время в своём
BUBBLE_TIME_THEIR = (0.5412, 0.5725, 0.6353, 1)  # время в чужом
# v3.5.23: недоставленное сообщение (статус "f") — красный пузырь
BUBBLE_FAIL = (0.5529, 0.1686, 0.1686, 1)      # #8D2B2B фон пузыря "не дошло"
BUBBLE_TIME_FAIL = (1, 0.8549, 0.8549, 1)      # время на красном пузыре

# v3.5.1: темы оформления + выбор акцентного цвета. Тёмная палитра — исходные
# значения; светлая подобрана под ту же структуру. Применяется в App.build()
# ДО создания виджетов: константы читаются при создании каждого виджета.
THEMES = {
    "dark": {
        "BG": (0.0706, 0.0784, 0.0941, 1),
        "SURFACE": (0.098, 0.1098, 0.1333, 1),
        "CARD": (0.1216, 0.1373, 0.1686, 1),
        "FIELD": (0.1451, 0.1647, 0.2039, 1),
        "FIELD_FOCUS": (0.1765, 0.2, 0.251, 1),
        "ICON_BG": (0.1529, 0.1725, 0.2118, 1),
        "ACCENT": (0.4863, 0.4196, 0.9412, 1.0),
        "ACCENT_BTN": (0.4863, 0.4196, 0.9412, 1),
        "ACCENT_HOVER": (0.5451, 0.4863, 0.9647, 1),
        "GREEN_BTN": (0.2902, 0.8706, 0.502, 1),
        "RED_BTN": (0.9725, 0.4431, 0.4431, 1),
        "GRAY_BTN": (0.2275, 0.2549, 0.3137, 1),
        "ROW": (0.1216, 0.1373, 0.1686, 1),
        "ROW_ACTIVE": (0.1843, 0.2118, 0.3882, 1),
        "ONLINE_DOT": (0.2902, 0.8706, 0.502, 1),
        "OFFLINE_DOT": (0.4196, 0.4471, 0.502, 1),
        "TXT": (0.9059, 0.9176, 0.9373, 1),
        "TXT_MUTED": (0.5412, 0.5725, 0.6353, 1),
        "TXT_MUTED_HEX": "#8A92A2",
        "HINT_COL": (0.3529, 0.3843, 0.4471, 1),
        "BUBBLE_MINE": (0.4275, 0.3608, 0.9608, 1),
        "BUBBLE_THEIR": (0.149, 0.1686, 0.2118, 1),
        "BUBBLE_TIME_MINE": (1, 1, 1, 0.70),
        "BUBBLE_TIME_THEIR": (0.5412, 0.5725, 0.6353, 1),
        "BUBBLE_FAIL": (0.5529, 0.1686, 0.1686, 1),
        "BUBBLE_TIME_FAIL": (1, 0.8549, 0.8549, 1),
        "VM_BAR_OFF": (1, 1, 1, 0.32),
        "FG": "#e7eaef",
        "MUTED": "#8a92a2",
    },
    "light": {
        "BG": (0.949, 0.957, 0.973, 1),
        "SURFACE": (1, 1, 1, 1),
        "CARD": (1, 1, 1, 1),
        "FIELD": (0.929, 0.937, 0.957, 1),
        "FIELD_FOCUS": (0.886, 0.898, 0.925, 1),
        "ICON_BG": (0.906, 0.918, 0.945, 1),
        "ACCENT": (0.4863, 0.4196, 0.9412, 1.0),
        "ACCENT_BTN": (0.4863, 0.4196, 0.9412, 1),
        "ACCENT_HOVER": (0.5451, 0.4863, 0.9647, 1),
        "GREEN_BTN": (0.133, 0.773, 0.369, 1),
        "RED_BTN": (0.937, 0.267, 0.267, 1),
        "GRAY_BTN": (0.835, 0.855, 0.898, 1),
        "ROW": (0.929, 0.937, 0.957, 1),
        "ROW_ACTIVE": (0.878, 0.871, 0.984, 1),
        "ONLINE_DOT": (0.118, 0.639, 0.298, 1),
        "OFFLINE_DOT": (0.604, 0.631, 0.686, 1),
        "TXT": (0.102, 0.114, 0.141, 1),
        "TXT_MUTED": (0.42, 0.447, 0.502, 1),
        "TXT_MUTED_HEX": "#6B7280",
        "HINT_COL": (0.604, 0.631, 0.686, 1),
        "BUBBLE_MINE": (0.4275, 0.3608, 0.9608, 1),
        "BUBBLE_THEIR": (0.914, 0.925, 0.949, 1),
        "BUBBLE_TIME_MINE": (1, 1, 1, 0.85),
        "BUBBLE_TIME_THEIR": (0.42, 0.447, 0.502, 1),
        "BUBBLE_FAIL": (0.5529, 0.1686, 0.1686, 1),
        "BUBBLE_TIME_FAIL": (1, 0.8549, 0.8549, 1),
        "VM_BAR_OFF": (0.102, 0.114, 0.141, 0.30),
        "FG": "#1a1d24",
        "MUTED": "#6b7280",
    },
}

ACCENT_CHOICES = {
    "Фиолетовый": (0.4863, 0.4196, 0.9412),
    "Синий": (0.2314, 0.5098, 0.9647),
    "Зелёный": (0.1333, 0.7725, 0.3686),
    "Оранжевый": (0.9608, 0.6196, 0.0431),
    "Розовый": (0.9255, 0.2824, 0.6),
    "Голубой": (0.0235, 0.7137, 0.8314),
}


def _theme_vals(theme=None, accent=None):
    """v3.5.6: собрать полную палитру для темы+акцента (общий код для
    _apply_theme и живой смены темы в настройках).
    Возвращает (vals, theme, accent) с нормализованными значениями."""
    theme = theme if theme in THEMES else "dark"
    vals = dict(THEMES["dark"])
    vals.update(THEMES[theme])
    accent = accent if accent in ACCENT_CHOICES else "Фиолетовый"
    if accent != "Фиолетовый":
        rgb = ACCENT_CHOICES[accent]
        vals["ACCENT"] = (rgb[0], rgb[1], rgb[2], 1.0)
        vals["ACCENT_BTN"] = (rgb[0], rgb[1], rgb[2], 1.0)
        vals["ACCENT_HOVER"] = (min(1.0, rgb[0] + (1.0 - rgb[0]) * 0.14),
                                min(1.0, rgb[1] + (1.0 - rgb[1]) * 0.14),
                                min(1.0, rgb[2] + (1.0 - rgb[2]) * 0.14), 1.0)
        vals["BUBBLE_MINE"] = (rgb[0] * 0.88, rgb[1] * 0.88,
                               rgb[2] * 0.88, 1.0)
    return vals, theme, accent


def _apply_theme(theme=None, accent=None):
    """v3.5.1: перезаписывает константы палитры выбранной темой и акцентом.
    Вызывать ДО создания виджетов (в App.build) — константы читаются при
    создании виджетов. Возвращает применённые (theme, accent)."""
    vals, theme, accent = _theme_vals(theme, accent)
    g = globals()
    for k, v in vals.items():
        g[k] = v
    return theme, accent


def _scan_colors(obj, out, depth=0):
    """v3.5.6: собрать Color-инструкции из группы (включая вложенные
    группы). out — список пар (инструкция, текущий rgba-кортеж)."""
    if depth > 4:
        return
    try:
        kids = list(obj.children)
    except Exception:
        return
    for ins in kids:
        if hasattr(ins, "rgba"):
            try:
                out.append((ins, tuple(ins.rgba)))
            except Exception:
                pass
        elif hasattr(ins, "children"):
            _scan_colors(ins, out, depth + 1)


def _recolor_widget(w, cmap):
    """v3.5.6: перекрасить один виджет под новую палитру (живая смена
    темы). cmap — {старый rgba: новый rgba}. Обрабатываются Color-инструкции
    canvas и стандартные цветовые свойства виджетов."""
    for grp_name in ("canvas.before", "canvas", "canvas.after"):
        grp = getattr(w, grp_name, None)
        if grp is None:
            continue
        pairs = []
        try:
            _scan_colors(grp, pairs)
        except Exception:
            pairs = []
        for ins, old in pairs:
            new = cmap.get(old)
            if new is not None and new != old:
                try:
                    ins.rgba = list(new)
                except Exception:
                    pass
    for prop in ("color", "background_color", "foreground_color",
                 "cursor_color", "selection_color", "disabled_color",
                 "bar_color", "bar_inactive_color"):
        v = getattr(w, prop, None)
        if isinstance(v, (list, tuple)) and len(v) == 4:
            try:
                old = tuple(float(x) for x in v)
            except Exception:
                continue
            new = cmap.get(old)
            if new is not None and new != old:
                try:
                    setattr(w, prop, list(new))
                except Exception:
                    pass


def _recolor_tree(root, cmap):
    """v3.5.6: рекурсивно перекрасить дерево виджетов (живая смена
    темы). Безопасно к циклам и любым ошибкам отдельных виджетов."""
    if root is None:
        return
    stack = [root]
    seen = set()
    while stack:
        w = stack.pop()
        try:
            wid = id(w)
            if wid in seen:
                continue
            seen.add(wid)
        except Exception:
            pass
        try:
            _recolor_widget(w, cmap)
        except Exception:
            traceback.print_exc()
        try:
            stack.extend(w.children)
        except Exception:
            pass


# ---------------------------------------------------------------- поля/кнопки

class HintInput(TextInput):
    """TextInput со СВОЕЙ подсказкой вместо родного hint_text.

    Родной hint_text в Kivy+SDL2 на части систем (в том числе Windows)
    рисуется одним символом «?» вместо текста — подсказка просто не
    доезжает до текстуры. Обычный Label тот же текст печатает нормально,
    поэтому подсказку рисуем сами: Label-ребёнок, который виден только
    когда поле пустое и не в фокусе.
    """

    def __init__(self, **kw):
        hint = kw.pop("hint_text", "") or ""
        super(HintInput, self).__init__(**kw)
        self.hint_text = ""  # родную подсказку отключаем совсем
        self._hint_lbl = Label(text=hint, halign="left", valign="middle",
                               color=HINT_COL, font_size=self.font_size,
                               size_hint=(None, None),
                               size=(self.width, self.height))
        self.add_widget(self._hint_lbl)
        self.bind(pos=self._hint_sync, size=self._hint_sync,
                  text=self._hint_show, focus=self._hint_show,
                  font_size=self._hint_font)
        self._hint_sync()
        self._hint_show()

    def _hint_sync(self, *a):
        # padding у TextInput всегда разворачивается в 4 значения
        px, pt, pr, pb = (list(self.padding) + [0, 0, 0, 0])[:4]
        self._hint_lbl.size = (max(self.width - px - pr, dp(10)),
                               max(self.height - pt - pb, dp(10)))
        self._hint_lbl.pos = (self.x + px, self.y + pb)
        self._hint_lbl.text_size = (self._hint_lbl.width, None)

    def _hint_show(self, *a):
        self._hint_lbl.opacity = 1 if (not self.text and not self.focus) else 0

    def _hint_font(self, *a):
        self._hint_lbl.font_size = self.font_size
        self._hint_sync()


def styled_input(**kw):
    """Поле ввода со скруглённым фоном и подсветкой при фокусе."""
    kw.setdefault("multiline", False)
    kw.setdefault("font_size", dp(15))
    kw.setdefault("background_normal", "")
    kw.setdefault("background_active", "")
    kw.setdefault("background_disabled_normal", "")
    kw.setdefault("background_color", (0, 0, 0, 0))
    kw.setdefault("foreground_color", TXT)
    kw.setdefault("cursor_color", ACCENT_BTN)
    kw.setdefault("hint_text_color", HINT_COL)
    kw.setdefault("padding", [dp(14), dp(12)])
    kw.setdefault("write_tab", False)
    ti = HintInput(**kw)
    with ti.canvas.before:
        ti._bg_col = Color(*FIELD)
        ti._bg = RoundedRectangle(pos=ti.pos, size=ti.size,
                                  radius=[dp(12)] * 4)
        # v3.1.0: ВАЖНО. Текст рисуется прямоугольниками с текстурой БЕЗ своей
        # Color-инструкции (в Kivy 2.3.x foreground_color в коде отрисовки не
        # используется). Последний активный Color в canvas.before окрашивает и
        # текстуру текста: без этого Color текст умножался на цвет поля
        # (FIELD) и становился невидимым. Держим Color(foreground) последним.
        ti._fg_col = Color(*ti.foreground_color)
    ti.bind(pos=lambda i, p: setattr(i._bg, "pos", p),
            size=lambda i, s: setattr(i._bg, "size", s),
            foreground_color=lambda i, c: setattr(i._fg_col, "rgba", c))

    def _focus(i, val):
        i._bg_col.rgba = FIELD_FOCUS if val else FIELD
    ti.bind(focus=_focus)
    return ti


class RoundButton(Button):
    """Кнопка со скруглённым фоном.

    ВАЖНО: у Kivy-кнопки есть своя белая текстура-подложка, которую она
    рисует ПОВЕРХ canvas.before и красит через background_color. Поэтому
    родная background_color всегда прозрачная, а видимый цвет живёт в
    свойстве fill — иначе получается белый квадрат с невидимым текстом.
    """

    fill = ListProperty(ACCENT_BTN)

    def __init__(self, radius=12, **kw):
        kw["background_color"] = (1, 1, 1, 0)
        super(RoundButton, self).__init__(**kw)
        self.background_normal = ""
        self.background_down = ""
        self.background_disabled_normal = ""
        r = [dp(radius)] * 4
        with self.canvas.before:
            self._bg_col = Color(*self.fill)
            self._bg = RoundedRectangle(pos=self.pos, size=self.size,
                                        radius=r)
        self._hover = False
        # v2.8.1: hover-подсветка только на ПК (на телефоне мыши нет)
        try:
            if not is_phone():
                Window.bind(mouse_pos=self._on_mouse_pos)
        except Exception:
            pass
        self.bind(pos=lambda i, p: setattr(self._bg, "pos", p),
                  size=lambda i, s: setattr(self._bg, "size", s),
                  fill=self._apply_fill,
                  state=lambda i, s: self._apply_fill())

    def _on_mouse_pos(self, win, pos):
        if self.parent is None or self.disabled:
            return
        try:
            inside = self.collide_point(*self.to_widget(pos[0], pos[1],
                                                        relative=True))
        except Exception:
            return
        if inside != self._hover:
            self._hover = inside
            self._apply_fill()

    def _apply_fill(self, *a):
        c = self.fill
        if self.state == "down":
            # v2.8.0: нажатие светлеет (ACCENT_HOVER), а не темнеет
            self._bg_col.rgba = (min(1.0, c[0] * 1.12 + 0.03),
                                 min(1.0, c[1] * 1.12 + 0.03),
                                 min(1.0, c[2] * 1.12 + 0.03), c[3])
        elif getattr(self, "_hover", False) and not self.disabled:
            # v2.8.1: лёгкая подсветка при наведении мыши (ПК)
            self._bg_col.rgba = (min(1.0, c[0] * 1.06 + 0.02),
                                 min(1.0, c[1] * 1.06 + 0.02),
                                 min(1.0, c[2] * 1.06 + 0.02), c[3])
        else:
            self._bg_col.rgba = (c[0], c[1], c[2], c[3])


def _btn_text(color):
    """v3.5.30: цвет текста кнопки по яркости заливки (WCAG-люминанс):
    тёмная заливка — белый текст, светлая — тёмный (обе темы читаемы)."""
    try:
        lum = 0.2126 * color[0] + 0.7152 * color[1] + 0.0722 * color[2]
        return ((1, 1, 1, 1) if lum < 0.55
                else (0.102, 0.114, 0.141, 1))
    except Exception:
        return (1, 1, 1, 1)


def styled_button(text, color, **kw):
    kw.setdefault("color", _btn_text(color))
    kw.setdefault("bold", True)
    kw.setdefault("font_size", dp(14))
    return RoundButton(text=text, fill=color, **kw)


def icon_button(text, color=None, width=None, font=None):
    """Круглая кнопка-иконка для шапки."""
    if color is None:
        color = ICON_BG
    kw = dict(size_hint=(None, 1), width=dp(48), font_size=dp(20),
              radius=dp(15), fill=color)
    if width:
        kw["width"] = dp(width)
    if font:
        kw["font_size"] = dp(font)
    kw["color"] = _btn_text(color)  # v3.5.30: читаемый текст на любой теме
    return RoundButton(text=text, **kw)


def _set_icon_a(btn, a):
    """v3.5.22: видимость векторной иконки с запоминанием альфы (_icon_a).
    Перерисовка vector_icon (bind pos/size) восстанавливает альфу из _icon_a —
    иначе скрытая иконка «воскресала» поверх текста кнопки при любом
    изменении раскладки."""
    btn._icon_a = a
    col = getattr(btn, "_icon_col", None)
    if col is not None:
        col.a = a


_PNG_ICONS = {}


def png_icon(name):
    """v3.5.37: PNG-иконка. v3.5.39: в сборке PyInstaller читается из ресурсов,
    вшитых в exe (sys._MEIPASS); файл рядом с exe имеет приоритет и позволяет
    подменить иконку без пересборки. Возвращает CoreImage (держим ссылку, чтобы
    texture не собрал GC) или None — тогда вызывающий рисует векторный
    fallback. Результат кэшируется: файл с диска читается один раз."""
    if name in _PNG_ICONS:
        return _PNG_ICONS[name]
    img = None
    try:
        path = os.path.join(_SCRIPT_DIR, name)
        if not os.path.isfile(path):
            path = os.path.join(_RESOURCE_DIR, name)
        if os.path.isfile(path):
            img = CoreImage(path)
    except Exception:
        img = None
    _PNG_ICONS[name] = img
    return img


def vector_icon(btn, kind, color=(1, 1, 1, 1), bg=None):
    """v3.4.8: минималистичная векторная иконка на круглой кнопке.
    Рисуем капсулами/прямоугольниками: эмодзи-микрофона в шрифте Kivy нет
    (tofu), а Line в Pydroid 3 не рендерится. kind: "mic" | "file" |
    "cam" (v3.5.26 — «кружок», кольцо записи видео).
    bg — цвет заливки кнопки: им рисуются «вырезы» (строки на листе файла),
    иначе они сливаются с белым листом (v3.4.10).
    При записи голоса иконка гасится через _icon_col.a — на кнопке остаётся
    только счётчик секунд."""
    # v3.5.26: текущий вид иконки хранится на кнопке — смена лица без
    # повторного vector_icon: btn._icon_kind = "cam"; btn._icon_redraw()
    btn._icon_kind = kind

    def _draw(*a):
        # v3.5.26: вид читаем с кнопки — позволяет менять его на лету
        # (kd — отдельное имя: kind в _draw трогать нельзя, иначе
        # замыкание превращается в UnboundLocalError)
        kd = getattr(btn, "_icon_kind", kind)
        s = min(btn.width, btn.height)
        btn.canvas.after.clear()
        if s <= 0:
            return
        # v3.4.9: canvas рисует в координатах ОКНА (как и весь код файла:
        # Rectangle(pos=self.pos...)), а не в локальных — без btn.pos иконки
        # уезжали в левый нижний угол окна
        bx, by = btn.pos
        # v3.4.11: иконка меньше кнопки в 1.2 раза (u — сторона иконки)
        u = s / 1.2
        x0 = bx + (btn.width - u) / 2.0
        y0 = by + (btn.height - u) / 2.0
        with btn.canvas.after:
            btn._icon_col = Color(*color)
            # v3.5.22: не сбрасывать видимость иконки при перерисовке
            btn._icon_col.a = getattr(btn, "_icon_a", 1.0)
            if kd == "mic":
                cw = u * 0.30
                RoundedRectangle(pos=(x0 + (u - cw) / 2.0, y0 + u * 0.44),
                                 size=(cw, u * 0.42), radius=[cw / 2.0])
                Rectangle(pos=(x0 + u * 0.22, y0 + u * 0.30),
                          size=(u * 0.06, u * 0.32))
                Rectangle(pos=(x0 + u * 0.72, y0 + u * 0.30),
                          size=(u * 0.06, u * 0.32))
                Rectangle(pos=(x0 + u * 0.22, y0 + u * 0.24),
                          size=(u * 0.56, u * 0.06))
                Rectangle(pos=(x0 + u * 0.47, y0 + u * 0.14),
                          size=(u * 0.06, u * 0.10))
                Rectangle(pos=(x0 + u * 0.36, y0 + u * 0.08),
                          size=(u * 0.28, u * 0.06))
            elif kd == "file":
                RoundedRectangle(pos=(x0 + u * 0.20, y0 + u * 0.11),
                                 size=(u * 0.60, u * 0.78),
                                 radius=[u * 0.06])
                if bg is not None:
                    Color(*bg)
                Rectangle(pos=(x0 + u * 0.30, y0 + u * 0.52),
                          size=(u * 0.40, u * 0.07))
                Rectangle(pos=(x0 + u * 0.30, y0 + u * 0.36),
                          size=(u * 0.40, u * 0.07))
            elif kd == "cam":
                # v3.5.26: «кружок» — кольцо записи видео с точкой;
                # центр заливается цветом кнопки (ACCENT_BTN) — «вырез»
                RoundedRectangle(pos=(x0 + u * 0.14, y0 + u * 0.14),
                                 size=(u * 0.72, u * 0.72),
                                 radius=[u * 0.36])
                Color(*ACCENT_BTN)
                RoundedRectangle(pos=(x0 + u * 0.28, y0 + u * 0.28),
                                 size=(u * 0.44, u * 0.44),
                                 radius=[u * 0.22])
                Color(*color)
                Rectangle(pos=(x0 + u * 0.40, y0 + u * 0.40),
                          size=(u * 0.20, u * 0.20))
            elif kd == "phone":
                # v3.5.37: сначала пробуем PNG-иконку call.png рядом со
                # скриптом (в сборке — рядом с exe); нет файла — вектор
                _png = png_icon("call.png")
                if _png is not None:
                    # v3.5.38: иконка в 1.4 раза меньше отведённого квадрата,
                    # по центру кнопки
                    isz = u / 1.4
                    Color(1, 1, 1, getattr(btn, "_icon_a", 1.0))
                    Rectangle(texture=_png.texture,
                              pos=(bx + (btn.width - isz) / 2.0,
                                   by + (btn.height - isz) / 2.0),
                              size=(isz, isz))
                else:
                    # v3.5.36: трубка как в примере — диагональная «гантель»
                    # (ручка-капсула + две скруглённые чашки) под Rotate(-45°),
                    # плюс две дуги-волны у верхнего правого угла. Line в
                    # Pydroid 3 не рендерится — всё капсулами RoundedRectangle
                    PushMatrix()
                    Rotate(angle=-45,
                           origin=(x0 + u * 0.5, y0 + u * 0.5))
                    # ручка трубки (вертикальная капсула)
                    RoundedRectangle(pos=(x0 + u * 0.30, y0 + u * 0.14),
                                     size=(u * 0.16, u * 0.50),
                                     radius=[u * 0.08])
                    # чашка-наушник сверху
                    RoundedRectangle(pos=(x0 + u * 0.16, y0 + u * 0.50),
                                     size=(u * 0.44, u * 0.20),
                                     radius=[u * 0.10])
                    # чашка-микрофон снизу
                    RoundedRectangle(pos=(x0 + u * 0.16, y0 + u * 0.08),
                                     size=(u * 0.44, u * 0.20),
                                     radius=[u * 0.10])
                    # дуги-волны: короткие капсулы выше-правее чашки
                    RoundedRectangle(pos=(x0 + u * 0.60, y0 + u * 0.74),
                                     size=(u * 0.20, u * 0.08),
                                     radius=[u * 0.04])
                    RoundedRectangle(pos=(x0 + u * 0.76, y0 + u * 0.88),
                                     size=(u * 0.22, u * 0.08),
                                     radius=[u * 0.04])
                    PopMatrix()

    btn._icon_redraw = _draw
    btn.bind(pos=_draw, size=_draw)
    _draw()
    return btn


def gear_button(size=48):
    """Круглая кнопка настроек. Текст надежнее кастомных линий на Android:
    векторный рендер через Line в Pydroid 3 не отрисовывается, а «...»
    гарантированно есть в любом шрифте."""
    b = icon_button("...", width=size, font=20)
    b.size_hint_y = None
    b.height = dp(size)
    return b


# ---------------------------------------------------------------- подписи

def status_label():
    lb = Label(markup=True, halign="left", valign="middle",
               color=TXT_MUTED, font_size=dp(12), size_hint_y=None)
    lb.bind(width=lambda i, w: setattr(i, "text_size", (w, None)),
            texture_size=lambda i, ts: setattr(
                i, "height", max(ts[1], dp(14)) + dp(2)))
    return lb


def hint_label(text):
    lb = Label(markup=True, halign="center", valign="middle",
               color=TXT_MUTED, font_size=dp(13), text=text)
    lb.bind(width=lambda i, w: setattr(i, "text_size", (w, None)))
    return lb


def divider():
    """Тонкая линия-разделитель."""
    w = Widget(size_hint=(1, None), height=dp(1))
    with w.canvas:
        Color(1, 1, 1, 0.05)
        w._ln = Rectangle(pos=w.pos, size=w.size)
    w.bind(pos=lambda i, p: setattr(i._ln, "pos", p),
           size=lambda i, s: setattr(i._ln, "size", s))
    return w


# ---------------------------------------------------------------- аватары

AV_COLORS = [(0.4863, 0.4196, 0.9412, 1),   # #7C6BF0 violet (primary)
             (0.0549, 0.6471, 0.9137, 1),   # #0EA5E9 sky
             (0.9608, 0.6196, 0.0431, 1),   # #F59E0B amber
             (0.9255, 0.2824, 0.6, 1),      # #EC4899 pink
             (0.0784, 0.7216, 0.651, 1),    # #14B8A6 teal
             (0.9765, 0.451, 0.0863, 1)]    # #F97316 orange


def nick_color(nick):
    if not nick:
        return AV_COLORS[0]
    return AV_COLORS[int(md5(nick.encode("utf-8")).hexdigest(), 16) % len(AV_COLORS)]


def avatar_label(nick, d, online=None):
    """Кружок-аватар с первой буквой ника.

    online=None — без точки, True/False — точка «в сети» внизу справа.
    Позиция круга привязана к виджету (иначе Kivy рисует его в углу).
    """
    root = FloatLayout(size_hint=(None, None), size=(d, d))
    dd = max(d * 0.26, dp(11))
    with root.canvas:
        _av_col = Color(*nick_color(nick))
        circ = Ellipse(size=(d, d), pos=root.pos)
        dot = None
        if online is not None:
            Color(*(ONLINE_DOT if online else OFFLINE_DOT))
            dot = Ellipse(size=(dd, dd))
    root._av_col = _av_col  # v3.0.0: цвет можно менять извне (свой аватар)

    def _sync(i, _v=None):
        circ.pos = i.pos
        if dot is not None:
            dot.pos = (i.x + d - dd * 0.82, i.y - dd * 0.18)
    root.bind(pos=_sync, size=_sync)

    # v3.1.1: pos_hint обязателен — без него метка остаётся в (0,0) ОКНА,
    # а не внутри кружка (FloatLayout двигает детей только по pos_hint).
    lb = Label(text=(nick or "")[:1].upper(), bold=True,
               color=(1, 1, 1, 1), font_size=int(d * 0.42),
               size_hint=(1, 1), pos_hint={"x": 0, "y": 0})
    root.add_widget(lb)
    return root


def photo_avatar(core, d, online=None):
    """v3.1.0: круглая фото-аватарка из CoreImage (+ точка online как в avatar_label).
    v3.5.56: если CoreImage — анимированный GIF (anim_available), кадры крутятся:
    подписываемся на on_texture (ядро Kivy само тикает кадры по anim_delay) и
    подменяем текстуру эллипса."""
    root = FloatLayout(size_hint=(None, None), size=(d, d))
    tex = getattr(core, "texture", None)
    dd = max(d * 0.26, dp(11))
    with root.canvas:
        _av_col = Color(*AV_COLORS[0])
        if tex is not None:
            circ = Ellipse(texture=tex, size=(d, d), pos=root.pos)
        else:
            circ = Ellipse(size=(d, d), pos=root.pos)
    if tex is not None and getattr(core, "anim_available", False):
        try:
            core.anim_delay = 0.08

            def _on_av_tex(_c, *a):
                circ.texture = _c.texture
            core.bind(on_texture=_on_av_tex)
        except Exception:
            pass
        dot = None
        if online is not None:
            Color(*(ONLINE_DOT if online else OFFLINE_DOT))
            dot = Ellipse(size=(dd, dd))
    root._av_col = _av_col

    def _sync(i, _v=None):
        circ.pos = i.pos
        if dot is not None:
            dot.pos = (i.x + d - dd * 0.82, i.y - dd * 0.18)
    root.bind(pos=_sync, size=_sync)
    return root


class AnimatedAvatar(EventDispatcher):
    """v3.5.66: анимированный GIF-аватар БЕЗ системного декодера (SDL_image).
    Pillow декодирует кадры в RGBA-байты, каждый кадр — Texture.blit_buffer,
    прокрутка кадров — Clock. Это заменяет CoreImage(AVATAR_GIF_PATH), который
    декодировал GIF нативно и при применении, и на КАЖДОМ запуске на старте —
    единственный оставшийся нативный декодер на пути аватарки.
    Интерфейс совместим с photo_avatar: .texture, .anim_available, .bind,
    присваивание .anim_delay (игнорируется, темп берётся из GIF)."""
    texture = ObjectProperty(None)
    anim_available = True

    def __init__(self, path, max_frames=16):
        super(AnimatedAvatar, self).__init__()
        import io as _io
        from kivy.clock import Clock
        from kivy.graphics.texture import Texture
        import PIL.Image as _PImage
        im = _PImage.open(path)
        im.load()
        try:
            n = int(getattr(im, "n_frames", 1))
        except Exception:
            n = 1
        n = max(1, min(n, max_frames))
        frames = []
        durs = []
        for i in range(n):
            try:
                im.seek(i)
            except EOFError:
                break
            fr = im.convert("RGBA")
            tex = Texture.create(size=fr.size)
            tex.blit_buffer(fr.tobytes(), colorfmt="rgba", bufferfmt="ubyte")
            frames.append(tex)
            try:
                durs.append(int(im.info.get("duration") or 100))
            except Exception:
                durs.append(100)
        if not frames:
            raise RuntimeError("GIF без кадров")
        self._frames = frames
        self._i = 0
        self.texture = frames[0]
        dur = sum(durs) / float(len(durs)) / 1000.0
        dur = max(0.05, min(dur, 0.5))
        self._ev = Clock.schedule_interval(self._tick, dur)

    def _tick(self, dt):
        self._i = (self._i + 1) % len(self._frames)
        self.texture = self._frames[self._i]

    def stop(self):
        try:
            self._ev.cancel()
        except Exception:
            pass

    def anim_delay(self, *_a):
        # совместимость с CoreImage: темп задаётся GIF-файлом
        pass


ON_ANDROID = False   # v3.5.67: True внутри APK (переопределяется ниже)
try:
    from kivy.utils import platform as _KY_PLATFORM
    ON_ANDROID = (_KY_PLATFORM == "android")
except Exception:
    _KY_PLATFORM = ""


def avatar_read_bytes(path, log=None):
    """v3.5.74: чтение файла в память (вынесено из avatar_convert_android).
    python open — ПЕРВЫЙ и основной: в рабочей на телефоне v3.5.38 файл
    читался по прямому пути, и если он читается — pyjnius вообще не
    вызывается. Фолбэки java FileInputStream / MediaStore — только если
    open не смог (scoped storage)."""
    def _l(m):
        if log:
            try:
                log(m)
            except Exception:
                pass
    from hearyou.audio import _jni
    autoclass, _ja = _jni()
    raw = None
    try:
        with open(str(path), "rb") as f:
            raw = f.read()
        _l("чтение: python open — ок, %d байт" % len(raw))
    except Exception as _e:
        _l("чтение: python open упал: " + repr(_e)[:100])
    if not raw:
        try:
            FileInputStream = autoclass("java.io.FileInputStream")
            fis = FileInputStream(str(path))
            try:
                bos = ByteArrayOutputStream()
                _buf = None
                try:
                    if _ja is not None:
                        _buf = _ja("b")(65536)
                except Exception:
                    _buf = None
                if _buf is None:
                    _Refl = autoclass("java.lang.reflect.Array")
                    _ByteCls = autoclass("java.lang.Byte").TYPE
                    _buf = _Refl.newInstance(_ByteCls, 65536)
                while True:
                    n = int(fis.read(_buf))
                    if n <= 0:
                        break
                    bos.write(_buf, 0, n)
                raw = bytes(bos.toByteArray())
            finally:
                try:
                    fis.close()
                except Exception:
                    pass
            _l("чтение: java FileInputStream — ок, %d байт" % len(raw))
        except Exception as _e:
            _l("чтение: java FileInputStream упал: " + repr(_e)[:100])
    if not raw:
        # последний путь — MediaStore по точному _data (прав на путь не требует)
        try:
            act = autoclass("org.kivy.android.PythonActivity").mActivity
            cr = act.getContentResolver()
            Uri = autoclass("android.net.Uri")
            u = Uri.parse("content://media/external/images/media")
            cur = cr.query(u, ["_id"], "_data=?", [str(path)], None)
            if cur is not None:
                got_id = None
                if cur.moveToFirst():
                    got_id = cur.getLong(cur.getColumnIndex("_id"))
                cur.close()
                if got_id is not None:
                    ContentUris = autoclass("android.content.ContentUris")
                    uri2 = ContentUris.withAppendedId(u, got_id)
                    ins = cr.openInputStream(uri2)
                    try:
                        bos = ByteArrayOutputStream()
                        _buf = None
                        try:
                            if _ja is not None:
                                _buf = _ja("b")(65536)
                        except Exception:
                            _buf = None
                        if _buf is None:
                            _Refl = autoclass("java.lang.reflect.Array")
                            _ByteCls = autoclass("java.lang.Byte").TYPE
                            _buf = _Refl.newInstance(_ByteCls, 65536)
                        while True:
                            n = int(ins.read(_buf))
                            if n <= 0:
                                break
                            bos.write(_buf, 0, n)
                        raw = bytes(bos.toByteArray())
                    finally:
                        try:
                            ins.close()
                        except Exception:
                            pass
            _l("чтение: MediaStore — %s"
               % ("ок, %d байт" % len(raw) if raw else "не нашёл"))
        except Exception as _e:
            _l("чтение: MediaStore упал: " + repr(_e)[:100])
    if not raw or len(raw) < 16:
        raise RuntimeError("фото не читается ни одним способом (%s)"
                           % str(path)[-60:])
    return raw


def avatar_convert_android(path, size=256, quality=85, log=None):
    """v3.5.67: конвертация фото на телефоне РОДНЫМ Java-декодером
    (BitmapFactory), ПОЛНОСТЬЮ БЕЗ Pillow. Сборка Pillow в APK стабильно
    валила процесс нативно на телефоне владельца: мгновенная смерть сразу
    после выбора любого фото/GIF, без логов и трейсбеков, ава не записывалась
    (v3.5.56-v3.5.66). На ПК Pillow работает — там он и остался.
    BitmapFactory.decodeByteArray + inSampleSize декодирует СРАЗУ уменьшенно
    (аналог draft() у PIL, RAM — десятки КБ; v3.5.69: файл сначала читается в
    память тремя фолбэками — python open / java FileInputStream / MediaStore, т.к. на
    Android 10+ прямой путь к чужому файлу читать нельзя), поворот по EXIF, центр-кроп,
    ресайз, JPEG. GIF декодируется в ПЕРВЫЙ кадр (анимация аватарки на
    телефоне отключена — она тоже жила на PIL). Тот же Java-путь, что у
    кружочков (audio.py), которые на телефоне работают. Возвращает bytes."""
    def _l(m):
        if log:
            try:
                log(m)
            except Exception:
                pass
    from hearyou.audio import _jni
    autoclass, _ja = _jni()
    _l("java: pyjnius ок")
    BitmapFactory = autoclass("android.graphics.BitmapFactory")
    Bitmap = autoclass("android.graphics.Bitmap")
    Matrix = autoclass("android.graphics.Matrix")
    ByteArrayOutputStream = autoclass("java.io.ByteArrayOutputStream")
    # v3.5.70: вложенные классы НЕЛЬЗЯ брать через точку (BitmapFactory.Options) —
    # pyjnius на сборке p4a не резолвит их как атрибуты (ловили AttributeError
    # «BitmapFactory has no attribute …» на телефоне). Только явный autoclass с $.
    BmOptions = autoclass("android.graphics.BitmapFactory$Options")
    CompressFormat = autoclass("android.graphics.Bitmap$CompressFormat")
    # v3.5.69: НАЙДЕНА ПРИЧИНА «ничего не происходит» в v3.5.68. На Android 10+
    # (scoped storage) чтение ЧУЖОГО файла по прямому пути /storage/emulated/0/*
    # запрещено: decodeFile молча возвращает null, ошибка глоталась выше, и
    # выглядело это как «нажал Выбрать — и тишина». Читаем файл В ПАМЯТЬ тремя
    # способами по очереди, декодируем уже из памяти (decodeByteArray).
    # v3.5.74: чтение вынесено в avatar_read_bytes (python open первым)
    raw = avatar_read_bytes(path, log=log)
    # поворот из EXIF — тоже из памяти (InputStream-конструктор, API 24+)
    rot = 0
    try:
        ExifInterface = autoclass("android.media.ExifInterface")
        ByteArrayInputStream = autoclass("java.io.ByteArrayInputStream")
        eis = ExifInterface(ByteArrayInputStream(raw))
        ori = eis.getAttributeInt(ExifInterface.TAG_ORIENTATION, 1)
        rot = {3: 180, 6: 90, 8: 270}.get(int(ori), 0)
    except Exception:
        rot = 0
    _l("java: exif-поворот %d" % rot)
    # габариты бесплатно (без декодирования)
    opts = BmOptions()
    opts.inJustDecodeBounds = True
    BitmapFactory.decodeByteArray(raw, 0, len(raw), opts)
    w = int(opts.outWidth or 0)
    h = int(opts.outHeight or 0)
    if w <= 0 or h <= 0:
        raise RuntimeError("декодер не понял файл (%d байт, %s)"
                           % (len(raw), str(path)[-40:]))
    sample = 1
    while max(w, h) // sample > size * 2:
        sample *= 2
    _l("java: %dx%d, sample=%d" % (w, h, sample))
    opts2 = BmOptions()
    opts2.inSampleSize = sample
    bm = BitmapFactory.decodeByteArray(raw, 0, len(raw), opts2)
    if bm is None:
        raise RuntimeError("декодер вернул пусто")
    try:
        bw = int(bm.getWidth())
        bh = int(bm.getHeight())
        if rot:
            m = Matrix()
            m.postRotate(rot)
            rb = Bitmap.createBitmap(bm, 0, 0, bw, bh, m, True)
            if rb is not None:
                bm = rb
                bw = int(bm.getWidth())
                bh = int(bm.getHeight())
        side = min(bw, bh)
        sq = Bitmap.createBitmap(bm, (bw - side) // 2, (bh - side) // 2,
                                 side, side)
        out = Bitmap.createScaledBitmap(sq, size, size, True)
        bos = ByteArrayOutputStream()
        out.compress(CompressFormat.JPEG, quality, bos)
        data = bytes(bos.toByteArray())
        if not data:
            raise RuntimeError("пустой JPEG")
        _l("java: JPEG готов, %d байт" % len(data))
        return data
    finally:
        try:
            bm.recycle()
        except Exception:
            pass


def avatar_texture_java(data, size=256, log=None):
    """v3.5.71: текстура JPEG на Android ЦЕЛИКОМ java-декодером + GL-текстура,
    БЕЗ SDL_image (нативный декодер внутри CoreImage) и БЕЗ Pillow. На устройстве
    владельца оба C-декодера стабильно роняли процесс: вылет при «Выбрать»
    (v3.5.70 — упало именно в CoreImage сразу после починки Options) и вылет-по-
    кругу на старте (тот же CoreImage в _load_my_avatar). Путь: BitmapFactory
    (bounds → inSampleSize → decode) → центр-кроп + resize на java →
    copyPixelsToBuffer → Texture.create+blit_buffer. GL-текстуры из уже
    декодированных пикселей на Android работают (кружки/камера в audio.py)."""
    def _l(m):
        if log:
            try:
                log(m)
            except Exception:
                pass
    from hearyou.audio import _jni
    autoclass, _ja = _jni()
    BitmapFactory = autoclass("android.graphics.BitmapFactory")
    BmOptions = autoclass("android.graphics.BitmapFactory$Options")
    Bitmap = autoclass("android.graphics.Bitmap")
    _l("tex-java: pyjnius ок, %d байт" % len(data))
    opts = BmOptions()
    opts.inJustDecodeBounds = True
    BitmapFactory.decodeByteArray(data, 0, len(data), opts)
    w = int(opts.outWidth or 0)
    h = int(opts.outHeight or 0)
    if w <= 0 or h <= 0:
        raise RuntimeError("java-декодер не понял файл (%d байт)" % len(data))
    sample = 1
    while max(w, h) // sample > size * 2:
        sample *= 2
    _l("tex-java: %dx%d, sample=%d" % (w, h, sample))
    opts2 = BmOptions()
    opts2.inSampleSize = sample
    bm = BitmapFactory.decodeByteArray(data, 0, len(data), opts2)
    if bm is None:
        raise RuntimeError("java-декодер вернул пусто")
    try:
        bw = int(bm.getWidth())
        bh = int(bm.getHeight())
        side = min(bw, bh)
        sq = Bitmap.createBitmap(bm, (bw - side) // 2, (bh - side) // 2,
                                 side, side)
        out = Bitmap.createScaledBitmap(sq, size, size, True)
        # v3.5.82: ГЛАВНАЯ ПРИЧИНА вылета при «Выбрать» и вылета-по-кругу.
        # copyPixelsToBuffer(ByteBuffer.allocate(n)) — нативная смерть процесса:
        # allocate() даёт HEAP-буфер, а Android >= O (API 26) обязывает передавать
        # только DIRECT-буферы (isDirect()); на части прошивок это SIGSEGV/abort
        # внутри libandroid_runtime — try/except такое НЕ ловит. Отсюда и
        # «нажал Выбрать — вылет», и мгновенный вылет после перезахода: тот же
        # вызов живёт на пути старта (_load_my_avatar -> avatar_texture_java).
        # Пиксели забираем getPixel() построчно — только boxing/unboxing,
        # никаких JNI-буферов вообще. Строка целиком в byte[] через jarray
        # (тот же механизм, что у рабочих аудиобуферов audio._JavaBytes).
        n = size * size * 4
        pixels = b""
        try:
            _autocls, _ja = _jni()
            rowbuf = _ja("b")(size * 4) if _ja is not None else None
        except Exception:
            rowbuf = None
        ow = int(out.getWidth())
        oh = int(out.getHeight())
        if rowbuf is not None and ow <= size and oh <= size:
            for y in range(oh):
                for x in range(ow):
                    c = int(out.getPixel(x, y)) & 0xFFFFFFFF
                    o = x * 4
                    rowbuf[o] = (c >> 16) & 0xFF       # R
                    rowbuf[o + 1] = (c >> 8) & 0xFF    # G
                    rowbuf[o + 2] = c & 0xFF           # B
                    rowbuf[o + 3] = (c >> 24) & 0xFF   # A
                pixels += bytes(rowbuf[:ow * 4])
            _l("tex-java: пиксели getPixel-строками, %d байт" % len(pixels))
        else:
            # совсем без jarray — крошечный fallback: getPixel прямо в bytearray
            buf = bytearray(n)
            i = 0
            for y in range(oh):
                for x in range(ow):
                    c = int(out.getPixel(x, y)) & 0xFFFFFFFF
                    buf[i] = (c >> 16) & 0xFF
                    buf[i + 1] = (c >> 8) & 0xFF
                    buf[i + 2] = c & 0xFF
                    buf[i + 3] = (c >> 24) & 0xFF
                    i += 4
            pixels = bytes(buf)
            _l("tex-java: пиксели getPixel bytearray, %d байт" % len(pixels))
        if len(pixels) < n:
            pixels = pixels + b"\x00" * (n - len(pixels))
        from kivy.graphics.texture import Texture
        tex = Texture.create(size=(size, size))
        tex.blit_buffer(pixels[:n], colorfmt="rgba", bufferfmt="ubyte")
        _l("tex-java: текстура готова")
        class _StaticAv(object):
            anim_available = False
            def bind(self, *a, **k):
                pass
        sh = _StaticAv()
        sh.texture = tex
        return sh
    finally:
        try:
            bm.recycle()
        except Exception:
            pass


def avatar_texture_from_jpeg(data, log=None):
    """v3.5.65: текстура из JPEG-байтов МИМО системного декодера (SDL_image).
    v3.5.71: на Android — java+GL (avatar_texture_java).
    v3.5.76: на Android ПЕРВЫМ — java (BitmapFactory+GL, как у видеокружков):
    на устройстве владельца оба C-декодера (PIL и SDL_image/CoreImage) роняют
    процесс нативно (v3.5.71), а PIL к тому же декодирует PNG/скриншоты в
    полном разрешении — draft не работает — отсюда «зависает и вылетает» на
    «Выбрать» в 3.5.74-3.5.75. CoreImage на Android больше не вызывается нигде.
    v3.5.77: PIL-запасной убран полностью — на устройстве владельца PIL роняет процесс
    нативно, а нативный краш try/except не ловит: запасной декодер, который сам
    умеет убивать приложение, — не запасной. На Android остаётся ровно один
    декодер — java (BitmapFactory+GL).
    На ПК — как было: PIL → RGBA → Texture."""
    import io as _io
    if ON_ANDROID:
        try:
            return avatar_texture_java(data, log=log)
        except Exception as _e:
            # v3.5.77: запасных декодеров нет — PIL на устройстве владельца
            # роняет процесс нативно, try/except это не ловит.
            if log:
                try:
                    log("tex: java упал (%r) — без запасных декодеров" % (_e,))
                except Exception:
                    pass
            raise RuntimeError("текстура аватарки не создалась (java)")
    from kivy.graphics.texture import Texture
    import PIL.Image as _PImage
    im = _PImage.open(_io.BytesIO(data))
    im.load()
    im = im.convert("RGBA")
    tex = Texture.create(size=im.size)
    tex.blit_buffer(im.tobytes(), colorfmt="rgba", bufferfmt="ubyte")
    class _StaticAv(object):
        anim_available = False
        def bind(self, *a, **k):
            pass
    sh = _StaticAv()
    sh.texture = tex
    return sh


def _avatar_square_jpeg(path, size=256, quality=85, log=None):
    """v3.1.0: квадратный JPEG для аватара (центр-кроп). Без PIL — сырой файл.
    v3.5.59: Image.draft() — JPEG декодируется СРАЗУ в уменьшенном масштабе.
    Раньше фото с камеры (12–108 Мп) целиком ложилось в RAM (сотни МБ), Android
    убивал приложение по памяти — «выбрал фото в проводнике и выкинуло». На ПК
    памяти много, поэтому там работало. Плюс предохранитель по габаритам
    (читается из заголовка, бесплатно) и разворот по EXIF."""
    try:
        import PIL.Image as PILImage
    except Exception:
        PILImage = None
    # v3.5.62: отметки на каждом нативном шаге — если процесс убьёт внутри
    # libjpeg, по журналу будет видно, на каком именно вызове
    def _l(m):
        if log:
            try:
                log(m)
            except Exception:
                pass
    if PILImage is not None:
        _l("конвертация: открываю файл")
        im = PILImage.open(path)
        try:
            w0, h0 = im.size
        except Exception:
            w0 = h0 = 0
        if w0 * h0 > 48000000:   # > 48 Мп — даже не декодируем
            try:
                im.close()
            except Exception:
                pass
            raise RuntimeError("фото слишком большое (%dx%d) — выбери поменьше"
                               % (w0, h0))
        _l("конвертация: размер %dx%d, формат %s" % (w0, h0, im.format))
        # draft() выбирает родной масштаб декодера JPEG (1/2..1/8) так, чтобы
        # результат был не меньше цели — RAM падает в десятки раз
        try:
            im.draft("RGB", (size * 2, size * 2))
        except Exception:
            pass
        _l("конвертация: draft готов")
        try:
            from PIL import ImageOps
            im = ImageOps.exif_transpose(im)   # фото с камеры бывает повёрнутым
        except Exception:
            pass
        im = im.convert("RGB")
        _l("конвертация: декодирована, %dx%d" % im.size)
        w, h = im.size
        side = min(w, h)
        im = im.crop(((w - side) // 2, (h - side) // 2,
                      (w + side) // 2, (h + side) // 2)).resize((size, size))
        _l("конвертация: кроп+ресайз готовы")
        buf = io.BytesIO()
        im.save(buf, format="JPEG", quality=quality)
        _l("конвертация: JPEG собран")
        try:
            im.close()
        except Exception:
            pass
        return buf.getvalue()
    if not str(path).lower().endswith((".jpg", ".jpeg")):
        raise RuntimeError("для этого формата нужен Pillow")
    with open(path, "rb") as f:
        return f.read()


AVATAR_GIF_MAX = 110000   # v3.5.56: my_prof_payload режет av >120 КБ — держим запас


def _avatar_gif(path, size=256, log=None):
    """v3.5.56: анимированный квадратный GIF для аватара.
    Центр-кроп каждого кадра, количество кадров ограничено; размер гоним вниз
    (256 -> 96 px, меньше кадров), пока не влезем в лимит синхронизации профиля.
    Возвращает bytes GIF (Pillow обязателен)."""
    import PIL.Image as PILImage
    try:
        from PIL import ImageSequence
    except Exception:
        ImageSequence = None
    def _l(m):
        if log:
            try:
                log(m)
            except Exception:
                pass
    _l("конвертация: открываю GIF")
    im = PILImage.open(path)
    # v3.5.59: габарит кадра из заголовка — гигантские GIF не декодируем вовсе
    try:
        fw0, fh0 = im.size
    except Exception:
        fw0 = fh0 = 0
    _l("конвертация: кадр %dx%d" % (fw0, fh0))
    if fw0 * fh0 > 16000000:   # кадр больше ~16 Мп
        try:
            im.close()
        except Exception:
            pass
        raise RuntimeError("GIF слишком большой (%dx%d)" % (fw0, fh0))
    frames = []
    if ImageSequence is not None:
        for fr in ImageSequence.Iterator(im):
            frames.append(fr.convert("RGB"))
            _l("конвертация: кадр %d раскручен" % len(frames))
            if len(frames) >= 32:
                break
    else:
        # без ImageSequence — seek по индексам кадров
        i = 0
        while True:
            try:
                im.seek(i)
            except EOFError:
                break
            frames.append(im.convert("RGB"))
            i += 1
            if i >= 32:
                break
    if not frames:
        raise RuntimeError("пустой GIF")
    # длительность кадров из исходника (мс), по умолчанию 100
    try:
        dur = int(im.info.get("duration") or 100)
    except Exception:
        dur = 100
    dur = max(20, min(dur, 500))
    for _sz, _maxf in ((256, 32), (192, 24), (144, 16), (112, 12), (96, 8)):
        out = []
        for fr in frames[:_maxf]:
            fw, fh = fr.size
            s2 = min(fw, fh)
            out.append(fr.crop(((fw - s2) // 2, (fh - s2) // 2,
                                (fw + s2) // 2, (fh + s2) // 2))
                       .resize((_sz, _sz)))
        buf = io.BytesIO()
        out[0].save(buf, format="GIF", save_all=True,
                    append_images=out[1:], loop=0, duration=dur,
                    optimize=True)
        if buf.tell() <= AVATAR_GIF_MAX or _sz == 96:
            return buf.getvalue()
    raise RuntimeError("GIF не влезает в лимит")


def card_bg(w, radius=(14,), color=None):
    """Скруглённая тёмная подложка под карточку."""
    if color is None:
        color = CARD
    with w.canvas.before:
        Color(*color)
        w._bg_rect = RoundedRectangle(pos=w.pos, size=w.size,
                                      radius=[dp(r) for r in radius])
    w.bind(pos=lambda i, p: setattr(i._bg_rect, "pos", p),
           size=lambda i, s: setattr(i._bg_rect, "size", s))


# ---------------------------------------------------------------- затемнение

class Scrim(Widget):
    """Полупрозрачная заглушка на весь экран; тап по ней вызывает cb."""

    def __init__(self, cb=None, **kw):
        super(Scrim, self).__init__(**kw)
        self.cb = cb
        with self.canvas:
            Color(0, 0, 0, 0.55)
            self._rect = Rectangle(pos=self.pos, size=self.size)
        self.bind(pos=lambda i, p: setattr(i._rect, "pos", p),
                  size=lambda i, s: setattr(i._rect, "size", s))

    def on_touch_down(self, touch):
        # v3.1.3: прокрутка колеса мыши в Kivy приходит как touch
        # (is_mouse_scrolling, button=scrollup/scrolldown) — раньше она
        # закрывала модальные окна («Настройки», «Установить фото»).
        if getattr(touch, "is_mouse_scrolling", False):
            return False
        if self.cb and self.collide_point(*touch.pos):
            self.cb()
            return True
        return super(Scrim, self).on_touch_down(touch)


# ---------------------------------------------------------------- пузыри


def _soft_break(s, limit):
    """v3.1.8: разбить длинные неразрывные куски (URL, "ааааа...") пробелами.
    Kivy НЕ переносит "слово", которое шире строки, — текст вылезает за
    пузырь. Рубим такие куски вручную на куски <= limit символов."""
    out = []
    for tok in s.split(" "):
        while len(tok) > limit:
            out.append(tok[:limit])
            tok = tok[limit:]
        out.append(tok)
    return " ".join(out)


# --------------------------------- v3.2.4: передача файлов


def img_pil():
    if _THUMB_PIL[0] is None:
        try:
            from PIL import Image as PILImage
            _THUMB_PIL[0] = PILImage
        except Exception:
            _THUMB_PIL[0] = False
    return _THUMB_PIL[0] or None


def img_thumb_path(p):
    try:
        st = os.stat(p)
        name = hashlib.sha256(("%s|%d|%d" % (p, st.st_size,
                                             int(st.st_mtime)))
                              .encode("utf-8")).hexdigest()[:24]
        # v3.5.49: ensure_file_dir() — FILE_DIR может переключиться на общее
        # хранилище после старта, миниатюры должны лежать там же, где файлы.
        return os.path.join(ensure_file_dir(), ".thumbs", name + ".jpg")
    except Exception:
        return None


def img_thumb_make(p):
    """Готовит миниатюру (PIL); путь или None (нет PIL/не получилось)."""
    tp = img_thumb_path(p)
    if tp is None:
        return None
    try:
        if os.path.isfile(tp) and os.path.getsize(tp) > 0:
            return tp
    except Exception:
        pass
    PILImage = img_pil()
    if PILImage is None:
        return None
    try:
        os.makedirs(os.path.dirname(tp), exist_ok=True)
        im = PILImage.open(p)
        try:
            if im.mode not in ("RGB", "L"):
                im = im.convert("RGB")
            im.thumbnail((IMG_THUMB_MAX, IMG_THUMB_MAX))
            tmp = tp + ".tmp"
            im.save(tmp, "JPEG", quality=72)
            os.replace(tmp, tp)
        finally:
            try:
                im.close()
            except Exception:
                pass
        return tp
    except Exception:
        traceback.print_exc()
        return None


# v3.5.13: LRU-кэш текстур миниатюр по (путь, mtime) — как у волн ГС (v3.4.5).
# Лента перестраивается на каждое входящее сообщение, а Loader.image(nocache=True)
# каждый раз декодировал миниатюру заново и плодил текстуры (утечка VRAM на
# Android). Кэш маленький (48 записей), ключ включает mtime — пересозданная
# миниатюра даст новую текстуру. Вытесненная из кэша текстура не умирает, пока
# её держит виджет: из словаря уходит только наша ссылка. Зовётся только из
# UI-потока (rebuild-путь и Clock.schedule_once), поэтому без замка.
_THUMB_TEX = {}
_THUMB_TEX_MAX = 48


def img_thumb_texture(tp):
    """Текстура миниатюры из кэша; None — нет/не удалось (первый промах)."""
    try:
        k = (tp, os.path.getmtime(tp))
    except OSError:
        return None
    t = _THUMB_TEX.get(k)
    if t is not None:
        del _THUMB_TEX[k]
        _THUMB_TEX[k] = t
        return t
    try:
        t = CoreImage(tp, nocache=True).texture
    except Exception:
        return None
    if len(_THUMB_TEX) >= _THUMB_TEX_MAX:
        _THUMB_TEX.pop(next(iter(_THUMB_TEX)), None)
    _THUMB_TEX[k] = t
    return t


class BubbleRow(BoxLayout):
    """Строка сообщения: пузырь с текстом и временем.

    Пузырь растёт до 72% ширины окна, потом текст переносится.
    Хвостик пузыря зависит от стороны (моё/чужое).
    """

    def __init__(self, text, mine, ts=0.0, grouped=False, st="", mid="",
                 **kw):
        # v3.2.2: отступы не зависят от платформы: в группе 0 (зазор даёт
        # spacing ленты 2dp), у одиночного 4dp сверху и снизу (итог ~10dp)
        super(BubbleRow, self).__init__(
            orientation="vertical", size_hint_y=None,
            padding=[dp(10), 0 if grouped else dp(4)], **kw)
        self.mine = mine
        self.voice_ts = (float(ts)
                         if ts and str(text or "").startswith(VM_PREFIX)
                         else None)
        # v3.2.4: строка-файл (маркер '[Ф] имя · размер')
        self.file_ts = (float(ts)
                        if ts and str(text or "").startswith(FILE_PREFIX)
                        else None)
        self.file_name, self.file_size_str = \
            (file_parse(text or "") if self.file_ts is not None
             else ("", ""))
        # v3.5.30: колбэки ссылки/копирования/ответа + текст для ответа
        self._link_open_cb = None
        self._ctx_menu_cb = None
        self._reply_cb = None
        self._lp_ev = None
        self._sw_ev = None
        self._sw_touch = None
        self._raw = clean_text(text or "")
        if self.voice_ts is not None:
            self._reply_text = "Голосовое сообщение"
        elif self.file_ts is not None:
            self._reply_text = self.file_name or "Файл"
        else:
            self._reply_text = self._raw
        # v3.5.31: «Скопировать всё» — только у текстовых сообщений
        self._copy_text = (self._raw if (self.voice_ts is None
                                         and self.file_ts is None) else "")
        self._file_cb = None
        self._fl_status = None
        self._fl_btn = None
        self._fl_fill = None
        self._fl_fill_col = None
        self._fl_pbw = None
        body = esc(clean_text(text or ""))
        when = ""
        if ts:
            try:
                when = time.strftime("%H:%M", time.localtime(ts))
            except Exception:
                when = ""

        bg = BUBBLE_MINE if mine else BUBBLE_THEIR
        fg = (1, 1, 1, 1) if mine else TXT
        tc = BUBBLE_TIME_MINE if mine else BUBBLE_TIME_THEIR
        self._bg = bg            # v3.5.23: исходный цвет фона пузыря
        self._tc = tc            # v3.5.23: исходный цвет метки времени
        radius = ([dp(18), dp(18), dp(18), dp(5)] if mine
                  else [dp(18), dp(18), dp(5), dp(18)])

        self._body = body
        # v3.1.8: длинные неразрывные куски рубятся один раз (см. _fit)
        self._broken = False
        self._vm_bars = []
        self._vm_btn = None
        self._vm_speed = 1.0
        self._vm_speed_btn = None
        self._vm_wave = None
        self._vm_ev = None
        # v3.5.25: сохраняемый прогресс ГС (пауза/возобновление) и счётчик времени
        self._vm_last_pos = 0.0
        # v3.5.53: флаг «worker уже доложил pos>0» — защита тика визуала от
        # самоотмены в первые ~100 мс после старта (см. _vm_update)
        self._vm_seen_play = False
        self._vm_dur_lb = None
        self._vm_dur_txt = ""
        self._vm_dur_total = 0.0
        if self.voice_ts is not None or self.file_ts is not None:
            self._lb = None
        else:
            self._lb = Label(text=link_markup(body), markup=True, color=fg,
                             halign="left", valign="middle", font_size=dp(15),
                             size_hint=(None, None), size=(dp(30), dp(20)))
            self._lb.bind(texture_size=self._fit,
                          on_ref_press=self._link_tap,      # v3.5.30: ссылки
                          on_touch_down=self._txt_press,    # v3.5.30: копир.
                          on_touch_move=self._txt_cancel,
                          on_touch_up=self._txt_cancel)

        self._tl = Label(text=when, markup=True,
                         color=tc, font_size=dp(10),
                         halign="right", valign="middle",
                         size_hint=(1, None), height=dp(14))
        self._tl.bind(width=lambda i, w: setattr(i, "text_size", (w, None)))
        # v3.4.0: галочки доставки/прочтения у своих (в строке времени)
        self.mid = mid
        self._tick_st = st or ""
        self._when = when
        self._apply_tick()

        if self.voice_ts is not None:
            # v2.7.1: ГС в стиле Telegram — play/pause + волна + длительность
            bw = min(max(Window.width * 0.72 - dp(40), dp(210)), dp(290))
            self.bubble = BoxLayout(orientation="vertical",
                                    size_hint=(None, None),
                                    size=(bw, dp(54)),
                                    padding=[dp(10), dp(6)], spacing=dp(2))
            with self.bubble.canvas.before:
                self._bcol = Color(*bg)
                self._rect = RoundedRectangle(pos=self.bubble.pos,
                                              size=self.bubble.size,
                                              radius=radius)
            rect = self._rect
            self.bubble.bind(pos=lambda i, p: setattr(rect, "pos", p),
                             size=lambda i, s: setattr(rect, "size", s))
            vrow = BoxLayout(orientation="horizontal", spacing=dp(8))
            self._vm_btn = RoundButton(
                # v3.1.6: "\u25b6" отсутствует в шрифте Kivy (tofu) — ASCII ">"
                text=">", font_size=dp(16), color=(1, 1, 1, 1),
                fill=(1, 1, 1, 0.20), size_hint=(None, 1), width=dp(34),
                radius=dp(11))
            self._vm_btn.bind(on_release=self._vm_toggle)
            vrow.add_widget(self._vm_btn)
            wf = BoxLayout(orientation="horizontal", spacing=dp(2))
            heights = (vm_load_wave_ts(self.voice_ts)
                       or vm_fallback_wave(self.voice_ts))
            for h in heights:
                b = Widget(size_hint=(1, 1))
                b.size_hint_y = max(0.14, float(h))
                with b.canvas.before:
                    col = Color(*VM_BAR_OFF)
                    r = RoundedRectangle(pos=b.pos, size=b.size,
                                         radius=[dp(1)])
                b.bind(pos=lambda i, p, rr=r: setattr(rr, "pos", p),
                       size=lambda i, s, rr=r: setattr(rr, "size", s))
                wf.add_widget(b)
                self._vm_bars.append(col)
            vrow.add_widget(wf)
            self._vm_wave = wf
            self._vm_speed_btn = RoundButton(
                text="1x", font_size=dp(9), color=fg,
                fill=(1, 1, 1, 0.14), size_hint=(None, 1), width=dp(34),
                radius=dp(10))
            self._vm_speed_btn.bind(on_release=self._vm_speed_cycle)
            vrow.add_widget(self._vm_speed_btn)
            dur = ""
            try:
                dur = str(text or "").split()[-1]
            except Exception:
                dur = ""
            self._vm_dur_txt = dur
            self._vm_dur_total = vm_dur_sec(dur)
            self._vm_dur_lb = Label(text=dur, color=fg, bold=True,
                                    font_size=dp(11), size_hint=(None, 1),
                                    width=dp(36), halign="right",
                                    valign="middle")
            vrow.add_widget(self._vm_dur_lb)
            self.bubble.add_widget(vrow)
            self.bubble.add_widget(self._tl)
        elif self.file_ts is not None:
            # Файл: плитка расширения + имя + размер/прогресс + кнопка.
            # Длинные имена режутся посередине, чтобы пузырь не ломался.
            # Ширина строго фиксирована; на узких экранах не шире 72% окна.
            bw = min(dp(300), Window.width * 0.72)
            self.bubble = BoxLayout(orientation="vertical",
                                    size_hint=(None, None),
                                    size=(bw, dp(76)),
                                    padding=[dp(10), dp(8)], spacing=dp(5))
            with self.bubble.canvas.before:
                self._bcol = Color(*bg)
                self._rect = RoundedRectangle(pos=self.bubble.pos,
                                              size=self.bubble.size,
                                              radius=radius)
            rect = self._rect
            self.bubble.bind(pos=lambda i, p: setattr(rect, "pos", p),
                             size=lambda i, s: setattr(rect, "size", s))
            top = BoxLayout(orientation="horizontal", spacing=dp(8))
            _ext = (os.path.splitext(self.file_name or "")[1][1:].upper()[:4]
                    or "ФАЙЛ")
            icon = BoxLayout(size_hint=(None, 1), width=dp(40))
            with icon.canvas.before:
                Color(*ACCENT)
                _ir = RoundedRectangle(pos=icon.pos, size=icon.size,
                                       radius=[dp(9)])
            icon.bind(pos=lambda i, p: setattr(_ir, "pos", p),
                      size=lambda i, s: setattr(_ir, "size", s))
            icon.add_widget(Label(text=_ext, color=(1, 1, 1, 1), bold=True,
                                  font_size=dp(9)))
            top.add_widget(icon)
            self._fl_icon = icon
            self._fl_top = top
            self._img_done = False
            mid = BoxLayout(orientation="vertical", spacing=dp(2))
            nlb = Label(text=esc(file_disp_name(self.file_name)),
                        markup=True, color=fg, bold=True, font_size=dp(13),
                        halign="left", valign="middle", shorten=True,
                        size_hint=(1, None), height=dp(18))
            nlb.bind(width=lambda i, w: setattr(i, "text_size", (w, None)))
            mid.add_widget(nlb)
            self._fl_status = Label(text="", markup=True, color=tc,
                                    font_size=dp(11), halign="left",
                                    valign="middle", shorten=True,
                                    size_hint=(1, 1))
            self._fl_status.bind(width=lambda i, w: setattr(
                i, "text_size", (w, None)))
            mid.add_widget(self._fl_status)
            top.add_widget(mid)
            self._fl_btn = styled_button("Открыть", ACCENT_BTN,
                                         size_hint=(None, 1), width=dp(84),
                                         font_size=dp(12))
            self._fl_btn.bind(on_release=self._file_tap)
            top.add_widget(self._fl_btn)
            self.bubble.add_widget(top)
            pb = Widget(size_hint=(1, None), height=dp(4))
            with pb.canvas.before:
                Color(*FIELD)
                self._fl_track = Rectangle(pos=pb.pos, size=pb.size)
                self._fl_fill_col = Color(*ACCENT_HOVER)
                self._fl_fill = Rectangle(pos=pb.pos, size=(0, dp(4)))

            def _pbpos(i, p):
                self._fl_track.pos = p
                self._fl_fill.pos = p

            def _pbsz(i, s):
                self._fl_track.size = s
                self._fl_fill.size = (min(s[0], self._fl_fill.size[0]), s[1])
            pb.bind(pos=_pbpos, size=_pbsz)
            self._fl_pbw = pb
            self.bubble.add_widget(pb)
            self.bubble.add_widget(self._tl)
            self.set_file_state("idle", 0.0)
            # v3.5.26: превью/фото-карточку ставим, когда пузырь уже
            # собран (иначе карточку не вставить в нужное место)
            self._maybe_img_preview()
        else:
            self.bubble = BoxLayout(orientation="vertical",
                                    size_hint=(None, None),
                                    size=(dp(60), dp(50)),
                                    padding=[dp(12), dp(6)])
            with self.bubble.canvas.before:
                self._bcol = Color(*bg)
                self._rect = RoundedRectangle(pos=self.bubble.pos,
                                              size=self.bubble.size,
                                              radius=radius)
            rect = self._rect
            self.bubble.bind(pos=lambda i, p: setattr(rect, "pos", p),
                             size=lambda i, s: setattr(rect, "size", s))
            self.bubble.add_widget(self._lb)
            self.bubble.add_widget(self._tl)

        # v3.5.23: применяем цвет фона под текущий статус (у недоставленного
        # сообщения — статуса "f" — пузырь красный)
        self._apply_tick()

        row = BoxLayout(size_hint_y=None, height=self.bubble.height)
        if mine:
            row.add_widget(Widget())
        row.add_widget(self.bubble)
        if not mine:
            row.add_widget(Widget())
        self.add_widget(row)
        self.bubble.bind(size=lambda i, s: setattr(row, "height", s[1]))
        # v3.1.7: высота строки-контейнера следует за пузырём (GridLayout берёт
        # height у size_hint_y=None-детей; раньше оставался дефолт 100 — дырки)
        row.bind(height=lambda i, h: setattr(
            self, "height", h + self.padding[1] + self.padding[3]))
        # v3.2.3: БАГФИКС наезжания строк на ГС-пузыри. bind выше срабатывает
        # только при ИЗМЕНЕНИИ row.height, но у ГС-пузыря размер фиксированный
        # (54dp) и после создания не меняется — BubbleRow оставалась с дефолтной
        # высотой 100dp вместо ~108, и следующая строка наезжала на пузырь
        # (зазоры исчезали, ГС-блоки слипались). Текстовые пузыри работали,
        # потому что _fit меняет размер пузыря и bind срабатывал.
        self.height = row.height + self.padding[1] + self.padding[3]
        self.bind(width=self._rewrap)

    # ---------------- v3.2.4: файловая строка

    def _file_tap(self, i):
        if self._file_cb is not None and self.file_ts is not None:
            self._file_cb(self.file_ts, self.mine)

    def set_file_state(self, state, pct):
        """Обновить статус/прогресс файла. state: wait/tx/sent/rx/done/
        reject/cancel/fail/idle."""
        mine = self.mine
        sz = self.file_size_str or ""
        frac = None
        btn_mode = None      # v3.5.33: None -> по умолчанию (Отмена/Открыть)
        if state == "wait":
            txt, col, frac, act = (sz, TXT_MUTED, 0.0, True)
        elif state in ("tx", "sent"):
            _p = "Отправка %d%%" % int(round(pct))
            txt, col, frac, act = (_p + (" · " + sz if sz else ""),
                                   ACCENT_HOVER,
                                   max(0.0, min(100.0, pct)) / 100.0, True)
        elif state == "rx":
            _p = "Загрузка %d%%" % int(round(pct))
            txt, col, frac, act = (_p + (" · " + sz if sz else ""),
                                   ACCENT_HOVER,
                                   max(0.0, min(100.0, pct)) / 100.0, True)
        elif state == "done":
            txt, col, frac, act = (sz, TXT_MUTED, None, False)
            self._maybe_img_preview()
        elif state == "reject":
            txt, col, act = "Отклонено", RED_BTN, False
        elif state == "cancel":
            txt, col, act = "Отменено", RED_BTN, False
            if mine:
                btn_mode = "retry"
        elif state == "fail":
            txt, col, act = "Сбой связи", RED_BTN, False
            if mine:
                btn_mode = "retry"
        elif state == "bad":
            txt, col, act = "Файл повреждён", RED_BTN, False
        else:  # idle — после перезапуска смотрим на диск
            if mine:
                txt, col, frac, act = sz, TXT_MUTED, None, False
            else:
                # v3.5.52: ищем файл в ОБОИХ хранилищах (общее Download/HearYou/files и
                # приватное) — раньше после перезапуска FILE_DIR ещё указывала в приватную
                # папку и файл помечался «Не получен», хотя он лежал в Загрузках.
                p = file_find_local(self.file_ts, self.file_name)
                if p:
                    txt, col, frac, act = (sz, TXT_MUTED, None, False)
                else:
                    txt, col, frac, act = ("Не получен", RED_BTN, None, False)
        st = self._fl_status
        if st is not None:
            st.text = txt
            st.color = col
        btn = self._fl_btn
        if btn_mode is None:
            btn_mode = "cancel" if act else "open"
        if btn is not None:
            if btn_mode == "cancel":
                btn.text = "Отмена"
                btn.fill = RED_BTN
            elif btn_mode == "retry":
                btn.text = "Повторить"
                btn.fill = ACCENT_BTN
            else:
                btn.text = "Открыть"
                btn.fill = ACCENT_BTN
        # Полоса прогресса видна только во время передачи; в конечных
        # состояниях она скрывается полностью.
        pb = self._fl_pbw
        if pb is not None:
            pb.height = dp(4) if frac is not None else 0
        fill = self._fl_fill
        if fill is not None:
            if frac is not None:
                pbw = self._fl_pbw.width if self._fl_pbw is not None else 0
                fill.size = (max(0.0, pbw * frac), dp(4))
            else:
                fill.size = (0, dp(4))
            if self._fl_fill_col is not None:
                self._fl_fill_col.rgba = col

    # подгон ширины текста под texture_size
    def _apply_tick(self):
        when = getattr(self, "_when", "")
        st = getattr(self, "_tick_st", "")
        # v3.5.23: красный пузырь недоставленного сообщения. Цвет фона живёт
        # в self._bcol (инструкция Color из canvas.before); "_bcol is None"
        # значит, что _apply_tick() вызван до создания пузыря — цвет применит
        # повторный вызов в конце __init__.
        bc = getattr(self, "_bcol", None)
        if bc is not None:
            fail = self.mine and st == "f"
            bc.rgba = BUBBLE_FAIL if fail else self._bg
            if self._tl is not None:
                self._tl.color = BUBBLE_TIME_FAIL if fail else self._tc
        if not self.mine or self._tl is None:
            return
        # v3.4.2: галочки доставки/прочтения убраны по просьбе — остался
        # только служебный статус очереди (… не отправлено, ! не удалось)
        pre = {"p": "\u2026 ", "f": "! "}.get(st, "")
        self._tl.text = pre + when

    def set_tick(self, st):
        """v3.4.0: обновить галочку (p/…/d/r/f)."""
        self._tick_st = st
        self._apply_tick()

    def _fit(self, i, ts):
        if self.voice_ts is not None or self.file_ts is not None:
            return
        # v2.9.0: ориентируемся на реальную ширину колонки чата, не окна
        base = self.width if self.width > dp(150) else Window.width
        frac = 0.8 if Window.width > Window.height else 0.72
        maxw = max(base * frac - dp(24), dp(60))
        # v3.1.8: первый вызов _fit идёт с text_size=(None, None) — ts[0] это
        # натуральная ширина строки. Если она больше лимита, рубим длинные
        # неразрывные куски пробелами (Kivy сам их не переносит).
        if (not self._broken and self._body
                and i.text_size[0] is None and ts[0] > maxw):
            avg = max(ts[0] / max(len(self._body), 1), 1.0)
            self._broken = True
            # v3.5.30: после мягкого переноса ссылки снова в ref-разметке
            self._lb.text = link_markup(_soft_break(
                self._body, max(int(maxw / avg), 6)))
            return  # texture_size пересчитается — _fit вызовется снова
        w = min(max(ts[0], dp(30)), maxw)
        # v3.1.7: перенос строк — задаём text_size; texture_size пересчитается
        # и _fit вызовется снова уже с перенесённой высотой
        i.text_size = (w, None)
        i.size = (w, max(ts[1], dp(18)))
        # v3.1.7: пузырь растёт под текст (раньше стоял жёстко 60×50 и текст
        # обрезался). padding пузыря [dp(12), dp(6)] + строка времени dp(14).
        self.bubble.size = (w + dp(24), i.height + dp(12) + dp(14))

    # при изменении ширины окна — пересчитать перенос строк
    def _rewrap(self, *a):
        if self.voice_ts is not None or self._lb is None:
            return
        self._lb.text_size = (None, None)

    def _maybe_img_preview(self):
        """v3.3.0: превью картинки в файловом пузыре (когда файл уже на диске).

        v3.4.5: грузим миниатюру (PIL, кэш в ~/hearyou_files/.thumbs), а не
        фото в полном разрешении; нет PIL/не получилось — как раньше.
        v3.5.27: бейдж расширения (40dp) больше не показывает мини-фото —
        картинка живёт в большой фото-карточке, бейдж снова чистый текст.
        """
        try:
            if getattr(self, "_img_done", True):
                return
            icon = getattr(self, "_fl_icon", None)
            if icon is None:
                return
            name = self.file_name or ""
            if os.path.splitext(name)[1].lower() not in FILE_IMG_EXT:
                return
            # v3.5.52: превью тоже ищем в обоих хранилищах
            p = file_find_local(self.file_ts, name)
            if not p:
                return
            # v3.5.27: мини-фото больше НЕ вставляем в бейдж расширения
            # (40dp) — там остаётся только текст «JPG»; фото показывает
            # большая фото-карточка под строкой файла (v3.5.26).
            tp = img_thumb_path(p)
            if tp is not None and not os.path.isfile(tp) \
                    and img_pil() is not None:
                # миниатюры нет — готовим в фоне; _img_thumb_apply подменит
                # источник фото-карточки на дешёвую миниатюру
                threading.Thread(target=self._img_thumb_async, args=(p,),
                                 daemon=True, name="hy-thumb").start()
            # v3.5.26: большая фото-карточка в пузыре + фуллскрин по тапу
            self._img_photo_card(p)
            self._img_done = True
        except Exception:
            traceback.print_exc()

    def _img_photo_card(self, p):
        """v3.5.26: фото-карточка в файловом пузыре (изображения): под
        строкой «иконка/имя/Открыть» показываем само фото (170dp); тап —
        фуллскрин приложения. Источник — миниатюра из кэша, иначе файл."""
        try:
            if getattr(self, "_img_photo", None) is not None:
                return
            from kivy.uix.image import Image as KvImage
            tp = img_thumb_path(p)
            src = p
            if tp is not None and os.path.isfile(tp):
                src = tp
            elif str(p).lower().endswith(".gif"):
                # v3.5.28: GIF в KvImage не отдаём (белый экран) — ждём
                # миниатюру из фонового потока
                src = ""
            ph = KvImage(size_hint=(1, None), height=dp(170),
                         fit_mode="contain", nocache=True, source=src)
            ph.bind(on_touch_down=self._img_photo_touch)
            self._img_photo = ph
            self._img_photo_src = src
            self._img_photo_full = p   # v3.5.27: фуллскрин — всегда оригинал
            ch = self.bubble.children
            topw = getattr(self, "_fl_top", None)
            idx = ch.index(topw) if topw in ch else len(ch)
            self.bubble.add_widget(ph, idx)
            self.bubble.height += dp(175)
        except Exception:
            traceback.print_exc()

    def _img_photo_touch(self, w, touch):
        """Тап по фото-карточке — фуллскрин (колбэк ставит App)."""
        if not w.collide_point(*touch.pos):
            return False
        cb = getattr(self, "_img_full_cb", None)
        # v3.5.27: на фуллскрин всегда оригинал файла (GIF анимируется),
        # а не подменённая миниатюра
        src = (getattr(self, "_img_photo_full", None)
               or getattr(self, "_img_photo_src", None))
        if cb is not None and src:
            cb(src)
            return True
        return False

    def _img_thumb_async(self, p):
        tp = img_thumb_make(p)
        if tp is None and str(p).lower().endswith(".gif"):
            return  # v3.5.28: миниатюра не вышла — GIF источником не ставим
        tp = tp or p
        try:
            from kivy.clock import Clock
            Clock.schedule_once(
                lambda *a: self._img_thumb_apply(tp), 0)
        except Exception:
            pass

    def _img_thumb_apply(self, tp):
        # v3.5.27: миниатюра готова — подменяем источник фото-карточки
        # (полное фото в KvImage -> дешёвая миниатюра из кэша .thumbs);
        # для тапа сохранён оригинал в _img_photo_full
        try:
            if str(tp).lower().endswith(".gif"):
                return  # v3.5.28: GIF в KvImage не ставим (белый экран)
            ph = getattr(self, "_img_photo", None)
            if ph is None or getattr(self, "_img_photo_src", "") == tp:
                return
            self._img_photo_src = tp
            tex = img_thumb_texture(tp)
            if tex is not None:
                ph.texture = tex
            else:
                ph.source = tp
                try:
                    ph.reload()
                except Exception:
                    pass
        except Exception:
            traceback.print_exc()

    # ---------------- v3.5.30: ссылки, копирование текста, свайп-ответ

    def _link_tap(self, w, ref):
        cb = getattr(self, "_link_open_cb", None)
        if cb is not None:
            cb(_markup_unesc(ref))

    def _txt_press(self, w, touch):
        # зажатие по тексту — через 0.55 с контекст-меню (ПКМ ловит пузырь)
        if getattr(touch, "button", "left") == "right":
            return False
        if (self._raw and w.collide_point(*touch.pos)
                and getattr(touch, "time_end", -1) < 0):
            ev = getattr(self, "_lp_ev", None)
            if ev is not None:
                ev.cancel()
            self._lp_ev = Clock.schedule_once(self._lp_fire, 0.55)
        return False

    def _txt_cancel(self, w, touch):
        ev = getattr(self, "_lp_ev", None)
        if ev is not None:
            ev.cancel()
            self._lp_ev = None
        return False

    def _lp_fire(self, dt):
        self._lp_ev = None
        self._menu_open()

    def _menu_open(self, *a):
        # v3.5.31: контекст-меню сообщения (зажатие/ПКМ): ответить/скопировать
        cb = getattr(self, "_ctx_menu_cb", None)
        if cb is not None:
            cb(self._reply_text, self._copy_text)

    def _swipe_start(self, touch):
        """Свайп влево по пузырю — ответ на сообщение: пузырь едет за
        пальцем (до dp(70)), порог dp(56)."""
        ev = getattr(self, "_sw_ev", None)
        if ev is not None:
            return
        self._sw_touch = touch
        self._sw_x = touch.x
        self._sw_y = touch.y
        self._sw_bx = self.bubble.x
        self._sw_done = False
        self._sw_ev = Clock.schedule_interval(self._sw_poll, 1 / 30.0)

    def _sw_stop(self):
        ev = getattr(self, "_sw_ev", None)
        if ev is not None:
            ev.cancel()
        self._sw_ev = None
        self._sw_touch = None
        try:
            self.bubble.x = self._sw_bx
        except Exception:
            pass

    def _sw_poll(self, dt):
        touch = getattr(self, "_sw_touch", None)
        if touch is None:
            self._sw_stop()
            return
        # отпускание: time_end выставляет провайдер при fingerup/mouseup
        if getattr(touch, "time_end", -1) >= 0:
            self._sw_stop()
            return
        dx = touch.x - self._sw_x
        dy = touch.y - self._sw_y
        if abs(dx) > dp(12):
            ev = getattr(self, "_lp_ev", None)   # свайп — не зажатие
            if ev is not None:
                ev.cancel()
                self._lp_ev = None
        if dy > dp(12) and abs(dy) > abs(dx):
            # вертикальный скролл ленты побеждает
            self._sw_stop()
            return
        if dx < 0:
            self.bubble.x = self._sw_bx + max(dx, -dp(70))
        if dx <= -dp(56) and not self._sw_done:
            self._sw_done = True
            self._sw_stop()
            cb = getattr(self, "_reply_cb", None)
            if cb is not None and self._reply_text:
                cb(self._reply_text)

    def on_touch_down(self, touch):
        # v3.5.31: ПКМ по пузырю — сразу контекст-меню (ответить/скопировать)
        if (getattr(touch, "button", "left") == "right"
                and self.bubble.collide_point(touch.x - self.bubble.x,
                                              touch.y - self.bubble.y)):
            Clock.schedule_once(self._menu_open, 0)
            return True
        # v3.5.30: свайп влево по пузырю — ответ (все виды сообщений)
        if self.bubble.collide_point(touch.x - self.bubble.x,
                                     touch.y - self.bubble.y):
            self._swipe_start(touch)
        # v2.7.1: тап по пузырю ГС — play/pause (кнопка обрабатывает себя)
        if (self.voice_ts is not None
                and self.bubble.collide_point(*touch.pos)):
            if (self._vm_btn is not None
                    and self._vm_btn.collide_point(*touch.pos)):
                return super(BubbleRow, self).on_touch_down(touch)
            if (self._vm_speed_btn is not None
                    and self._vm_speed_btn.collide_point(*touch.pos)):
                return super(BubbleRow, self).on_touch_down(touch)
            if (self._vm_wave is not None
                    and self._vm_wave.collide_point(*touch.pos)):
                self._vm_seek(touch)
                return True
            self._vm_toggle()
            return True
        return super(BubbleRow, self).on_touch_down(touch)

    def _vm_toggle(self, *a):
        try:
            app = App.get_running_app()
            if app is None:
                return
            pl = getattr(app, "_vm_play", None)
            if pl is not None and pl.get("ts") == self.voice_ts:
                app.stop_voice_play()
                self._vm_update()
                return
            if app.play_voice_msg(
                    self.voice_ts,
                    speed=getattr(self, "_vm_speed", 1.0),
                    pos=float(getattr(self, "_vm_last_pos", 0.0) or 0.0)):
                self._vm_ensure_tick()
                self._vm_update()
        except Exception as e:
            # v3.1.7: молчаливый проглот ошибок скрывал причину «ГС не играет»
            try:
                app.set_conn("ГС: " + repr(e)[:80], "bad")
            except Exception:
                pass

    def _vm_seek(self, touch):
        """v3.2.7: перемотка ГС — тап по волне в нужную позицию."""
        try:
            app = App.get_running_app()
            if app is None or self._vm_wave is None:
                return
            ww = float(self._vm_wave.width)
            frac = 0.0 if ww <= 0 else (touch.x - self._vm_wave.x) / ww
            frac = max(0.0, min(1.0, frac))
            self._vm_last_pos = frac      # v3.5.25: позиция перемотки запоминается
            pl = getattr(app, "_vm_play", None)
            if pl is not None and pl.get("ts") == self.voice_ts:
                st = pl["st"]
                st["seek"] = frac
                st["pos"] = frac
            elif app.play_voice_msg(self.voice_ts, speed=self._vm_speed,
                                    pos=frac):
                self._vm_ensure_tick()
            self._vm_update()
        except Exception:
            pass

    def _vm_speed_cycle(self, *a):
        """v3.2.7: цикл скорости ГС 1x -> 1.5x -> 2x -> 1x."""
        cur = float(getattr(self, "_vm_speed", 1.0) or 1.0)
        nxt = {1.0: 1.5, 1.5: 2.0}.get(cur, 1.0)
        self._vm_speed = nxt
        if self._vm_speed_btn is not None:
            self._vm_speed_btn.text = vm_speed_label(nxt)
        try:
            app = App.get_running_app()
            pl = getattr(app, "_vm_play", None) if app else None
            if pl is not None and pl.get("ts") == self.voice_ts:
                pos = float(pl["st"].get("pos") or 0.0)
                app.stop_voice_play()
                if app.play_voice_msg(self.voice_ts, speed=nxt, pos=pos):
                    self._vm_ensure_tick()
                    self._vm_update()
        except Exception:
            pass

    def _vm_ensure_tick(self):
        if self._vm_ev is None:
            self._vm_ev = Clock.schedule_interval(self._vm_update, 0.08)

    def _vm_update(self, dt=None):
        """v3.5.25: заливка волны и счётчик времени по прогрессу app._vm_play.
        Прогресс сохраняется на паузе: повторный тап продолжает с того же
        места, заливка и секунды не сбрасываются. Доиграло до конца — сброс
        в начало (как в ТГ). Играет другое ГС — наш прогресс сбрасывается."""
        pos = 0.0
        playing = False
        other = False
        pl = None
        try:
            app = App.get_running_app()
            pl = getattr(app, "_vm_play", None) if app else None
            if pl is not None and pl.get("ts") == self.voice_ts:
                pos = float(pl["st"].get("pos") or 0.0)
                playing = 0.0 < pos < 1.0
                if pos >= 0.999:
                    self._vm_last_pos = 0.0   # доиграло до конца — сброс
            else:
                other = pl is not None        # играет другое ГС
        except Exception:
            playing = False
        if playing:
            self._vm_last_pos = pos
            self._vm_seen_play = True   # v3.5.53: увидели первый pos>0 у worker'а
        elif other:
            self._vm_last_pos = 0.0
        use = pos if playing else self._vm_last_pos
        if self._vm_btn is not None:
            self._vm_btn.text = "||" if playing else ">"
        if self._vm_speed_btn is not None:
            self._vm_speed_btn.text = vm_speed_label(
                float(getattr(self, "_vm_speed", 1.0) or 1.0))
        if self._vm_dur_lb is not None:
            tot = float(getattr(self, "_vm_dur_total", 0.0) or 0.0)
            if tot > 0.0 and (playing or use > 0.001):
                self._vm_dur_lb.text = vm_sec_dur(use * tot)
            else:
                self._vm_dur_lb.text = getattr(self, "_vm_dur_txt", "")
        k = int(round(use * len(self._vm_bars))) if use > 0 else 0
        for i, col in enumerate(self._vm_bars):
            col.rgba = VM_BAR_ON if i < k else VM_BAR_OFF
        if not playing and self._vm_ev is not None:
            # v3.5.53: тик больше не убивает сам себя сразу после старта.
            # Раньше: worker обновляет st["pos"] только ПОСЛЕ первого
            # блокирующего write (~100 мс ПК / буфер AudioTrack на Android),
            # а первый же синхронный _vm_update() из _vm_toggle видел
            # pos==0.0 -> playing=False -> cancel -> интервал умирал до
            # первого тика, и визуал ГС никогда не двигался (звук при этом
            # играл). Теперь отменяем тик только когда наше ГС точно
            # закончилось/остановлено (уже видели pos>0), играет другое ГС
            # или плеера нет вовсе; пока worker ещё не доложил pos>0 —
            # тик живёт и ждёт.
            if other or pl is None or self._vm_seen_play:
                self._vm_ev.cancel()
                self._vm_ev = None
            self._vm_seen_play = False
