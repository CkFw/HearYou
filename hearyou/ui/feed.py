# -*- coding: utf-8 -*-
# HEARYOU — лента чата: пузыри, заголовок с аватаром, кнопка отправки,
# красивые пустые состояния.


from kivy.clock import Clock
from kivy.metrics import dp
from kivy.uix.anchorlayout import AnchorLayout
from kivy.uix.boxlayout import BoxLayout
from kivy.uix.button import Button
import time
import traceback
from hearyou.audio import is_phone
from hearyou.common import ACCENT_BTN, FG, HIST_PAGE, _row_ts, esc, file_fid
from hearyou.design import BubbleRow, GRAY_BTN, _btn_text, avatar_label, hint_label, photo_avatar
class ChatViewMixin:
    # ---------------------------------------------------------------- пусто
    def _empty_state(self, text):
        box = BoxLayout(orientation="vertical", size_hint_y=None,
                        height=dp(210), spacing=dp(14), padding=[0, dp(30)])
        box.is_stub = True
        top = AnchorLayout(size_hint=(1, None), height=dp(80))
        top.add_widget(avatar_label("HY", dp(76)))
        box.add_widget(top)
        lb = hint_label(text)
        # v3.1.1: подпись занимает остаток высоты и центрируется
        lb.size_hint_y = 1
        lb.bind(size=lambda i, s: setattr(i, "text_size", s))
        box.add_widget(lb)
        return box

    def _date_divider(self, ts):
        txt = ""
        try:
            lt = time.localtime(ts)
            now = time.localtime()
            yd = time.localtime(time.mktime(now) - 86400.0)
            if (lt.tm_year, lt.tm_yday) == (now.tm_year, now.tm_yday):
                txt = "Сегодня"
            elif (lt.tm_year, lt.tm_yday) == (yd.tm_year, yd.tm_yday):
                txt = "Вчера"
            else:
                txt = time.strftime("%d.%m.%Y", lt)
        except Exception:
            txt = ""
        lbl = hint_label(txt)
        lbl.size_hint_y = None
        lbl.height = dp(26)
        return lbl

    def rebuild_messages(self):
        # v3.5.16: коалесинг — несколько триггеров за один кадр (удаление/
        # переименование/слияние чата + события пиров) дают одну пересборку
        # ленты вместо каскада. «Показать ещё» и открытие чата передают
        # позицию через _hist_anchor_ts/_hist_limit, которые читаются внутри
        # самой пересборки, поэтому отложенный вызов безопасен.
        if getattr(self, "_rb_pending", False):
            return
        self._rb_pending = True
        Clock.schedule_once(lambda dt: self._rebuild_messages_now(), 0)

    def _rebuild_messages_now(self):
        self._rb_pending = False
        # v3.5.88: обои следуют за активным чатом (защита от повтора внутри —
        # повторный вызов с тем же файлом ничего не перезагружает)
        try:
            self._apply_wallpaper()
        except Exception:
            traceback.print_exc()
        grid = self.log_grid
        grid.clear_widgets()
        self._file_rows = {}
        self._tick_rows = {}
        self._last_day = None
        sess = self.backend.sessions.get(self.active_key) \
            if self.active_key else None
        if sess is None:
            # v2.9.1: текст по платформе (бургера больше нет)
            grid.add_widget(self._empty_state(
                ("Выбери чат слева или создай новый\n"
                 "кнопкой «+ Новый чат»") if not is_phone()
                else "Выбери чат в списке или создай новый\nкнопкой «+»"))
            return
        sess.ensure_loaded()
        if not sess.messages:
            self._last_day = None
            grid.add_widget(self._empty_state(
                "Здесь пока тихо — напиши первым"))
            return
        # v3.4.5: виртуализация ленты — строим только последние HIST_PAGE
        # пузырей (500 BubbleRow = тысячи виджетов и лаги на телефоне);
        # «Показать ещё» достраивает старые порциями по 200.
        rows_all = sorted(sess.messages, key=_row_ts)
        limit = max(1, int(getattr(self, "_hist_limit", HIST_PAGE)
                           or HIST_PAGE))
        older = len(rows_all) - limit
        rows = rows_all[-limit:] if older > 0 else rows_all
        anchor_ts = getattr(self, "_hist_anchor_ts", None)
        self._hist_anchor_ts = None
        anchor_widget = None
        prev_day = None
        prev_mine = None
        if older > 0:
            more = Button(text="Показать ещё (%d)" % min(older, 200),
                          size_hint=(1, None), height=dp(36),
                          font_size=dp(13), background_normal="",
                          background_color=GRAY_BTN,
                          color=_btn_text(GRAY_BTN))   # v3.5.30: тема
            more.bind(on_release=self._hist_more)
            grid.add_widget(more)
        # v3.1.9: лента всегда хронологическая (старые версии могли оставить
        # беспорядок в истории после склейки сессий)
        for row in rows:
            text, mine, _system, ts = (row + [0.0])[:4]
            st = str(row[4]) if len(row) > 4 else ""
            mid = str(row[5]) if len(row) > 5 else ""
            day = None
            if ts:
                try:
                    _lt = time.localtime(ts)
                    day = (_lt.tm_year, _lt.tm_yday)
                except Exception:
                    day = None
            if day is not None and day != prev_day:
                grid.add_widget(self._date_divider(ts))
                prev_day = day
                prev_mine = None
            grouped = (prev_mine == mine and not _system)
            w = BubbleRow(text, mine, ts, grouped=grouped, st=st, mid=mid)
            # v3.5.30: ссылки/копирование/свайп-ответ — во всех пузырях
            w._link_open_cb = self._open_msg_link
            w._ctx_menu_cb = self._msg_context_menu
            w._reply_cb = self._start_reply
            if w.file_ts is not None:
                self._file_rows[ts] = w
                w._file_cb = self.file_btn_tap
                w._img_full_cb = self._img_open_full
                self._sync_file_row(w, ts)
            grid.add_widget(w)
            if w.mine and mid:
                self._tick_rows[mid] = w
            if anchor_ts is not None and ts == anchor_ts \
                    and anchor_widget is None:
                anchor_widget = w
            prev_mine = None if _system else mine
        self._last_day = prev_day
        if anchor_widget is not None:
            Clock.schedule_once(
                lambda dt, wgt=anchor_widget:
                    self.log_grid.parent.scroll_to(wgt, dp(32)), 0.05)
        else:
            Clock.schedule_once(self._scroll_bottom, 0.05)

    def _hist_more(self, *a):
        """v3.4.5: «Показать ещё» — достроить ленту старыми сообщениями."""
        try:
            sess = self.backend.sessions.get(self.active_key) \
                if self.active_key else None
            if sess is None:
                return
            old_limit = max(1, int(getattr(self, "_hist_limit", HIST_PAGE)))
            rows_all = sorted(sess.messages, key=_row_ts)
            self._hist_anchor_ts = None
            if old_limit < len(rows_all):
                try:
                    self._hist_anchor_ts = _row_ts(rows_all[-old_limit])
                except Exception:
                    self._hist_anchor_ts = None
            self._hist_limit = old_limit + 200
            self.rebuild_messages()
        except Exception:
            traceback.print_exc()

    def add_bubble_now(self, key, text, mine, ts):
        if self.active_key != key:
            return
        grid = self.log_grid
        # убрать заглушку «нет сообщений»
        if len(grid.children) == 1 and getattr(grid.children[0],
                                               "is_stub", False):
            grid.clear_widgets()
        grouped = False
        sess = self.backend.sessions.get(self.active_key) \
            if self.active_key else None
        if sess is not None and len(sess.messages) >= 2:
            prev = sess.messages[-2]
            try:
                grouped = (bool(prev[1]) == bool(mine) and not prev[2])
            except Exception:
                grouped = False
        # v3.3.0: разделитель дня при инкрементальном добавлении
        try:
            _lt = time.localtime(ts)
            day = (_lt.tm_year, _lt.tm_yday)
            if getattr(self, "_last_day", None) != day:
                grid.add_widget(self._date_divider(ts))
                self._last_day = day
        except Exception:
            pass
        row = (sess.messages[-1]
               if sess is not None and sess.messages else None)
        st = str(row[4]) if row is not None and len(row) > 4 else ""
        mid = str(row[5]) if row is not None and len(row) > 5 else ""
        w = BubbleRow(text, mine, ts, grouped=grouped, st=st, mid=mid)
        # v3.5.30: ссылки/копирование/свайп-ответ — во всех пузырях
        w._link_open_cb = self._open_msg_link
        w._ctx_menu_cb = self._msg_context_menu
        w._reply_cb = self._start_reply
        if w.file_ts is not None:
            self._file_rows[ts] = w
            w._file_cb = self.file_btn_tap
            w._img_full_cb = self._img_open_full
            self._sync_file_row(w, ts)
        grid.add_widget(w)
        if w.mine and mid:
            if not hasattr(self, "_tick_rows"):
                self._tick_rows = {}
            self._tick_rows[mid] = w
        # v3.5.8: лента всегда едет к новому сообщению (чип «новые» убрали)
        Clock.schedule_once(self._scroll_bottom, 0.05)

    def _sync_file_row(self, w, ts):
        """v3.2.4: подтянуть актуальное состояние передачи в строку."""
        be = self.backend
        fid = file_fid(ts)
        st = be.file_tx.get(fid) or be.file_rx.get(fid)
        if st is not None:
            w.set_file_state(st.get("state", "idle"), st.get("pct", 0.0))
        else:
            w.set_file_state("idle", 0.0)

    def _scroll_bottom(self, dt):
        try:
            self.log_grid.parent.scroll_y = 0.0
        except Exception:
            pass

    # ------------------- v2.8.1: умный автоскролл
    def _near_bottom(self):
        sv = getattr(self, "msg_scroll", None)
        try:
            return sv is None or sv.scroll_y <= 0.08
        except Exception:
            return True

    # ---------------------------------------------------------------- шапка
    def _update_header_avatar(self, sess):
        holder = getattr(self, "header_av_holder", None)
        if holder is None:
            return
        holder.clear_widgets()
        if sess is not None:
            # v3.1.8: в шапке чата тоже показываем фото пира, если оно есть
            # (иначе шапка отставала от списка чатов после синхронизации
            # профиля: список уже с фото, шапка — буква)
            core = self.peer_photo(sess.nick)
            if core is not None:
                holder.add_widget(photo_avatar(core, dp(38),
                                               online=sess.online))
            else:
                holder.add_widget(
                    avatar_label(sess.nick, dp(38), online=sess.online))

    def update_title(self):
        be = self.backend
        sess = be.sessions.get(self.active_key) if self.active_key else None
        if sess is None:
            self.chat_title.text = "[b]HEARYOU[/b]"
        else:
            # v3.2.3: зелёная точка «●» у ника убрана на ПК и телефоне —
            # глиф в шрифтах Kivy кривой, а статус «в сети» и так виден
            # точкой на аватаре (photo_avatar/avatar_label, online=...)
            self.chat_title.text = "[b][color=" + FG + "]" \
                                   + esc(sess.nick) + "[/color][/b]"
        self._update_header_avatar(sess)

    def update_send_btn(self):
        be = self.backend
        sess = be.sessions.get(self.active_key) if self.active_key else None
        ok = sess is not None and sess.online
        # v2.9.2: чат не выбран — справа завеса, никакого ввода и звонка
        # v3.1.6: завеса нужна ТОЛЬКО пока не выбран чат. Раньше она
        # поднималась при офлайн-пире: на ПК закрывала переписку, а на
        # телефоне выглядело как «чат не открылся».
        sel = bool(self.active_key)
        veil = getattr(self, "_nochat_veil", None)
        if veil is not None:
            veil.opacity = 0 if sel else 1
            veil.disabled = sel
        self.send_btn.disabled = not ok
        self.send_btn.fill = ACCENT_BTN if ok else GRAY_BTN
        # v3.5.30: читаемый текст кнопки в обеих темах
        self.send_btn.color = (1, 1, 1, 1) if ok else _btn_text(GRAY_BTN)
        try:
            self.msg_input.disabled = not ok
            self.msg_input.hint_text = ("Сообщение..."
                                        if ok else "Собеседник не подключён")
        except AttributeError:
            pass
        vm_btn = getattr(self, "_vm_mic_btn", None)
        if vm_btn is not None:
            vm_btn.disabled = not ok

# ----------------------------------------------------------------------
# UI: действия пользователя
# ----------------------------------------------------------------------