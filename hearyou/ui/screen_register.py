# -*- coding: utf-8 -*-
# HEARYOU — экран регистрации: ввод ника, проверка (свободен/занят), вход.


from kivy.clock import Clock
from kivy.core.window import Window
from kivy.metrics import dp
from kivy.uix.anchorlayout import AnchorLayout
from kivy.uix.boxlayout import BoxLayout
from kivy.uix.label import Label
import json
import time
from hearyou.common import ACCENT_BTN, BAD, CONFIG_PATH, FG, MUTED, NICK_RE, OK, VERSION, WARN, esc, load_json, save_json
from hearyou.design import CARD, GRAY_BTN, TXT, avatar_label, card_bg, divider, status_label, styled_button, styled_input
from hearyou.mqtt import MQTT_PREFIX
class RegScreenMixin:
    def build_reg_screen(self):
        root = AnchorLayout(anchor_x="center", anchor_y="center")

        card = BoxLayout(orientation="vertical", size_hint=(None, None),
                         width=min(dp(352), Window.width - dp(32)),
                         padding=[dp(24), dp(24)],
                         spacing=dp(12))
        card_bg(card, radius=(20,), color=CARD)
        card.bind(minimum_height=card.setter("height"))

        # ---- логотип
        logo_holder = AnchorLayout(size_hint=(1, None), height=dp(84))
        logo_holder.add_widget(avatar_label("H", dp(78)))
        card.add_widget(logo_holder)

        ttl = Label(markup=True,
                    text="[b][color=" + FG + "][size="
                         + str(int(dp(24))) + "]HEARYOU[/size][/color][/b]",
                    halign="center", valign="middle", size_hint=(1, None),
                    height=dp(30))
        ttl.bind(width=lambda i, w: setattr(i, "text_size", (w, None)))
        card.add_widget(ttl)

        sub = status_label()
        sub.halign = "center"
        sub.text = "[color=" + MUTED + \
            "]P2P-мессенджер: чат и звонки без сервера[/color]"
        sub.bind(width=lambda i, w: setattr(i, "text_size", (w, None)))
        card.add_widget(sub)

        card.add_widget(BoxLayout(size_hint=(1, None), height=dp(8)))

        # ---- ник
        self.nick_input = styled_input(hint_text="придумай ник (a-z, 0-9)",
                                       size_hint_y=None, height=dp(48))
        self.nick_input.font_size = dp(16)
        self.nick_input.bind(text=self.on_nick_text)
        card.add_widget(self.nick_input)

        self.nick_status = status_label()
        self.nick_status.text = "Придумай ник и нажми «Продолжить»"
        card.add_widget(self.nick_status)

        card.add_widget(BoxLayout(size_hint=(1, None), height=dp(4)))

        # ---- кнопки
        go = styled_button("Продолжить", ACCENT_BTN,
                           size_hint=(1, None), height=dp(50),
                           font_size=dp(15), radius=dp(14))
        go.bind(on_release=lambda i: self.try_continue())
        card.add_widget(go)

        check = styled_button("Проверить, свободен ли ник",
                              GRAY_BTN,
                              size_hint=(1, None), height=dp(44),
                              font_size=dp(13), radius=dp(12))
        check.color = TXT
        check.bind(on_release=lambda i: self.do_check())
        card.add_widget(check)

        card.add_widget(BoxLayout(size_hint=(1, None), height=dp(4)))
        card.add_widget(divider())

        foot = status_label()
        foot.halign = "center"
        foot.text = "[color=" + MUTED + "]v" + VERSION + \
            " · librats + MQTT-ретранслятор[/color]"
        foot.bind(width=lambda i, w: setattr(i, "text_size", (w, None)))
        card.add_widget(foot)

        root.add_widget(card)
        return root

    # ---------------------------------------------------------------- логика
    def on_nick_text(self, instance, value):
        nick = value.strip().lower()
        if nick != value:
            instance.text = nick
            return
        if not nick:
            self.set_nick_status("Придумай ник и нажми «Продолжить»", "")
        elif not NICK_RE.match(nick):
            self.set_nick_status("3-20 символов: a-z, 0-9, _ , -", "bad")
        else:
            self.set_nick_status("Ник выглядит нормально", "ok")

    def set_nick_status(self, text, kind=""):
        color = {"ok": OK, "bad": BAD, "warn": WARN}.get(kind, MUTED)
        self.nick_status.text = "[color=" + color + "]" + esc(text) + "[/color]"

    def do_check(self):
        nick = self.nick_input.text.strip().lower()
        if not NICK_RE.match(nick):
            self.set_nick_status("Ник: 3-20 символов a-z, 0-9, _ , -", "bad")
            return
        if self.backend.mqtt is None or not self.backend.mqtt.connected:
            self.set_nick_status("Ретранслятор ещё подключается…", "warn")
            return
        self._nick_state = {"nick": nick, "done": False}
        try:
            self.backend.mqtt.publish(
                MQTT_PREFIX + "/want/" + nick,
                json.dumps({"f": self.backend.my_nick or ""}).encode("utf-8"),
                qos=1)
        except Exception:
            pass
        self.set_nick_status("Проверяю ник «" + nick + "»…", "")
        Clock.schedule_once(self._nick_check_done, 3.0)

    def _nick_check_done(self, dt):
        st = self._nick_state
        if st and not st.get("done"):
            st["done"] = True
            self.set_nick_status("Ник «" + st["nick"] + "» свободен", "ok")

    def try_continue(self):
        nick = self.nick_input.text.strip().lower()
        if not NICK_RE.match(nick):
            self.set_nick_status("Ник: 3-20 символов a-z, 0-9, _ , -", "bad")
            return
        st = self._nick_state
        if st and st.get("nick") == nick and st.get("done") \
                and "занят" in self.nick_status.text:
            self.set_nick_status("Ник занят — выбери другой", "bad")
            return
        be = self.backend
        be.my_nick = nick
        cfg_all = load_json(CONFIG_PATH, {})
        cfg_all["nick"] = nick
        save_json(CONFIG_PATH, cfg_all)
        self._nick_state = None
        self.set_nick_status("Запускаю сеть…", "ok")
        # сеть могла уже быть готова (стартует при запуске приложения) —
        # тогда сразу в чат; иначе ждём готовности в _wait_node
        if be.ready:
            self.on_registered()
        elif self.sm.current != "chat":
            self._wait_t0 = time.time()
            Clock.schedule_interval(self._wait_node, 0.5)

    def _wait_node(self, dt):
        # ждём готовности сети после регистрации ника
        if self.sm.current == "chat":
            return False
        if self.backend.ready and self.backend.my_nick:
            self.on_registered()
            return False
        # v3.5.54: сеть может не подняться вовсе (librats недоступен на части
        # Android, node.start() завис, нет интернета) — режим «только
        # ретранслятор» при этом полностью рабочий. Ждём максимум 15 с,
        # дальше входим в чат в любом случае: раньше пользователь навсегда
        # зависал на экране регистрации и был обязан перезапустить приложение
        # (перезапуск помогал, потому что sm.current="chat" ставится в build()
        # без ожидания сети).
        if time.time() - getattr(self, "_wait_t0", 0.0) > 15.0:
            self.set_nick_status(
                "Входим без P2P-узла — работает ретранслятор", "warn")
            self.on_registered()
            return False
        return True

# ----------------------------------------------------------------------
# UI: главный экран
# ----------------------------------------------------------------------