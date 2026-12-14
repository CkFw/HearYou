# -*- coding: utf-8 -*-
# HEARYOU — события сети → UI (вызываются через очередь из Backend).


from kivy.clock import Clock
from kivy.metrics import dp
from kivy.uix.boxlayout import BoxLayout
import os
import time
import traceback
from hearyou.audio import is_phone
from hearyou.common import DATA_HOME, FG, OK, esc, human_size
from hearyou.design import GREEN_BTN, RED_BTN, TXT, status_label
class EventsMixin:
    def on_node_ready(self):
        be = self.backend
        # если ник уже известен (автологин или регистрация до готовности
        # сети) — announce сразу, не ждём presence-цикл
        try:
            be._mqtt_publish_presence()
        except Exception:
            pass
        self.my_id = be.own_id()
        self.my_port = be.my_port
        self.ready_since = time.time()
        self._refresh_addr()
        self.drawer_avatar.text = (be.my_nick or "")[:1].upper()
        try:
            self._drawer_av._av_col.rgba = self._my_acolor()
        except Exception:
            pass
        if self._auto_login:
            self.on_registered()
        else:
            self.set_nick_status("Сеть готова — проверь ник", "ok")

    def _refresh_addr(self):
        be = self.backend
        self.my_addr = be.my_addr()

    def on_node_failed(self, err):
        # v2.6.1: чаще всего это отсутствие librats (Android) — прикладной
        # режим "только ретранслятор" полностью рабочий
        self.set_conn("Прямой P2P недоступен — работаем через ретранслятор",
                      "warn")
        # v3.5.54: если пользователь уже зарегистрировал ник, но всё ещё стоит
        # на экране регистрации (сеть не поднялась) — входим в чат:
        # ждать там нечего, ретранслятор полностью рабочий. Без этого
        # пользователь зависал на регистрации до полного перезапуска.
        try:
            if self.sm.current != "chat" and self.backend.my_nick:
                self.on_registered()
        except Exception:
            traceback.print_exc()

    def on_registered(self):
        self.sm.current = "chat"
        # объявляем себя на ретрансляторе сразу (не ждём 45-секундный тик):
        # это и presence, и подписка на want/<мой ник>
        try:
            self.backend._mqtt_publish_presence()
        except Exception:
            pass
        self.drawer_avatar.text = (self.backend.my_nick or "")[:1].upper()
        # v3.5.15: замеры старта пишутся в hearyou_diag.txt (строки "boot:"),
        # чтобы по факту видеть, что тормозит, если проблемы останутся.
        _t0 = time.time()
        # v3.5.51: restore не должен ронять on_registered (drain глотает
        # исключение — сайдбар оставался бы пустым молча). Чаты обычно уже
        # восстановлены при старте (см. app.build) — здесь только довосстановление.
        try:
            self.backend.restore_sessions()
        except Exception:
            traceback.print_exc()
        _t1 = time.time()
        # v3.5.16: на старте пересобираем синхронно — иначе строка boot: list=
        # замеряла бы только планирование, а не реальную работу
        self._refresh_chat_list_now()
        _t2 = time.time()
        try:
            with open(os.path.join(DATA_HOME, "hearyou_diag.txt"), "a",
                      encoding="utf-8") as _f:
                _f.write("boot: restore=%.2fs list=%.2fs\n" % (_t1 - _t0,
                                                                _t2 - _t1))
        except OSError:
            pass
        # v2.9.2: при старте ничего не открыто — справа завеса «выбери чат»;
        # звонок и ввод появляются только когда пользователь зашёл в чат
        _t3 = time.time()
        # v3.5.16: на старте — синхронно (см. комментарий про boot: list=)
        self._rebuild_messages_now()
        try:
            with open(os.path.join(DATA_HOME, "hearyou_diag.txt"), "a",
                      encoding="utf-8") as _f:
                _f.write("boot: list=%.2fs rebuild=%.2fs\n"
                         % (_t2 - _t1, time.time() - _t3))
        except OSError:
            pass
        self.update_title()
        self.update_send_btn()
        self.set_conn("Сеть готова", "ok")

    def on_msg_state(self, key, mid, st):
        """v3.4.0: обновить галочку у пузыря с этим mid."""
        w = getattr(self, "_tick_rows", {}).get(mid)
        if w is not None:
            w.set_tick(st)

    _LIVE_TXT = {"typing": "печатает…", "rec": "записывает ГС…",
                 "file": "выбирает файл…"}

    def on_peer_live(self, key, st):
        """v3.4.11: собеседник печатает/пишет ГС/выбирает файл — показываем 6 с."""
        if key != self.active_key:
            return
        lb = getattr(self, "live_label", None)
        if lb is None:
            return
        txt = self._LIVE_TXT.get(str(st))
        if not txt:
            return
        sess = self.backend.sessions.get(key)
        nick = (sess.nick if sess is not None else "") or ""
        lb.text = "[color=" + OK + "]" + esc(nick + " " + txt) + "[/color]"
        lb.height = dp(18)
        lb.opacity = 1
        ev = getattr(self, "_live_hide_ev", None)
        if ev is not None:
            ev.cancel()
        self._live_hide_ev = Clock.schedule_once(self._live_hide, 6.0)

    def _live_hide(self, *a):
        self._live_hide_ev = None
        lb = getattr(self, "live_label", None)
        if lb is not None:
            lb.text = ""
            lb.height = dp(0)
            lb.opacity = 0

    def on_new_msg(self, key, text, mine, ts):
        be = self.backend
        sess = be.sessions.get(key)
        if sess is None:
            return
        if self.active_key == key:
            self.add_bubble_now(key, text, mine, ts)
            if not mine:
                sess.unread = 0
                be.mark_read(key)
                self._live_hide()
        elif not mine:
            sess.unread += 1
        # v3.5.0: уведомление, когда окно спрятано/не в фокусе
        if not mine:
            try:
                self._notify_incoming(sess, text)
            except Exception:
                traceback.print_exc()
        self.refresh_chat_list()
        if self.active_key == key:
            self.update_title()
            self.update_send_btn()

    # ---------------- v3.2.4: передача файлов

    def on_file_offer(self, key, info):
        """Окно входящего файла: имя, вес, расширение + Получить/Отклонить."""
        name = str(info.get("name") or "файл")
        size = int(info.get("size") or 0)
        ext = os.path.splitext(name)[1].lower().lstrip(".") or "без расш."
        lb = status_label()
        lb.color = TXT
        lb.text = ("[b][color=" + FG + "]" + esc(name) + "[/color][/b]\n"
                   "Размер: " + human_size(size) + "   ·   Тип: " + ext)

        def _yes(i):
            self.close_modal()
            self.backend.accept_file(key, info)

        def _no(i):
            self.close_modal()
            self.backend.reject_file(key, info)

        row = BoxLayout(size_hint_y=None, height=dp(48), spacing=dp(8))
        row.add_widget(self._modal_btn("Получить", GREEN_BTN, _yes))
        row.add_widget(self._modal_btn("Отклонить", RED_BTN, _no))
        # v3.5.0: уведомление о входящем файле, когда окно спрятано/не в фокусе
        try:
            s = self.backend.sessions.get(key)
            if s is not None:
                self._notify_incoming(s, name, file_name=name)
        except Exception:
            traceback.print_exc()
        self._popup_from_tray()
        self._show_modal("Входящий файл", [lb, row])

    def on_file_progress(self, ts, state, pct, name):
        w = self._file_rows.get(ts)
        if w is not None:
            w.set_file_state(state, pct)

    def on_chat_added(self, key):
        self.refresh_chat_list()

    def on_chat_renamed(self, key):
        self.refresh_chat_list()
        if self.active_key == key:
            self.update_title()

    def on_chat_merged(self, old_key, new_key):
        if self.active_key == old_key:
            self.active_key = new_key
            self.rebuild_messages()
        self.refresh_chat_list()
        self.update_title()
        self.update_send_btn()

    def on_chat_removed(self, key):
        if self.active_key == key:
            self.active_key = None
            self.rebuild_messages()
            self.update_title()
            self.update_send_btn()
        self.refresh_chat_list()

    def on_peer_online(self, key):
        be = self.backend
        sess = be.sessions.get(key)
        if sess is None:
            return
        self.refresh_chat_list()
        if self.active_key == key:
            self.update_title()
            self.update_send_btn()
            if key.startswith("mqtt:"):
                self.set_conn("Пир найден через ретранслятор — можно писать", "ok")
            else:
                self.set_conn("Подключено напрямую", "ok")
        if self.modal_open:
            self.close_modal()
        if be.hunt and be.hunt.get("nick") == sess.nick:
            be.stop_hunt()
            # v3.1.7: пир, которого явно искали («+ Новый чат»), открываем сразу
            if self.active_key != key:
                self.switch_chat(key)
        # v3.5.39: чат пира, который подключился сам, больше НЕ открывается
        # автоматически — он просто появляется в списке чатов с бейджем.
        # Автозагрузка переписки мешала: пользователь читал другой чат, а экран
        # сам перескакивал на подключившегося пира.

    def on_peer_offline(self, key):
        self.refresh_chat_list()
        if self.active_key == key:
            self.update_title()
            self.update_send_btn()
            self.set_conn("Пир отключился", "bad")

    def on_prof_updated(self, key):
        """v3.1.0: у пира изменились фото/описание."""
        try:
            cache = getattr(self, "_peer_photo_cache", None)
            sess = self.backend.sessions.get(key)
            if cache is not None and sess is not None:
                cache.pop(sess.nick, None)
        except Exception:
            pass
        self.refresh_chat_list()
        # v3.1.8: если обновился профиль открытого чата — перерисовать шапку
        # v3.1.9: плашку «Профиль обновлён: …» убрали — обновление и так
        # видно на экране (фото/описание меняются в списке и шапке)
        if self.active_key == key:
            self.update_title()

    def _net_tick(self, dt):
        # раз в 2 сек обновляем статус сети в боковой панели:
        # NAT + состояние ретранслятора (важно видеть, что брокер подключен)
        try:
            be = self.backend
            pf = getattr(self, "_prof_nat", None)
            if pf is not None:
                pf.text = be.nat_line() + "\n" + be.mqtt_line()
        except Exception:
            pass
        try:
            m = getattr(be, "mqtt", None)
            if m is not None:
                now = time.time()
                drops = m.pub_drops()
                prev = getattr(self, "_pub_drops_seen", drops)
                self._pub_drops_seen = drops
                if drops > prev \
                        and now - getattr(self, "_broker_warn_t", 0.0) > 30.0:
                    self._broker_warn_t = now
                    self.set_conn("Ретранслятор теряет пакеты — сообщение "
                                  "могло не дойти", "warn")
                relay_on = any(getattr(s, "last_mode", "") == "mqtt"
                               for s in getattr(be, "sessions", {}).values())
                if relay_on and not m.connected \
                        and now - getattr(self, "_broker_down_t", 0.0) > 30.0:
                    self._broker_down_t = now
                    self.set_conn("Нет связи с ретранслятором — "
                                  "переподключение…", "warn")
        except Exception:
            pass

    def on_dial_failed(self, address):
        pass  # не спамим: hunt всё равно продолжает попытки

    def on_hunt_found(self, nick, ok):
        be = self.backend
        if not ok:
            self.set_conn("Пир «" + nick + "» не найден", "bad")
            return
        sess = be.find_by_nick(nick)
        if sess is None:
            return
        if self.active_key != sess.key:
            self.switch_chat(sess.key)
        else:
            self.update_title()
            self.update_send_btn()
        self.refresh_chat_list()
        if self.modal_open:
            self.close_modal()
        self.set_conn("Пир найден — можно писать", "ok")

# ----------------------------------------------------------------------
# UI: карточка звонка
# ----------------------------------------------------------------------