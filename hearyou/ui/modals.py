# -*- coding: utf-8 -*-
# HEARYOU — модальные окна: новый чат, меню чата, профиль пира.


from kivy.clock import Clock
from kivy.metrics import dp
from kivy.uix.anchorlayout import AnchorLayout
from kivy.uix.boxlayout import BoxLayout
from kivy.uix.label import Label
from kivy.uix.scrollview import ScrollView
from kivy.uix.spinner import Spinner
from kivy.uix.togglebutton import ToggleButton
import io
import traceback
from hearyou.audio import _SDAudio, _jni
from hearyou.common import ACCENT_BTN, BAD, CONFIG_PATH, FG, OK, PEERS_PATH, SECRET_PATH, VERSION, esc, load_json, load_store, save_json, short_id, write_enc_file
from hearyou.design import ACCENT_CHOICES, CARD, GRAY_BTN, RED_BTN, Scrim, TXT, TXT_MUTED, card_bg, divider, hint_label, photo_avatar, status_label, styled_button, styled_input
class ModalMixin:
    # ---------------------------------------------------------------- каркас
    def _show_modal(self, title, rows):
        self.close_modal()

        widgets = []
        scrim = Scrim(cb=self.close_modal)
        self.chat_root.add_widget(scrim)
        widgets.append(scrim)

        card = BoxLayout(orientation="vertical", size_hint=(None, None),
                         width=min(dp(330), self.chat_root.width - dp(24)),
                         padding=[dp(16), dp(14)],
                         spacing=dp(10))
        card_bg(card, radius=(16,))

        tlb = Label(markup=True, text="[b][color=" + FG + "]"
                    + esc(title) + "[/color][/b]",
                    font_size=dp(17), halign="left", valign="middle",
                    size_hint_y=None, height=dp(24))
        tlb.bind(width=lambda i, w: setattr(i, "text_size", (w, None)))
        card.add_widget(tlb)

        total = dp(24) + dp(28)
        for w in rows:
            p = w.parent
            if p is not None:
                p.remove_widget(w)
            card.add_widget(w)
            total += w.height + dp(10)
        card.height = total
        card.pos = ((self.chat_root.width - card.width) / 2.0,
                    max(dp(8), (self.chat_root.height - card.height) / 2.0))
        self.chat_root.add_widget(card)
        widgets.append(card)

        self._modal_widgets = widgets
        self.modal_open = True
        # высоты строк (статусы) подгоняются после первого кадра — пересчитаем
        Clock.schedule_once(lambda dt: self._fit_modal(card, tlb, rows), 0)
        Clock.schedule_once(lambda dt: self._fit_modal(card, tlb, rows), 0.1)

    def _fit_modal(self, card, tlb, rows):
        if not self.modal_open or card not in self._modal_widgets:
            return
        h = tlb.height + dp(28)
        for w in rows:
            h += w.height + dp(10)
        card.height = h
        card.pos = ((self.chat_root.width - card.width) / 2.0,
                    max(dp(8), (self.chat_root.height - card.height) / 2.0))

    def _show_settings_screen(self, title, rows, bottom=None):
        """v3.5.14: настройки на весь экран приложения.

        Раньше длинный список настроек (брокер, секрет, автологин, видео,
        тема, акцент, трей, звук, устройства) втискивался в узкую модалку
        330dp и вылезал за экран. Теперь: шапка с «Назад», прокручиваемый
        список секций, кнопки Сохранить/Отмена закреплены внизу и всегда
        на виду; на ПК колонка не шире 560dp и отцентрирована."""
        self.close_modal()

        widgets = []
        scrim = Scrim(cb=self.close_modal)
        self.chat_root.add_widget(scrim)
        widgets.append(scrim)

        panel = BoxLayout(orientation="vertical", size_hint=(1, 1))
        card_bg(panel, radius=(0,))

        # --- шапка: «‹ Назад» + заголовок, снизу тонкая линия
        head = BoxLayout(size_hint_y=None, height=dp(56),
                         padding=[dp(12), dp(6), dp(12), dp(6)],
                         spacing=dp(10))
        back = styled_button("‹ Назад", GRAY_BTN, size_hint=(None, 1),
                             width=dp(104), font_size=dp(13))
        back.bind(on_release=lambda i: self.close_modal())
        head.add_widget(back)
        tlb = Label(markup=True,
                    text="[b][color=" + FG + "]" + esc(title)
                    + "[/color][/b]",
                    font_size=dp(18), halign="left", valign="middle")
        tlb.bind(width=lambda i, w: setattr(i, "text_size", (w, None)))
        head.add_widget(tlb)
        panel.add_widget(head)
        panel.add_widget(divider())

        # --- прокручиваемый контент; на ПК колонка <=560dp по центру
        scroll = ScrollView(bar_width=dp(3))
        holder = BoxLayout(orientation="vertical", size_hint=(1, None),
                           height=dp(100))

        def _holder_pad(i, w):
            side = max(dp(12), (w - dp(560)) / 2.0)
            holder.padding = [side, dp(14), side, dp(20)]

        holder.bind(width=_holder_pad,
                    minimum_height=holder.setter("height"))
        grid = BoxLayout(orientation="vertical", size_hint=(1, None),
                         height=dp(100), spacing=dp(10))
        grid.bind(minimum_height=grid.setter("height"))
        for w in rows:
            p = w.parent
            if p is not None:
                p.remove_widget(w)
            grid.add_widget(w)
        ver = hint_label("HEARYOU v" + VERSION)
        ver.size_hint_y = None
        ver.height = dp(22)
        grid.add_widget(ver)
        holder.add_widget(grid)
        scroll.add_widget(holder)
        panel.add_widget(scroll)

        # --- закреплённый низ: Сохранить/Отмена всегда на виду
        if bottom is not None:
            panel.add_widget(divider())
            foot = BoxLayout(size_hint_y=None, height=dp(60))

            def _foot_pad(i, w):
                side = max(dp(12), (w - dp(560)) / 2.0)
                foot.padding = [side, dp(8), side, dp(8)]

            foot.bind(width=_foot_pad)
            p = bottom.parent
            if p is not None:
                p.remove_widget(bottom)
            foot.add_widget(bottom)
            panel.add_widget(foot)

        self.chat_root.add_widget(panel)
        widgets.append(panel)

        self._modal_widgets = widgets
        self.modal_open = True

    def close_modal(self):
        # v3.4.11: отменили выбор файла — гасим «выбирает файл…»
        if getattr(self, "_live_state", None) == "file":
            self._live_stop()
        # v3.5.35: закрытие модалки (крестик, скрим, другая модалка) гасит
        # встроенный аудио-плеер — иначе трек играл бы «в никуда»
        if (getattr(self, "_audio_pl", None) is not None
                or getattr(self, "_audio_ev", None) is not None):
            self._audio_stop()
        for w in self._modal_widgets:
            p = w.parent
            if p is not None:
                p.remove_widget(w)
            try:
                w.clear_widgets()
            except Exception:
                pass
        self._modal_widgets = []
        self.modal_open = False
        self.modal_status = None

    def _nav_btn(self, text, color, cb):
        """v3.1.3: маленькая кнопка навигации в выборе файла (ширина по тексту)."""
        b = styled_button(text, color, size_hint=(None, 1),
                          width=max(dp(40), min(dp(120), dp(16)
                                  + dp(9) * len(text))),
                          font_size=dp(13))
        b.bind(on_release=cb)
        return b

    def _modal_btn(self, text, color, cb):
        b = styled_button(text, color, size_hint=(1, None), height=dp(48),
                          font_size=dp(13))
        b.bind(on_release=cb)
        return b

    # ------------------------------------------------- настройки аудио
    def get_audio_device_list(self, direction):
        # direction: "in" или "out"
        import sounddevice as sd
        devices = [("По умолчанию (система)", -1)]
        try:
            for i, dev in enumerate(sd.query_devices()):
                if direction == "in" and dev.get("max_input_channels", 0) > 0:
                    devices.append((str(dev.get("name", "?")) + " (" + str(i) + ")", i))
                elif direction == "out" and dev.get("max_output_channels", 0) > 0:
                    devices.append((str(dev.get("name", "?")) + " (" + str(i) + ")", i))
        except Exception:
            pass
        return devices

    def open_audio_settings(self):
        if self.call_open:
            return
        cap = status_label()
        cap.text = "[b]СВЯЗЬ[/b]"
        cap.color = TXT_MUTED

        # v3.5.14: заголовки секций полноэкранного экрана настроек
        def _cap(t):
            lb = status_label()
            lb.text = "[b]" + t + "[/b]"
            return lb
        try:
            _jni()
            android = True
        except Exception:
            android = False
        # v2.3.0: общие настройки (брокер, автологин) — на всех платформах
        cfg = load_json(CONFIG_PATH, {})
        self._audio_spin_in = None
        self._audio_spin_out = None
        self._broker_input = styled_input(hint_text="broker.emqx.io:8883",
                                          size_hint_y=None, height=dp(44),
                                          multiline=False)
        self._broker_input.text = str(cfg.get("mqtt_broker") or "")
        broker_cap = status_label()
        broker_cap.text = "MQTT-брокер (хост:порт, пусто — авто; 8883 = TLS)"
        # v3.2.5: секрет чата — одинаковый у собеседников, защита от MITM
        self._secret_input = styled_input(hint_text="секретный ключ чата",
                                          size_hint_y=None, height=dp(44),
                                          multiline=False, password=True)
        self._secret_input.text = str(getattr(self.backend, "chat_secret", "") or "")
        secret_cap = status_label()
        secret_cap.text = ("Секрет чата (одинаковый у обоих) — защита от "
                           "подмены; пусто — без него")
        self._autolog_toggle = ToggleButton(
            size_hint_y=None, height=dp(44), background_color=CARD,
            color=TXT, font_size=dp(13))
        self._autolog_toggle.state = "down" if cfg.get("auto_login", True) \
            else "normal"
        self._autolog_toggle.text = ("Автологин: вкл"
                                     if self._autolog_toggle.state == "down"
                                     else "Автологин: выкл")
        self._autolog_toggle.bind(on_release=self._autolog_lbl)
        self._vidrelay_toggle = ToggleButton(
            size_hint_y=None, height=dp(44), background_color=CARD,
            color=TXT, font_size=dp(13))
        self._vidrelay_toggle.state = "down" if cfg.get("vid_relay", False) \
            else "normal"
        self._vidrelay_toggle.text = ("Видео через ретранслятор: вкл"
                                      if self._vidrelay_toggle.state == "down"
                                      else "Видео через ретранслятор: выкл")
        self._vidrelay_toggle.bind(on_release=self._vidrelay_lbl)
        vid_cap = status_label()
        vid_cap.text = ("Видео через MQTT-реле может привести к бану брокера "
                        "— на свой риск")
        common = [broker_cap, self._broker_input, self._autolog_toggle,
                  divider(), vid_cap, self._vidrelay_toggle, divider()]
        # v3.5.1: тема + акцентный цвет (на всех платформах)
        self._theme_toggle = ToggleButton(
            size_hint_y=None, height=dp(44), background_color=CARD,
            color=TXT, font_size=dp(13))
        cur_theme = str(cfg.get("theme") or "dark")
        self._theme_toggle.state = "down" if cur_theme == "light" else "normal"
        self._theme_toggle.text = ("Тема: светлая"
                                   if self._theme_toggle.state == "down"
                                   else "Тема: тёмная")
        self._theme_toggle.bind(on_release=self._theme_lbl)
        self._accent_spin = Spinner(values=list(ACCENT_CHOICES.keys()),
                                    text=str(cfg.get("accent")
                                             or "Фиолетовый"),
                                    size_hint=(1, None), height=dp(44),
                                    font_size=dp(13), background_color=CARD,
                                    color=TXT)
        theme_cap = status_label()
        theme_cap.text = "Тема применяется сразу"
        common += [_cap("ОФОРМЛЕНИЕ"), self._theme_toggle,
                   self._accent_spin, theme_cap, divider()]
        # v3.5.0: трей + звук уведомлений (только ПК)
        if not android:
            self._tray_toggle = ToggleButton(
                size_hint_y=None, height=dp(44), background_color=CARD,
                color=TXT, font_size=dp(13))
            self._tray_toggle.state = "down" \
                if cfg.get("tray_minimize", True) else "normal"
            self._tray_toggle.text = ("Сворачивать в трей: вкл"
                                      if self._tray_toggle.state == "down"
                                      else "Сворачивать в трей: выкл")
            self._tray_toggle.bind(on_release=self._tray_lbl)
            self._sound_toggle = ToggleButton(
                size_hint_y=None, height=dp(44), background_color=CARD,
                color=TXT, font_size=dp(13))
            self._sound_toggle.state = "down" \
                if cfg.get("notify_sound", True) else "normal"
            self._sound_toggle.text = ("Звук уведомлений: вкл"
                                       if self._sound_toggle.state == "down"
                                       else "Звук уведомлений: выкл")
            self._sound_toggle.bind(on_release=self._sound_lbl)
            # v3.5.7: что показывать в уведомлениях — ник/число
            self._notify_spin = Spinner(
                values=["Ник и число", "Только ник",
                        "Только число"],
                text={"both": "Ник и число", "nick": "Только ник",
                      "count": "Только число"}.get(
                    str(cfg.get("notify_mode") or "both"), "Ник и число"),
                size_hint=(1, None), height=dp(44), font_size=dp(13),
                background_color=CARD, color=TXT)
            common += [_cap("УВЕДОМЛЕНИЯ"), self._tray_toggle,
                       self._sound_toggle, self._notify_spin, divider()]

        def _save_row():
            r = BoxLayout(size_hint_y=None, height=dp(44), spacing=dp(8))
            r.add_widget(self._modal_btn("Сохранить", ACCENT_BTN,
                                         lambda i: self.save_audio_settings()))
            r.add_widget(self._modal_btn("Отмена", GRAY_BTN,
                                         lambda i: self.close_modal()))
            return r
        if android:
            # выбор устройств влияет только на _SDAudio (ПК); на телефоне
            # звонок идёт через системный аудио-движок pyjnius
            warn = status_label()
            warn.text = ("На Android звук работает через системный "
                         "аудио-движок — выбор устройств применяется на ПК.")
            self._show_settings_screen("Настройки", [cap] + common + [warn],
                                       bottom=_save_row())
            return
        try:
            import sounddevice
        except ModuleNotFoundError:
            warn = status_label()
            warn.text = "sounddevice не установлен: pip install sounddevice"
            warn.color = (1.0, 0.42, 0.42, 1)
            self._show_settings_screen("Настройки", [cap] + common + [warn],
                                       bottom=_save_row())
            return
        except Exception as e:
            # пакет есть в pip, но не загружается: sounddevice требует
            # нативную библиотеку PortAudio (libportaudio2)
            warn = status_label()
            warn.text = ("sounddevice установлен, но не запускается: "
                         + repr(e)[:110]
                         + "\n\nНужна нативная PortAudio: в Pydroid — "
                           "установи Pydroid repository plugin, затем "
                           "sounddevice, и перезапусти приложение.")
            warn.color = (1.0, 0.42, 0.42, 1)
            self._show_settings_screen("Настройки", [cap] + common + [warn],
                                       bottom=_save_row())
            return
        ins = self.get_audio_device_list("in")
        outs = self.get_audio_device_list("out")
        self._audio_names_in = [n for n, _ in ins]
        self._audio_idx_in = [i for _, i in ins]
        self._audio_names_out = [n for n, _ in outs]
        self._audio_idx_out = [i for _, i in outs]
        cfg = load_json(CONFIG_PATH, {})
        ad = cfg.get("audio_devices") or {}

        def _spinner(names, idxs, cur):
            txt = names[idxs.index(cur)] if cur in idxs else names[0]
            return Spinner(values=names, text=txt, size_hint=(1, None),
                           height=dp(44), font_size=dp(13),
                           background_color=CARD, color=TXT)

        audio_cap = _cap("АУДИО")
        mic_cap = status_label()
        mic_cap.text = "Микрофон"
        spk_cap = status_label()
        spk_cap.text = "Колонки/наушники"
        self._audio_spin_in = _spinner(self._audio_names_in,
                                       self._audio_idx_in,
                                       int(ad.get("in", -1)))
        self._audio_spin_out = _spinner(self._audio_names_out,
                                        self._audio_idx_out,
                                        int(ad.get("out", -1)))
        row = BoxLayout(size_hint_y=None, height=dp(44), spacing=dp(8))
        row.add_widget(self._modal_btn("Сохранить", ACCENT_BTN,
                                       lambda i: self.save_audio_settings()))
        row.add_widget(self._modal_btn("Отмена", GRAY_BTN,
                                       lambda i: self.close_modal()))
        self._show_settings_screen(
            "Настройки",
            [cap] + common + [audio_cap, mic_cap, self._audio_spin_in,
                              spk_cap, self._audio_spin_out],
            bottom=row)

    def _autolog_lbl(self, btn):
        btn.text = ("Автологин: вкл" if btn.state == "down"
                    else "Автологин: выкл")

    def _vidrelay_lbl(self, btn):
        btn.text = ("Видео через ретранслятор: вкл" if btn.state == "down"
                    else "Видео через ретранслятор: выкл")

    def _tray_lbl(self, btn):
        btn.text = ("Сворачивать в трей: вкл" if btn.state == "down"
                    else "Сворачивать в трей: выкл")

    def _theme_lbl(self, btn):
        btn.text = ("Тема: светлая" if btn.state == "down"
                    else "Тема: тёмная")

    def _sound_lbl(self, btn):
        btn.text = ("Звук уведомлений: вкл" if btn.state == "down"
                    else "Звук уведомлений: выкл")

    def save_audio_settings(self):
        cfg = load_json(CONFIG_PATH, {})
        old_broker = str(cfg.get("mqtt_broker") or "")
        old_theme = str(cfg.get("theme") or "dark")
        old_accent = str(cfg.get("accent") or "Фиолетовый")
        new_broker = self._broker_input.text.strip()
        cfg["mqtt_broker"] = new_broker
        cfg["auto_login"] = (self._autolog_toggle.state == "down")
        if getattr(self, "_secret_input", None) is not None:
            new_secret = self._secret_input.text
            be = self.backend
            if new_secret != be.chat_secret:
                be.chat_secret = new_secret
                be._kx_keys.clear()
                be._kx_peer_pub.clear()
                be._kx_sent.clear()
                try:
                    write_enc_file(SECRET_PATH, new_secret.encode("utf-8"))
                except Exception:
                    traceback.print_exc()
            cfg.pop("chat_secret", None)
        if getattr(self, "_vidrelay_toggle", None) is not None:
            cfg["vid_relay"] = (self._vidrelay_toggle.state == "down")
        if getattr(self, "_theme_toggle", None) is not None:
            cfg["theme"] = ("light" if self._theme_toggle.state == "down"
                            else "dark")
        if getattr(self, "_accent_spin", None) is not None:
            a = self._accent_spin.text
            cfg["accent"] = a if a in ACCENT_CHOICES else "Фиолетовый"
        if getattr(self, "_tray_toggle", None) is not None:
            cfg["tray_minimize"] = (self._tray_toggle.state == "down")
            self._tray_minimize = cfg["tray_minimize"]
        if getattr(self, "_sound_toggle", None) is not None:
            cfg["notify_sound"] = (self._sound_toggle.state == "down")
            self._notify_sound = cfg["notify_sound"]
        if getattr(self, "_notify_spin", None) is not None:
            cfg["notify_mode"] = {"Ник и число": "both",
                                  "Только ник": "nick",
                                  "Только число": "count"}.get(
                self._notify_spin.text, "both")
            self._notify_mode = cfg["notify_mode"]
        if getattr(self, "_audio_spin_in", None) is not None \
                and getattr(self, "_audio_spin_out", None) is not None:
            def _pick(names, idxs, sp):
                try:
                    return idxs[names.index(sp.text)]
                except Exception:
                    return -1
            cfg["audio_devices"] = {
                "in": _pick(self._audio_names_in, self._audio_idx_in,
                            self._audio_spin_in),
                "out": _pick(self._audio_names_out, self._audio_idx_out,
                             self._audio_spin_out),
            }
            _SDAudio.apply_settings(cfg)
        save_json(CONFIG_PATH, cfg)
        self.close_modal()
        if ((cfg.get("theme") or "dark") != old_theme
                or (cfg.get("accent") or "Фиолетовый") != old_accent):
            # v3.5.6: тема и акцент применяются сразу, без перезапуска
            try:
                self._apply_theme_live(old_theme, old_accent, cfg)
                self.set_conn("Тема применена", "ok")
            except Exception:
                traceback.print_exc()
                self.set_conn("Тема применится после перезапуска", "warn")
        elif new_broker != old_broker:
            self.set_conn("Брокер применится после перезапуска", "warn")
        elif self.backend.call is not None:
            self.set_conn("Новые аудиоустройства применятся к следующему звонку",
                          "warn")

    # ---------------------------------------------------------------- новый чат
    def open_new_chat(self):
        if self.call_open:
            return
        self.peer_input.text = ""
        self.peer_input.size_hint_y = None
        self.peer_input.height = dp(44)

        status = status_label()
        status.text = "Ник (a-z0-9_-) или IP:PORT"
        self.modal_status = status

        row = BoxLayout(size_hint_y=None, height=dp(44), spacing=dp(8))
        row.add_widget(self._modal_btn("Открыть", ACCENT_BTN,
                                       lambda i: self.try_connect()))
        row.add_widget(self._modal_btn("Отмена", GRAY_BTN,
                                       lambda i: self.close_modal()))
        self._show_modal("Новый чат", [self.peer_input, status, row])

    # ---------------------------------------------------------------- меню чата
    def open_chat_menu(self, key):
        if self.call_open:
            return
        self.menu_key = key
        # v3.5.88: обои чата — кнопка всегда, «убрать» только когда стоят
        rows = [
            self._modal_btn("Профиль", GRAY_BTN,
                            lambda i: self.open_profile(key)),
            self._modal_btn("Обои…", GRAY_BTN,
                            lambda i: self.menu_wallpaper(key)),
        ]
        if self._wall_file(key) is not None:
            rows.append(self._modal_btn("Убрать обои", RED_BTN,
                                        lambda i: self._clear_wallpaper(key)))
        rows += [
            self._modal_btn("Переподключиться", ACCENT_BTN,
                            lambda i: self.menu_reconnect(key)),
            self._modal_btn("Удалить чат", RED_BTN,
                            lambda i: self.menu_delete(key)),
            self._modal_btn("Отмена", GRAY_BTN,
                            lambda i: self.close_modal()),
        ]
        sess = self.backend.sessions.get(key)
        nick = sess.nick if sess else key
        self._show_modal("Чат: " + nick, rows)

    def menu_wallpaper(self, key):
        """v3.5.88: локальные обои чата — системный проводник ОС, фото или
        GIF. Видны только у того, кто их поставил (никуда не отправляются)."""
        self.close_modal()
        self._pick_image_os(
            "Выбрать фото или GIF для обоев чата",
            lambda p: self._set_wallpaper(key, p))

    def menu_reconnect(self, key):
        self.close_modal()
        be = self.backend
        sess = be.sessions.get(key)
        nick = key[5:] if key.startswith("mqtt:") \
            else (sess.nick if sess else "")
        be.stop_hunt()
        if nick:
            be.start_hunt(nick)
            self.set_conn("Переподключение к «" + nick + "»…", "warn")
        else:
            self.set_conn("Не знаю адрес этого пира", "bad")

    def menu_delete(self, key):
        self.close_modal()
        self.delete_chat(key)

    # ---------------------------------------------------------------- профиль
    def open_profile(self, key):
        be = self.backend
        sess = be.sessions.get(key)
        nick = sess.nick if sess else key
        if sess is not None and sess.online:
            st = "в сети (" + (sess.last_mode or "p2p") + ")"
            col = OK
        else:
            st = "не в сети"
            col = BAD
        pid = sess.peer_id if sess is not None else ""
        addr = ""
        try:
            if sess is not None and sess.online and be.node is not None \
                    and not key.startswith("mqtt:"):
                addr = getattr(be.node.peer_info(pid), "address", "") or ""
        except Exception:
            addr = ""
        if not addr:
            peers = load_store(PEERS_PATH, {})
            e = peers.get(nick) or {}
            addr = str(e.get("addr") or "")
        pbio = str((load_store(PEERS_PATH, {}).get(nick)
                    or {}).get("pbio") or "")

        info = status_label()
        info.text = ("[b]Ник:[/b] " + esc(nick)
                     + "\n[b]Статус:[/b] [color=" + col + "]" + esc(st)
                     + "[/color]"
                     + "\n[b]ID:[/b] " + esc(short_id(pid))
                     + "\n[b]Адрес:[/b] " + (esc(addr) if addr else "неизвестен"))

        row = BoxLayout(size_hint_y=None, height=dp(44), spacing=dp(8))
        row.add_widget(self._modal_btn("Копировать адрес", GRAY_BTN,
                                       lambda i: self._copy_peer_addr(addr)))
        row.add_widget(self._modal_btn("Закрыть", GRAY_BTN,
                                       lambda i: self.close_modal()))
        rows = []
        pcore = self.peer_photo(nick)
        if pcore is not None:
            avh = AnchorLayout(size_hint=(1, None), height=dp(56))
            avh.add_widget(photo_avatar(pcore, dp(52)))
            rows.append(avh)
        rows.append(info)
        if pbio:
            bcap = status_label()
            bcap.text = "[b]О себе:[/b]\n" + esc(pbio)
            rows.append(bcap)
        rows.append(row)
        self.close_modal()
        self._show_modal("Профиль", rows)

    def _copy_peer_addr(self, addr):
        from kivy.core.clipboard import Clipboard
        if addr:
            Clipboard.copy(addr)
            self.close_modal()
            self.set_conn("Адрес скопирован: " + addr, "ok")
        else:
            self.set_conn("Адрес пока неизвестен", "warn")

# ----------------------------------------------------------------------
# UI: приложение
# ----------------------------------------------------------------------