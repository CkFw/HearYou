# -*- coding: utf-8 -*-
# HEARYOU — действия пользователя: подключение, отправка, статус-строка.


from kivy.clock import Clock
from kivy.core.window import Window
from kivy.graphics import Color
from kivy.metrics import dp
from kivy.uix.boxlayout import BoxLayout
from kivy.uix.image import Image
from kivy.uix.label import Label
from kivy.uix.scrollview import ScrollView
from kivy.uix.slider import Slider
import os
import sys
import threading
import time
import traceback
from hearyou.audio import AGC, HighPassFilter, VID_H, VID_W, _vmv_cam_open_android, circle_attach_audio, is_phone, soft_clip, vm_play_worker, vm_read_wav, vm_record_worker, vm_sec_dur, vmv_build_gif
from hearyou.common import ACCENT_BTN, ADDR_RE, BAD, FG, FILE_AUD_EXT, FILE_DIR, FILE_IMG_EXT, FILE_MAX, FILE_MEDIA_EXT, FILE_MIME, FILE_PREFIX, FILE_SENT_PATH, MUTED, OK, VERSION, VMV_MAX_FRAMES, VMV_MAX_SEC, VM_MIN_SEC, VM_RATE, WARN, _row_ts, esc, file_fid, file_find_local, file_final_path, file_parse, human_size, load_json, open_url_external, short_path
from hearyou.compat import _VIDEO_OK
from hearyou.design import BG, FIELD, GRAY_BTN, RoundButton, TXT, TXT_MUTED, TXT_MUTED_HEX, _apply_theme, _btn_text, _recolor_tree, _set_icon_a, _theme_vals, status_label
class ComposeMixin:
    _live_state = None
    _live_ev = None
    _live_hide_ev = None

    # ------------------- v3.5.6: живая смена темы/акцента без перезапуска
    def _apply_theme_live(self, old_theme, old_accent, cfg):
        """Применяет новую тему/акцент из cfg немедленно: глобальные
        константы + перекраска уже созданных виджетов (canvas Color и
        свойства) + пересборка списка чатов и ленты (там markup-цвета)."""
        new_theme = str(cfg.get("theme") or "dark")
        new_accent = str(cfg.get("accent") or "Фиолетовый")
        old_vals, _, _ = _theme_vals(old_theme, old_accent)
        new_vals, new_theme, new_accent = _theme_vals(new_theme, new_accent)
        cmap = {}
        for k, v in new_vals.items():
            ov = tuple(old_vals.get(k, ()))
            if ov and ov != tuple(v):
                cmap.setdefault(ov, tuple(v))
        _apply_theme(new_theme, new_accent)
        try:
            Window.clearcolor = BG
        except Exception:
            pass
        roots = []
        try:
            roots.extend(Window.children)
        except Exception:
            pass
        if not roots and self.root is not None:
            roots.append(self.root)
        for r in roots:
            _recolor_tree(r, cmap)
        try:
            self.update_title()
        except Exception:
            pass
        try:
            self.refresh_chat_list()
        except Exception:
            pass
        try:
            self.rebuild_messages()
        except Exception:
            traceback.print_exc()

    def set_conn(self, text, kind=""):
        color = {"ok": OK, "bad": BAD, "warn": WARN}.get(kind, MUTED)
        self.conn_label.text = "[color=" + color + "]" + esc(text) + "[/color]"
        if self.modal_open and self.modal_status is not None:
            self.modal_status.text = self.conn_label.text

    def copy_addr(self):
        from kivy.core.clipboard import Clipboard
        be = self.backend
        addr = self.my_addr or be.my_addr()
        self.my_addr = addr
        if addr:
            Clipboard.copy(addr)
            self.set_conn("Адрес скопирован: " + addr, "ok")
        else:
            self.set_conn("Адрес пока неизвестен", "warn")

    def try_connect(self):
        text = self.peer_input.text if self.peer_input else ""
        if not text.strip():
            self.set_conn("Введи ник или IP:PORT", "warn")
            return
        res = self.backend.connect_to(text)
        if res:
            self.set_conn(res, "warn")
            if ADDR_RE.match(text.strip().lower()):
                # прямой dial по адресу при NAT часто не проходит —
                # через 25 сек подскажем путь через ретранслятор
                Clock.schedule_once(
                    lambda dt: self._addr_dial_check(text), 25.0)

    def _addr_dial_check(self, text):
        try:
            be = self.backend
            if not any(s.online for s in be.sessions.values()):
                self.set_conn("Напрямую не вышло (NAT). Открой «+ Новый чат» "
                              "и введи НИК собеседника — свяжу через ретранслятор", "warn")
        except Exception:
            pass

    def try_send(self):
        text = self.msg_input.text.strip()
        if not text:
            return
        if not self.active_key:
            # молча не выходим: объясняем, почему ничего не ушло
            # (иначе набранный текст навсегда застревает в поле)
            self.set_conn("Сначала выбери чат (≡) или создай новый «+»", "warn")
            return
        sess = self.backend.sessions.get(self.active_key)
        if sess is None or not sess.online:
            self.set_conn("Собеседник не подключён — писать нельзя", "warn")
            return
        # v3.5.30: ответ на сообщение — цитата-префикс «> …»
        rep_msg = getattr(self, "_reply_to", None)
        if rep_msg:
            q = " ".join(str(rep_msg).split())[:160]
            if q:
                text = "> " + q + "\n" + text
            self._cancel_reply()
        self.msg_input.text = ""
        self._live_stop()
        self.backend.send_text(self.active_key, text)

    # ------------------- v3.5.30: ссылки, копирование текста, ответ

    def _open_msg_link(self, url):
        """Тап по ссылке в пузыре — открыть браузером ОС."""
        open_url_external(url)
        self.set_conn("Открываю ссылку...", "ok")

    def _msg_context_menu(self, reply_text, copy_text):
        """v3.5.31: зажатие/ПКМ по сообщению — меню «Ответить»/«Скопировать всё»."""
        from kivy.core.clipboard import Clipboard
        rows = []
        if copy_text:
            info = status_label()
            info.color = TXT
            info.text = esc(str(copy_text or "")[:1500])
            rows.append(info)

        def _reply(i):
            self.close_modal()
            self._start_reply(reply_text)

        def _copy(i):
            Clipboard.copy(copy_text)
            self.close_modal()
            self.set_conn("Скопировано", "ok")

        rows.append(self._modal_btn("Ответить", ACCENT_BTN, _reply))
        if copy_text:
            rows.append(self._modal_btn("Скопировать всё", ACCENT_BTN, _copy))
        rows.append(self._modal_btn("Закрыть", GRAY_BTN,
                                    lambda i: self.close_modal()))
        self._show_modal("Сообщение", rows)

    def _start_reply(self, text):
        """Свайп влево по сообщению — бар «Ответ: …» над панелью ввода."""
        q = " ".join(str(text or "").split())[:120]
        if not q:
            return
        self._reply_to = text
        self._reply_lbl.text = ("[color=" + MUTED + "]Ответ:[/color] "
                                + esc(q))
        self._reply_bar.height = dp(30)
        self._reply_bar.opacity = 1

    def _cancel_reply(self, *a):
        self._reply_to = None
        try:
            self._reply_bar.height = dp(0)
            self._reply_bar.opacity = 0
        except AttributeError:
            pass

    # ------------------------- v3.4.11: живой статус (я печатаю/пишу ГС/файл)

    def _live_pulse(self, st):
        key = self.active_key
        if not key:
            return
        sess = self.backend.sessions.get(key)
        if sess is None or not sess.online:
            return
        self._live_state = st
        self.backend._live_send(key, st)
        if getattr(self, "_live_ev", None) is None:
            self._live_ev = Clock.schedule_interval(self._live_tick, 4.0)

    def _live_tick(self, dt):
        st = getattr(self, "_live_state", None)
        key = self.active_key
        if st is None or not key:
            return
        self.backend._live_send(key, st)

    def _live_stop(self):
        self._live_state = None
        ev = getattr(self, "_live_ev", None)
        if ev is not None:
            ev.cancel()
        self._live_ev = None

    def _on_text_changed(self, instance, value):
        if (getattr(self, "_vm_rec", None) is not None
                or getattr(self, "_vmv", None) is not None):
            return
        if value:
            self._live_pulse("typing")
        else:
            self._live_stop()
        self._update_send_face()

    # ------------------------------------ v3.5.21: адаптивная кнопка
    # отправки/микрофона. v3.5.26 — hold + переключение: поле пустое —
    # кнопка «ГС», зажал — запись голосового, отпустил — стоп и
    # отправка; короткий тап — лицо меняется на «Кружок», зажал
    # «Кружок» — камера пишет видео (до 15 с), отпустил — GIF уходит
    # как файл. В поле текст — всегда кнопка «Отправить».

    def _vm_ind_btn(self):
        """Кнопка-индикатор записи: адаптивная (send_btn) или левый микрофон."""
        if getattr(self, "_vm_from_send", False):
            return getattr(self, "send_btn", None)
        return (getattr(self, "_vm_mic_btn", None)
                or getattr(self, "send_btn", None))

    def _update_send_face(self):
        """Лицо адаптивной кнопки (v3.5.26, три состояния): в поле
        текст — кнопка «Отправить» («"»"»); поле пустое — «ГС»
        (микрофон) либо «Кружок» (камера) по _send_mic_mode. Во время
        записи лицо не трогаем — там счётчик секунд."""
        btn = getattr(self, "send_btn", None)
        if (btn is None or getattr(self, "_vm_rec", None) is not None
                or getattr(self, "_vmv", None) is not None):
            return
        if self.msg_input.text.strip():
            btn.text = "»"
            _set_icon_a(btn, 0.0)
            return
        btn.text = ""
        _set_icon_a(btn, 1.0)
        kind = "cam" if getattr(self, "_send_mic_mode", False) \
            else "mic"
        if getattr(btn, "_icon_kind", None) != kind:
            btn._icon_kind = kind
            red = getattr(btn, "_icon_redraw", None)
            if red is not None:
                red()

    def _send_btn_press(self):
        """v3.5.26: вернулись к hold-режиму. press планирует
        _mic_hold_fire через 0.35 с: держат — зажатие срабатывает
        (запись ГС или кружка), короткий тап обрабатывается в
        on_release как переключение лица."""
        self._mic_held = False
        ev = getattr(self, "_mic_press_ev", None)
        if ev is not None:
            ev.cancel()
        self._mic_press_ev = Clock.schedule_once(
            self._mic_hold_fire, 0.35)

    def _mic_hold_fire(self, dt):
        """v3.5.26: кнопку держат дольше 0.35 с — начинаем запись.
        Лицо «ГС» — запись голосового, лицо «Кружок» — запись видео
        с камеры."""
        self._mic_press_ev = None
        if (getattr(self, "_vm_rec", None) is not None
                or getattr(self, "_vmv", None) is not None):
            return
        if self.msg_input.text.strip():
            return
        self._mic_held = True
        if getattr(self, "_send_mic_mode", False):
            self._vmv_start()
        else:
            self._vm_from_send = True
            self.start_voice_rec()
            if getattr(self, "_vm_rec", None) is None:
                # старт не состоялся (пир офлайн и т.п.) — не портим
                # маршрутизацию
                self._vm_from_send = False

    def _send_btn_release(self):
        """v3.5.26: hold + переключение. Держали — отпустили: стоп
        записи (ГС или кружок) и отправка. Короткий тап при пустом
        поле — смена лица «ГС» <-> «Кружок». В поле текст — отправка
        сообщения."""
        ev = getattr(self, "_mic_press_ev", None)
        if ev is not None:
            ev.cancel()
        self._mic_press_ev = None
        if getattr(self, "_vm_rec", None) is not None:
            if getattr(self, "_vm_from_send", False):
                # отпустили — стоп записи и отправка голосового
                self.stop_voice_rec()
            # запись не с adaptive-кнопки — её не трогаем
            return
        if getattr(self, "_vmv", None) is not None:
            # отпустили «Кружок» — стоп записи и отправка GIF
            self._vmv_stop_send()
            return
        if self._mic_held:
            self._mic_held = False
            return
        if self.msg_input.text.strip():
            self.try_send()
            return
        # короткий тап при пустом поле — переключаем лицо ГС <-> Кружок
        self._send_mic_mode = not getattr(self, "_send_mic_mode", False)
        self._update_send_face()

    # ------------------------------------------------ v2.7.0: ГС

    def start_voice_rec(self, *a):
        """Зажали кнопку ГС — пошла запись (отпустили — стоп и отправка)."""
        if getattr(self, "_vm_rec", None) is not None:
            return
        key = self.active_key
        sess = self.backend.sessions.get(key) if key else None
        if sess is None or not sess.online:
            self.set_conn("Собеседник не подключён — ГС не записать", "warn")
            return
        st = {"stop": False, "pcm": b"", "dur": 0.0, "err": "",
              "key": key, "t0": time.time(), "thr": None}
        thr = threading.Thread(target=vm_record_worker, args=(st,),
                               name="hy-vm-record", daemon=True)
        st["thr"] = thr
        self._vm_rec = st
        thr.start()
        ind = self._vm_ind_btn()
        if ind is not None:
            ind.text = "||"
            _set_icon_a(ind, 0.0)
        self._vm_tick_ev = Clock.schedule_interval(self._vm_tick, 0.3)
        self._live_pulse("rec")

    def _vm_tick(self, dt):
        st = getattr(self, "_vm_rec", None)
        if st is None:
            return
        btn = self._vm_ind_btn()
        if btn is not None:
            btn.text = "%d c" % int(time.time() - st["t0"])

    def stop_voice_rec(self, *a):
        """Отпустили кнопку — стоп записи и отправка."""
        st = getattr(self, "_vm_rec", None)
        if st is None:
            return
        self._vm_rec = None
        self._live_stop()
        ev = getattr(self, "_vm_tick_ev", None)
        if ev is not None:
            ev.cancel()
        btn = self._vm_ind_btn()
        if btn is not None:
            btn.text = ""
            _set_icon_a(btn, 1.0)
        self._vm_from_send = False
        self._update_send_face()
        st["stop"] = True
        thr = st.get("thr")
        if thr is not None:
            thr.join(timeout=2.0)
        pcm = st.get("pcm") or b""
        dur = st.get("dur") or (time.time() - st["t0"])
        if st.get("err"):
            self.set_conn(st["err"], "bad")
            return
        if not pcm or dur < VM_MIN_SEC:
            self.set_conn("Слишком коротко — ГС не отправлено", "warn")
            return
        # DSP как в звонке: чистим гул, выравниваем громкость, мягкий клип
        try:
            pcm = HighPassFilter(rate=VM_RATE, cutoff=80.0).process(pcm)
            pcm = AGC().process(pcm)
            pcm = soft_clip(pcm)
        except Exception:
            pass
        self.backend.send_voice_msg(st["key"], pcm, dur)

    # ------------------------------------------------ v3.5.26: кружок

    def _vmv_start(self):
        """Зажали «Кружок» — пишем видео с камеры (JPEG-кадры, до 15 с)."""
        if getattr(self, "_vmv", None) is not None:
            return
        if getattr(self, "call", None) is not None:
            self.set_conn("Камера занята звонком — кружок не записать",
                          "warn")
            return
        key = self.active_key
        sess = self.backend.sessions.get(key) if key else None
        if sess is None or not sess.online:
            self.set_conn("Собеседник не подключён — кружок не записать",
                          "warn")
            return
        st = {"stop": False, "jpeg": [], "err": "", "t0": time.time(),
              "key": key, "thr": None}
        thr = threading.Thread(target=self._vmv_worker, args=(st,),
                               name="hy-vmv-rec", daemon=True)
        st["thr"] = thr
        self._vmv = st
        thr.start()
        # v3.5.30: параллельная запись звука кружка с микрофона — потом
        # дописываем в файл GIF как хвост HYA1+wav
        st_a = {"stop": False, "pcm": b"", "dur": 0.0, "err": "",
                "key": key, "t0": time.time(), "thr": None}
        thr_a = threading.Thread(target=vm_record_worker, args=(st_a,),
                                 name="hy-vmv-aud", daemon=True)
        st_a["thr"] = thr_a
        self._vmv_aud = st_a
        thr_a.start()
        btn = getattr(self, "send_btn", None)
        if btn is not None:
            btn.text = "||"
            _set_icon_a(btn, 0.0)
        self._vmv_ev = Clock.schedule_interval(self._vmv_tick, 0.3)

    def _vmv_tick(self, dt):
        st = getattr(self, "_vmv", None)
        if st is None:
            return
        btn = getattr(self, "send_btn", None)
        if btn is not None:
            btn.text = "%d c" % int(time.time() - st["t0"])
        if time.time() - st["t0"] >= VMV_MAX_SEC:
            # лимит 15 с — сами останавливаемся и отправляем
            self._vmv_stop_send()

    def _vmv_worker(self, st):
        """Поток записи кружка: кадры JPEG с камеры в st["jpeg"] (10 к/с,
        JPEG q70, лимит VMV_MAX_FRAMES/VMV_MAX_SEC)."""
        cam = None
        try:
            pf = ""
            try:
                from kivy.utils import platform as _pf
                pf = _pf or ""
            except Exception:
                pass
            grab = None
            if pf == "android":
                cam, grab = _vmv_cam_open_android()
            else:
                try:
                    import cv2
                except Exception:
                    st["err"] = "cv2 недоступен — кружок не записать"
                    return
                for be in (cv2.CAP_DSHOW, cv2.CAP_MSMF, cv2.CAP_ANY):
                    try:
                        cam = cv2.VideoCapture(be)
                    except Exception:
                        cam = None
                    if cam is not None and cam.isOpened():
                        break
                    cam = None
                if cam is None:
                    st["err"] = "Камера недоступна — кружок не записать"
                    return
                try:
                    cam.set(cv2.CAP_PROP_FRAME_WIDTH, VID_W)
                    cam.set(cv2.CAP_PROP_FRAME_HEIGHT, VID_H)
                except Exception:
                    pass

                def grab():
                    ok, fr = cam.read()
                    if not ok:
                        return None
                    try:
                        return cv2.imencode(
                            ".jpg", fr,
                            [int(cv2.IMWRITE_JPEG_QUALITY), 70])[1].tobytes()
                    except Exception:
                        return None
            n = 0
            t0 = time.time()
            while (not st["stop"] and n < VMV_MAX_FRAMES
                   and time.time() - t0 < VMV_MAX_SEC + 1.0):
                data = None
                try:
                    data = grab()
                except Exception:
                    data = None
                if data and len(data) > 100:
                    st["jpeg"].append(data)
                    n += 1
                time.sleep(0.1)
        except Exception:
            st["err"] = "Камера недоступна — кружок не записать"
        finally:
            if cam is not None:
                try:
                    cam.release()
                except Exception:
                    pass

    def _vmv_stop_send(self):
        """Отпустили «Кружок» — стоп записи и отправка GIF как файла."""
        st = getattr(self, "_vmv", None)
        if st is None:
            return
        self._vmv = None
        ev = getattr(self, "_vmv_ev", None)
        if ev is not None:
            ev.cancel()
        self._vmv_ev = None
        btn = getattr(self, "send_btn", None)
        if btn is not None:
            btn.text = ""
            _set_icon_a(btn, 1.0)
        self._update_send_face()
        st["stop"] = True
        thr = st.get("thr")
        # v3.5.30: стоп параллельной записи звука кружка
        pcm_a = b""
        st_a = getattr(self, "_vmv_aud", None)
        self._vmv_aud = None
        if st_a is not None:
            st_a["stop"] = True
            thr_a = st_a.get("thr")
            if thr_a is not None:
                thr_a.join(timeout=2.0)
            if not st_a.get("err"):
                pcm_a = st_a.get("pcm") or b""

        def _fin():
            if thr is not None:
                thr.join(timeout=3.0)
            if st.get("err"):
                Clock.schedule_once(
                    lambda *a: self.set_conn(st["err"], "bad"), 0)
                return
            jpegs = st.get("jpeg") or []
            dur = time.time() - st["t0"]
            if len(jpegs) < 2 or dur < VM_MIN_SEC:
                Clock.schedule_once(
                    lambda *a: self.set_conn(
                        "Слишком коротко — кружок не отправлен", "warn"), 0)
                return
            base = os.path.join(FILE_DIR, "circle_%d" % int(time.time()))
            out = vmv_build_gif(jpegs, base)
            if out is None:
                Clock.schedule_once(
                    lambda *a: self.set_conn(
                        "Не удалось собрать кружок", "warn"), 0)
                return
            circle_attach_audio(out, pcm_a)   # v3.5.30: звук кружка
            Clock.schedule_once(
                lambda *a: self._vmv_offer(st["key"], out), 0)

        threading.Thread(target=_fin, name="hy-vmv-fin",
                         daemon=True).start()

    def _vmv_offer(self, key, path):
        """Отправляем готовый GIF-кружок как файл (дальше — как обычный
        файл: фото-карточка в чате, тап — фуллскрин)."""
        try:
            self.backend.offer_file(key, path)
            self.set_conn("Кружок отправлен", "ok")
        except Exception:
            traceback.print_exc()
            self.set_conn("Кружок не отправлен", "bad")

    def play_voice_msg(self, ts, speed=1.0, pos=0.0):
        """Играем ГС с диска (speed 1x/1.5x/2x, старт с pos 0..1).
        Возвращает True, если воспроизведение начато."""
        prev = getattr(self, "_vm_play", None)
        if prev is not None:
            prev["st"]["stop"] = True
            thr = prev.get("thr")
            if thr is not None:
                thr.join(timeout=1.0)
            self._vm_play = None
        data = vm_read_wav(ts)
        if not data:
            self.set_conn("Файл ГС не найден на этом устройстве", "warn")
            return False
        # v3.5.53: сразу сеем st["pos"] = pos0 — иначе worker обновит pos
        # только после первого блокирующего write (~100 мс), а тик визуала
        # в этот промежуток видит pos==0.0 (см. _vm_update в design.py)
        _p0 = max(0.0, min(1.0, float(pos or 0.0)))
        st = {"stop": False, "data": data, "err": "", "pos": _p0, "thr": None,
              "speed": max(1.0, min(2.0, float(speed or 1.0))),
              "pos0": _p0, "seek": None}

        # v3.1.7: ошибки воспроизведения больше не молчат — показываем статус
        def _run():
            vm_play_worker(st)
            if st.get("err"):
                Clock.schedule_once(
                    lambda dt: self.set_conn(st["err"], "warn"), 0)

        thr = threading.Thread(target=_run, name="hy-vm-play", daemon=True)
        st["thr"] = thr
        self._vm_play = {"ts": ts, "st": st, "thr": thr}
        thr.start()
        return True

    def stop_voice_play(self):
        """Остановить текущее воспроизведение ГС (если играет)."""
        prev = getattr(self, "_vm_play", None)
        if prev is None:
            return False
        prev["st"]["stop"] = True
        thr = prev.get("thr")
        if thr is not None:
            thr.join(timeout=1.0)
        self._vm_play = None
        return True

    # ------------------------------------------------ v3.2.4: файлы

    def open_file_picker(self):
        """Выбор файла для отправки (ПК: диски/домашняя; Android: Download)."""
        if self.modal_open:
            return
        key = self.active_key
        sess = self.backend.sessions.get(key) if key else None
        if sess is None or not sess.online:
            self.set_conn("Собеседник не подключён — файл не отправить",
                          "warn")
            return
        self._live_pulse("file")
        # v3.5.43: на Android — системный SAF-диалог (ACTION_OPEN_DOCUMENT).
        # Scoped storage Android 11+ прячет файлы общего хранилища от обычного
        # listdir (Kivy-FileChooser показывает только папки), а SAF даёт доступ
        # к любому файлу, который пользователь выберет сам. Выбранный файл
        # копируем в кэш приложения и дальше шлём как обычный файл с диска.
        try:
            from kivy.utils import platform as _plat
        except Exception:
            _plat = ""
        if _plat == "android":
            self._android_pick_file()
            return
        # v3.5.44: на ПК сначала открываем СИСТЕМНЫЙ диалог ОС (настоящий проводник
        # Windows / zenity в Linux), как просил пользователь; Kivy-выборщик остаётся
        # запасным вариантом, если системного диалога нет.
        native = self._native_pick_file()
        if native == "__cancel__":
            self.set_conn("Файл не выбран", "warn")
            return
        if native:
            try:
                size = os.path.getsize(native)
            except Exception as e:
                self.set_conn("Файл недоступен: " + repr(e)[:60], "warn")
                return
            self._file_confirm_ui(native, size)
            return
        # v3.5.43: ПК — строительство диалога больше не может уронить приложение:
        # любой сбой внутри FileChooser раньше гасил процесс молча (exe без
        # консоли). Теперь вместо краха — понятное сообщение с текстом ошибки.
        try:
            start = os.path.expanduser("~")
            for cand in (os.path.expanduser("~/Downloads"),
                         "/storage/emulated/0/Download",
                         "/storage/emulated/0/DCIM/Camera",
                         "/storage/emulated/0/Pictures",
                         os.path.expanduser("~/Documents"),
                         os.path.expanduser("~")):
                if cand and os.path.isdir(cand):
                    start = cand
                    break
            from kivy.uix.filechooser import FileChooserListView
            fc = FileChooserListView(path=start, size_hint=(1, None),
                                     height=dp(300))
        except Exception as e:
            traceback.print_exc()
            self.set_conn("Не удалось открыть выбор файлов: " + repr(e)[:80],
                          "bad")
            return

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
            places = [d for d in ("/storage/emulated/0/Download",
                                  "/storage/emulated/0/DCIM/Camera",
                                  "/storage/emulated/0/Pictures")
                      if os.path.isdir(d)]
        for dr in places:
            short = dr.rstrip("/\\")
            label = short if (len(short) == 2 and short[1] == ":") \
                else (os.path.basename(short) or short)
            nav.add_widget(self._nav_btn(label, FIELD,
                                         lambda i, q=dr: _go(q)))
        row = BoxLayout(size_hint_y=None, height=dp(48), spacing=dp(8))
        row.add_widget(self._modal_btn("Выбрать", ACCENT_BTN,
                                       lambda i: self._file_confirm(fc)))
        row.add_widget(self._modal_btn("Закрыть", GRAY_BTN,
                                       lambda i: self.close_modal()))
        self._show_modal("Отправить файл", [hnav, fc, row])

    def _file_confirm(self, fc):
        """Подтверждение: имя, вес, расширение -> Отправить/Отмена."""
        sel = list(getattr(fc, "selection", []) or [])
        if not sel:
            self.set_conn("Файл не выбран", "warn")
            return
        path = sel[0]
        if not os.path.isfile(path):
            self.set_conn("Это папка, а не файл", "warn")
            return
        try:
            size = os.path.getsize(path)
        except Exception as e:
            self.set_conn("Файл недоступен: " + repr(e)[:60], "warn")
            return
        self._file_confirm_ui(path, size)

    def _file_confirm_ui(self, path, size):
        """v3.5.43: общий экран подтверждения (файл с диска и из SAF-пикера)."""
        if size > FILE_MAX:
            self.set_conn("Файл больше %s — не отправить"
                          % human_size(FILE_MAX), "warn")
            return
        name = os.path.basename(path)
        ext = os.path.splitext(name)[1].lower().lstrip(".") or "без расш."
        info = status_label()
        info.color = TXT
        info.text = ("[b][color=" + FG + "]" + esc(name) + "[/color][/b]\n"
                     "Размер: " + human_size(size) + "   ·   Тип: " + ext)
        row = BoxLayout(size_hint_y=None, height=dp(48), spacing=dp(8))
        row.add_widget(self._modal_btn("Отправить", ACCENT_BTN,
                                       lambda i: self._file_send(path)))
        row.add_widget(self._modal_btn("Отмена", GRAY_BTN,
                                       lambda i: self.close_modal()))
        self._show_modal("Отправить файл?", [info, row])

    def _native_pick_file(self, title="Выбрать файл", imgfilter=False):
        """v3.5.44: системный диалог выбора файла на ПК (нативный проводник ОС).
        v3.5.56: title/imgfilter — заголовок и фильтр изображений (для аватара).

        Возвращает путь, "__cancel__" (пользователь отказался) или None (системного
        диалога нет — тогда вызывающий код откроет Kivy-выборщик).
        """
        try:
            from kivy.utils import platform as _plat
        except Exception:
            _plat = ""
        if _plat == "win":
            try:
                return self._win_pick_file(title=title, imgfilter=imgfilter)
            except Exception:
                traceback.print_exc()
                return None
        if _plat == "linux":
            try:
                import subprocess
                cmd = ["zenity", "--file-selection", "--title=" + title]
                if imgfilter:
                    cmd.append("--file-filter=Изображения | *.jpg *.jpeg *.png "
                               "*.gif *.webp *.bmp")
                r = subprocess.run(cmd,
                                   capture_output=True, text=True, timeout=3600)
                p = (r.stdout or "").strip()
                if r.returncode == 0 and p:
                    return p
                if r.returncode == 1:
                    return "__cancel__"   # пользователь закрыл диалог
                return None
            except Exception:
                return None
        return None

    def _win_pick_file(self, title="Выбрать файл для отправки", imgfilter=False):
        """v3.5.44: Windows — диалог «Открыть» из comdlg32 (тот самый проводник).
        v3.5.56: title/imgfilter — заголовок и фильтр изображений (для аватара).

        Чистый ctypes, без сторонних пакетов. Блокирует поток UI до закрытия
        диалога — это нормальное поведение модального окна."""
        import ctypes
        from ctypes import wintypes

        class OPENFILENAMEW(ctypes.Structure):
            _fields_ = [
                ("lStructSize", wintypes.DWORD),
                ("hwndOwner", wintypes.HWND),
                ("hInstance", wintypes.HINSTANCE),
                ("lpstrFilter", wintypes.LPCWSTR),
                ("lpstrCustomFilter", wintypes.LPWSTR),
                ("nMaxCustFilter", wintypes.DWORD),
                ("nFilterIndex", wintypes.DWORD),
                ("lpstrFile", wintypes.LPWSTR),
                ("nMaxFile", wintypes.DWORD),
                ("lpstrFileTitle", wintypes.LPWSTR),
                ("nMaxFileTitle", wintypes.DWORD),
                ("lpstrInitialDir", wintypes.LPCWSTR),
                ("lpstrTitle", wintypes.LPCWSTR),
                ("Flags", wintypes.DWORD),
                ("nFileOffset", wintypes.WORD),
                ("nFileExtension", wintypes.WORD),
                ("lpstrDefExt", wintypes.LPCWSTR),
                ("lCustData", wintypes.LPVOID),
                ("lpfnHook", wintypes.LPVOID),
                ("lpTemplateName", wintypes.LPCWSTR),
            ]

        OFN_EXPLORER = 0x00080000
        OFN_FILEMUSTEXIST = 0x00001000
        OFN_HIDEREADONLY = 0x00000004
        OFN_NOCHANGEDIR = 0x00000008

        # v3.5.45: диалог открывается в ОТДЕЛЬНОМ потоке. Раньше GetOpenFileNameW
        # крутил модальное окно прямо в потоке рендера Kivy (SDL/GL) — у части
        # машин это роняло exe при нажатии «Файл». Паттерн «диалог в worker-потоке»
        # штатный: диалог живёт в своём message loop, UI-поток просто ждёт результат.
        res = [None]
        ev = threading.Event()

        def _dlg():
            try:
                buf = ctypes.create_unicode_buffer(32768)
                start = os.path.expanduser("~")
                for cand in (os.path.expanduser("~/Downloads"),
                             os.path.expanduser("~/Documents"), start):
                    if os.path.isdir(cand):
                        start = cand
                        break
                fn = OPENFILENAMEW()
                fn.lStructSize = ctypes.sizeof(OPENFILENAMEW)
                if imgfilter:
                    # v3.5.56: для аватара — сразу фильтр картинок (проводник сам
                    # прячет всё остальное), «Все файлы» остаются в списке фильтров
                    fn.lpstrFilter = ("Изображения\0*.jpg;*.jpeg;*.png;*.gif;"
                                      "*.webp;*.bmp\0Все файлы\0*.*\0\0")
                else:
                    fn.lpstrFilter = "Все файлы\0*.*\0\0"
                fn.lpstrFile = ctypes.cast(buf, wintypes.LPWSTR)
                fn.nMaxFile = len(buf)
                fn.lpstrInitialDir = start
                fn.lpstrTitle = title
                fn.Flags = (OFN_EXPLORER | OFN_FILEMUSTEXIST
                            | OFN_HIDEREADONLY | OFN_NOCHANGEDIR)
                ok = ctypes.windll.comdlg32.GetOpenFileNameW(ctypes.byref(fn))
                if ok:
                    res[0] = buf.value or None
                # 0 без кода ошибки (CommDlgExtendedError() == 0) = «Отмена»
                elif ctypes.windll.comdlg32.CommDlgExtendedError() == 0:
                    res[0] = "__cancel__"
            except Exception:
                traceback.print_exc()
                res[0] = None
            finally:
                ev.set()

        threading.Thread(target=_dlg, name="hy-filedlg",
                         daemon=True).start()
        ev.wait(timeout=3600.0)
        return res[0]

    def _android_pick_file(self):
        """v3.5.43: системный диалог Android (SAF, ACTION_OPEN_DOCUMENT).
        Scoped storage (Android 11+) прячет файлы от Kivy-FileChooser — видны
        только папки. SAF работает на всех версиях: пользователь выбирает файл
        сам, мы копируем его в кэш приложения и шлём как обычный файл."""
        try:
            from hearyou.audio import _JavaBytes, _jni
            autoclass, ja = _jni()
            import android.activity as _aact
        except Exception as e:
            self.set_conn("Выбор файла недоступен: " + str(e)[:60], "bad")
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
        it.setType("*/*")
        it.addCategory(Intent.CATEGORY_OPENABLE)

        def _res(req, res_code, data):
            try:
                _aact.unbind(on_activity_result=_res)
            except Exception:
                pass
            if res_code != -1 or data is None:
                self.set_conn("Файл не выбран", "warn")
                return
            self.set_conn("Читаю файл…", "")
            threading.Thread(target=self._saf_copy_worker,
                             args=(autoclass, ja, activity, data.getData()),
                             name="hy-saf-copy", daemon=True).start()

        _aact.bind(on_activity_result=_res)
        try:
            activity.startActivityForResult(it, 4244)
        except Exception as e:
            traceback.print_exc()
            try:
                _aact.unbind(on_activity_result=_res)
            except Exception:
                pass
            self.set_conn("Диалог выбора не открылся: " + str(e)[:60], "bad")

    def _saf_copy_worker(self, autoclass, ja, activity, uri):
        """v3.5.43: копия content:// URI в кэш приложения (в фоне), затем
        стандартное подтверждение отправки. Имя файла — из OpenableColumns."""
        try:
            from hearyou.audio import _JavaBytes
            jb = _JavaBytes(autoclass, ja)
            resolver = activity.getContentResolver()
            name = None
            src_size = -1   # v3.5.50: заявленный размер документа (для проверки копии)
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
            name = os.path.basename(str(name or ""))[:80] or "file"
            cache = str(activity.getCacheDir().getAbsolutePath())
            out_dir = os.path.join(cache, "pick")
            os.makedirs(out_dir, exist_ok=True)
            out_path = os.path.join(out_dir, name)
            def _copy_java():
                # v3.5.51: копия ВСЁМИ СИЛАМИ Java — FileChannel.transferFrom.
                # Раньше байты шли через JNI в Python (inp.read в jarray +
                # jb.captured), и именно это звено выдавало битые файлы
                # телефон -> ПК на части прошивок (sha256 offer'а считался по
                # той же битой копии, приёмник её пропускал). Теперь поток
                # content:// переливается в файл самим Android (Channels +
                # FileChannel), Python трогает только готовый файл с диска
                # (размер и sha256). Работает с API 1.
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

            def _copy_once():
                # v3.5.51: основной путь — чисто Java (_copy_java); старый
                # pyjnius-путь оставлен как запасной, если автоклассы каналов
                # недоступны (практически невозможно, Channels есть с API 1).
                try:
                    return _copy_java()
                except Exception:
                    traceback.print_exc()
                # v3.5.50: читаем с 3 повторами и сверяем размер с заявленным.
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

            _copy_once()
            size = os.path.getsize(out_path)
            if src_size >= 0 and size != src_size:
                # размер не сошёлся — одна повторная копия, потом честная ошибка
                _copy_once()
                size = os.path.getsize(out_path)
                if size != src_size:
                    raise IOError("копия %d из %d байт — источник не читается"
                                  % (size, src_size))
            Clock.schedule_once(
                lambda dt, p=out_path, s=size: self._file_confirm_ui(p, s))
        except Exception as e:
            traceback.print_exc()
            Clock.schedule_once(
                lambda dt, m="Файл не скопировался: " + str(e)[:60]:
                    self.set_conn(m, "bad"))

    def _file_send(self, path):
        self.close_modal()
        self.backend.offer_file(self.active_key, path)

    def _on_dropfile(self, win, path):
        """v3.5.2: файл перетащили из проводника на окно — отправляем в
        активный чат. Только ПК (on_dropfile на Android не приходит)."""
        try:
            if isinstance(path, (bytes, bytearray)):
                path = os.fsdecode(bytes(path))
            path = str(path).strip()
        except Exception:
            return
        if not path or self.call_open or self.modal_open:
            return
        if not self.active_key:
            self.set_conn("Сначала откройте чат", "warn")
            return
        if not os.path.isfile(path):
            self.set_conn("Это папка, а не файл", "warn")
            return
        try:
            size = os.path.getsize(path)
        except Exception:
            return
        if size > FILE_MAX:
            self.set_conn("Файл больше %s — не отправить"
                          % human_size(FILE_MAX), "warn")
            return
        try:
            self.backend.offer_file(self.active_key, path)
        except Exception as e:
            traceback.print_exc()
            self.set_conn("Не удалось отправить: " + repr(e)[:70], "bad")
            return
        self.set_conn("Отправка: " + os.path.basename(path), "ok")

    def file_btn_tap(self, ts, mine):
        """Кнопка в файловом пузыре: активная передача — отмена, иначе открыть."""
        be = self.backend
        fid = file_fid(ts)
        st = be.file_tx.get(fid) or be.file_rx.get(fid)
        if st is not None and st.get("state") in ("wait", "tx", "sent", "rx"):
            be.file_cancel(fid)
            return
        # v3.5.33: упавшая/отменённая передача — «Повторить» (тот же fid:
        # приёмник продолжит с того, что уже скачал)
        if (mine and st is not None
                and st.get("state") in ("fail", "cancel", "reject")
                and be.retry_file(fid)):
            self.set_conn("Повторная отправка файла…", "")
            return
        self.open_file_view(ts)

    def open_file_view(self, ts):
        path, name = self._file_meta_for(ts)
        if not path or not os.path.exists(path):
            self.set_conn("Файл не найден на этом устройстве", "warn")
            return
        ext = os.path.splitext(name)[1].lower()
        if ext in FILE_IMG_EXT:
            self._show_image_viewer(path, name)
        elif ext in FILE_MEDIA_EXT:
            self._show_media_player(path, name, ext)
        else:
            self._file_open_external(path, name, ext)

    def _file_meta_for(self, ts):
        """Путь и имя файла по ts строки (в т.ч. после перезапуска)."""
        be = self.backend
        fid = file_fid(ts)
        st = be.file_tx.get(fid) or be.file_rx.get(fid)
        if st is not None:
            if "path" in st:
                return st["path"], st["name"]
            # v3.5.52: ищем в обоих хранилищах (общее/приватное)
            return file_find_local(st["ts"], st["name"]), st["name"]
        for sess in be.sessions.values():
            sess.ensure_loaded()
            for row in sess.messages:
                if (len(row) > 3 and abs(_row_ts(row) - ts) < 0.002
                        and str(row[0]).startswith(FILE_PREFIX)):
                    name = file_parse(row[0])[0]
                    if not name:
                        return "", ""
                    if row[1]:
                        sent = load_json(FILE_SENT_PATH, {}).get(str(fid), "")
                        return sent, name
                    # v3.5.52: ищем в обоих хранилищах (общее/приватное)
                    return file_find_local(ts, name), name
        return "", ""

    def _show_image_viewer(self, path, name):
        """Просмотр картинки внутри чата (модальное окно)."""
        # v3.5.29: GIF не отдаём Kivy-загрузчику (модалка Img(source=gif) —
        # белый экран + [ERROR] [Image] Error loading *.gif в логе) — сразу
        # фуллскрин с нашим GIF-плеером
        if str(path).lower().endswith(".gif"):
            self.close_modal()
            self._img_open_full(path)
            return
        try:
            from kivy.uix.image import Image as Img
            img = Img(source=path, fit_mode="contain", size_hint=(1, None),
                      height=dp(300))
        except Exception:
            self.set_conn("Не удалось открыть изображение", "bad")
            return
        row = BoxLayout(size_hint_y=None, height=dp(48), spacing=dp(8))
        row.add_widget(self._modal_btn("Закрыть", GRAY_BTN,
                                       lambda i: self.close_modal()))
        self._show_modal(name[:40], [img, row])

    def _show_media_player(self, path, name, ext):
        """v3.4.16: встроенный плеер видео/аудио прямо в чате.
        Нет видеопровайдера (ffpyplayer не установлен) — системное открытие.
        v3.5.35: аудио (mp3/m4a/...) выделено в свой плеер _show_audio_player —
        Kivy VideoPlayer для аудио-only файлов не работает вообще (см. там)."""
        if ext in FILE_AUD_EXT:
            self._show_audio_player(path, name, ext)
            return
        try:
            if not _VIDEO_OK:
                raise ImportError("no video provider (ffpyplayer)")
            from kivy.uix.videoplayer import VideoPlayer
            vp = VideoPlayer(source=path, state="play",
                             size_hint=(1, None),
                             height=dp(120) if ext in FILE_AUD_EXT else dp(280))
        except Exception:
            self._file_open_external(path, name, ext)
            return
        row = BoxLayout(size_hint_y=None, height=dp(48), spacing=dp(8))
        row.add_widget(self._modal_btn("Открыть системно", GRAY_BTN,
                                       lambda i: (self._media_stop(vp),
                                                  self.close_modal(),
                                                  self._file_open_external(
                                                      path, name, ext))))
        row.add_widget(self._modal_btn("Закрыть", ACCENT_BTN,
                                       lambda i: (self._media_stop(vp),
                                                  self.close_modal())))
        self._show_modal(name[:40], [vp, row])

    def _audio_stop(self):
        """v3.5.35: остановить встроенный аудио-плеер — снять тик Clock и
        закрыть декодер ffpyplayer. Вызывается из close_modal и по eof."""
        ev = getattr(self, "_audio_ev", None)
        if ev is not None:
            try:
                ev.cancel()
            except Exception:
                pass
            self._audio_ev = None
        pl = getattr(self, "_audio_pl", None)
        if pl is not None:
            self._audio_pl = None
            try:
                pl.set_pause(True)
            except Exception:
                pass
            try:
                pl.close_player()
            except Exception:
                pass

    def _show_audio_player(self, path, name, ext):
        """v3.5.35: встроенный аудио-плеер (mp3/m4a/aac/ogg/flac/wav) на
        ffpyplayer MediaPlayer. Kivy VideoPlayer для аудио-only файлов сломан:
        видеопотока нет, texture никогда не байндится, _play_started не
        срабатывает, и в контейнере навсегда остаётся VideoPlayerPreview,
        который грузит mp3 как картинку ([ERROR] [Image] Error loading ...mp3).
        Плеер: кнопка пауза/плей, перемотка слайдером, время «1:23 / 3:45»,
        конец трека — авто-стоп. Нет ffpyplayer — системное открытие."""
        try:
            if not _VIDEO_OK:
                raise ImportError("no ffpyplayer")
            from ffpyplayer.player import MediaPlayer
        except Exception:
            self._file_open_external(path, name, ext)
            return
        self._audio_stop()  # прежний трек ещё играет — гасим
        try:
            pl = MediaPlayer(path, ff_opts={"paused": False})
        except Exception:
            self._file_open_external(path, name, ext)
            return
        dur = 0.0
        try:
            dur = float(pl.get_metadata().get("duration") or 0.0)
        except Exception:
            dur = 0.0

        lbl = Label(markup=True, text="0:00 / " + vm_sec_dur(dur),
                    halign="center", valign="middle",
                    color=TXT_MUTED, font_size=dp(13),
                    size_hint=(1, None), height=dp(24))
        lbl.bind(width=lambda i, w: setattr(i, "text_size", (w, None)))
        btn = RoundButton(text="II", fill=ACCENT_BTN, size_hint=(None, None),
                          size=(dp(46), dp(40)), radius=12, font_size=dp(16),
                          color=_btn_text(ACCENT_BTN))
        sld = Slider(min=0, max=max(dur, 0.1), value=0,
                     size_hint=(1, None), height=dp(28))
        srow = BoxLayout(size_hint=(1, None), height=dp(40), spacing=dp(8))
        srow.add_widget(btn)
        srow.add_widget(sld)
        state = {"pause": False, "drag": False, "prog": False}

        def _time_txt(p):
            return vm_sec_dur(p) + " / " + vm_sec_dur(dur)

        def _toggle(i):
            pl2 = self._audio_pl
            if pl2 is None:
                return
            state["pause"] = not state["pause"]
            try:
                pl2.set_pause(state["pause"])
            except Exception:
                pass
            btn.text = ">" if state["pause"] else "II"

        def _drag(i, v):
            # превью времени при перетаскивании (prog — значение выставил тик)
            if state["prog"] or not state["drag"]:
                return
            lbl.text = _time_txt(v)

        def _seek_now():
            pl2 = self._audio_pl
            if pl2 is not None:
                try:
                    pl2.seek(float(sld.value), relative=False, backward=True,
                             accurate=True)
                except Exception:
                    pass
                lbl.text = _time_txt(sld.value)

        def _down(i, touch):
            if sld.collide_point(*touch.pos):
                state["drag"] = True

        def _up(i, touch):
            if not state["drag"]:
                return
            state["drag"] = False
            if sld.collide_point(*touch.pos):
                _seek_now()

        def _tick(dt):
            pl2 = self._audio_pl
            if pl2 is None:
                self._audio_ev = None
                return False  # плеер закрыт — тик больше не нужен
            try:
                fr, val = pl2.get_frame()
            except Exception:
                return True
            if val == "eof":
                self._audio_stop()
                btn.text = ">"
                state["pause"] = False
                state["prog"] = True
                sld.value = 0
                state["prog"] = False
                lbl.text = _time_txt(0.0)
                return False
            if val == "paused":
                return True
            try:
                p = float(pl2.get_pts())
            except Exception:
                p = 0.0
            if dur > 0 and p > dur:
                p = dur
            state["prog"] = True
            sld.value = p
            state["prog"] = False
            lbl.text = _time_txt(p)

        btn.bind(on_release=_toggle)
        sld.bind(value=_drag, on_touch_down=_down, on_touch_up=_up)

        row = BoxLayout(size_hint_y=None, height=dp(48), spacing=dp(8))
        row.add_widget(self._modal_btn("Открыть системно", GRAY_BTN,
                                       lambda i: (self.close_modal(),
                                                  self._file_open_external(
                                                      path, name, ext))))
        row.add_widget(self._modal_btn("Закрыть", ACCENT_BTN,
                                       lambda i: self.close_modal()))
        self._show_modal(name[:40], [srow, lbl, row])
        # тик запускаем ПОСЛЕ _show_modal: тот вызывает close_modal(), который
        # гасит _audio_pl — иначе свежий плеер был бы убит сразу же
        self._audio_pl = pl
        self._audio_ev = Clock.schedule_interval(_tick, 0.1)

    def _media_stop(self, vp):
        """Остановить воспроизведение и отпустить декодер/текстуру."""
        try:
            vp.state = "stop"
            v = getattr(vp, "_video", None)
            if v is not None:
                v.unload()
        except Exception:
            pass

    def _file_open_external(self, path, name, ext):
        """Видео/документы: системный плеер/просмотрщик; иначе путь."""
        opened = False
        # v3.5.48: инициализируем ДО ветки Android — модалка внизу общая, без этого
        # на ПК был бы NameError.
        saved_pub = ""   # куда скопировали файл (подсказка в модалке)
        open_err = ""    # текст ошибки открытия (в модалке)
        android = False
        try:
            from jnius import autoclass
            android = True
        except Exception:
            android = False
        if not android:
            # ПК: системное открытие средствами ОС. Раньше ветка выбиралась
            # по is_phone() (размер окна) — в узком окне на ПК код пытался
            # открыть файл через pyjnius и всегда падал.
            # v3.5.55: раньше ЛЮБАЯ ошибка os.startfile молча глоталась, а
            # webbrowser.open() возвращает True почти всегда — пользователь
            # видел «Открываю: …», а ничего не происходило (выглядело как
            # «полученный .mp4 не открывается»). Теперь: честная проверка
            # существования, запасной способ Windows (cmd /c start) и РЕАЛЬНЫЙ
            # текст ошибки в модалке.
            try:
                if not os.path.exists(path):
                    open_err = "файл не найден: " + path
                elif hasattr(os, "startfile"):
                    try:
                        os.startfile(path)  # Windows
                        opened = True
                    except Exception as _e:
                        open_err = str(_e)[:120]
                        # запасной способ: ShellExecute через cmd start
                        try:
                            import subprocess
                            subprocess.Popen(["cmd", "/c", "start", "", path])
                            opened = True
                        except Exception as _e2:
                            open_err = str(_e2)[:120]
                if not opened and not open_err:
                    import subprocess
                    subprocess.Popen(["xdg-open", path])
                    opened = True
            except Exception as _e:
                open_err = str(_e)[:120]
                opened = False
            if not opened and sys.platform != "win32":
                # браузер — последний шанс ТОЛЬКО не на Windows: там он
                # «открывает» даже несуществующий file:// URL и маскирует
                # настоящую проблему
                try:
                    import webbrowser
                    opened = bool(webbrowser.open(
                        "file:///" + path.replace("\\", "/")))
                except Exception as _e:
                    open_err = str(_e)[:120]
                    opened = False
        else:
            # Android: Intent ACTION_VIEW.
            # v3.5.46: file:// на файл из приватного хранилища приложения
            # (/data/data/...) другие приложения открыть не могут — viewer
            # показывал ошибку/пустоту, что выглядело как «файл битый».
            # Сам файл при этом доходит целым (sha256 сходится).
            # Поэтому: копируем файл в MediaStore.Downloads (API 29+, вставки
            # своего приложения разрешений не требуют) и открываем content://
            # URI с FLAG_GRANT_READ_URI_PERMISSION. На старых API — прежний
            # file://-путь, при любом сбое — модалка с «Скопировать путь».
            try:
                BuildV = autoclass("android.os.Build$VERSION")
                sdk = int(BuildV.SDK_INT)
            except Exception:
                sdk = 0
            _mime = FILE_MIME.get(ext, "*/*")
            content_uri = None
            if sdk >= 29:
                try:
                    ContentValues = autoclass("android.content.ContentValues")
                    # v3.5.47: вложенный java-класс в pyjnius достаётся ТОЛЬКО
                    # через autoclass c "$". Обращение MediaStore.Downloads
                    # бросало AttributeError, откатывало на file://-путь — и
                    # файлы как не открывались, так и не открывались.
                    MediaStoreDL = autoclass(
                        "android.provider.MediaStore$Downloads")
                    ContentUris = autoclass("android.content.ContentUris")
                    Environment = autoclass("android.os.Environment")
                    act = autoclass("org.kivy.android.PythonActivity").mActivity
                    cr = act.getContentResolver()
                    _fname = os.path.basename(path)
                    _rpath = (Environment.DIRECTORY_DOWNLOADS + "/HearYou")
                    try:
                        _fsize = os.path.getsize(path)
                    except Exception:
                        _fsize = 0
                    # v3.5.55: ищем УЖЕ существующую копию (то же имя + та же
                    # папка + тот же размер). Раньше КАЖДОЕ открытие вставляло
                    # новую строку MediaStore — файл бесконечно дублировался в
                    # Загрузках при каждой попытке открыть.
                    try:
                        cur = cr.query(
                            MediaStoreDL.EXTERNAL_CONTENT_URI,
                            ["_id", "_size"],
                            "_display_name=? AND relative_path=?",
                            [_fname, _rpath], None)
                    except Exception:
                        cur = None
                    if cur is not None:
                        try:
                            while cur.moveToNext():
                                try:
                                    _id = cur.getLong(0)
                                    _sz = cur.getLong(1)
                                except Exception:
                                    continue
                                if _fsize and _sz and _sz != _fsize:
                                    continue  # имя то же, содержимое другое
                                content_uri = ContentUris.withAppendedId(
                                    MediaStoreDL.EXTERNAL_CONTENT_URI, _id)
                                break
                        finally:
                            try:
                                cur.close()
                            except Exception:
                                pass
                    if content_uri is None:
                        vals = ContentValues()
                        vals.put("_display_name", _fname)
                        vals.put("mime_type", _mime)
                        vals.put("relative_path", _rpath)
                        uri = cr.insert(MediaStoreDL.EXTERNAL_CONTENT_URI,
                                        vals)
                        if uri is not None:
                            out = cr.openOutputStream(uri)
                            try:
                                with open(path, "rb") as f:
                                    while True:
                                        _b = f.read(65536)
                                        if not _b:
                                            break
                                        out.write(_b)
                                out.flush()
                            finally:
                                try:
                                    out.close()
                                except Exception:
                                    pass
                            content_uri = uri
                except Exception:
                    traceback.print_exc()
                    content_uri = None
            if content_uri is None:
                # v3.5.48: Android < 10 — MediaStore.Downloads нет. Копируем файл
                # напрямую в Download/HearYou (нужен WRITE_EXTERNAL_STORAGE,
                # запрашиваем в main.py; на Android 10+ прямой путь запрещён
                # scoped storage — упадёт в except и оставим как есть).
                try:
                    Environment = autoclass("android.os.Environment")
                    ddir = os.path.join(
                        str(Environment.getExternalStoragePublicDirectory(
                            Environment.DIRECTORY_DOWNLOADS).getAbsolutePath()),
                        "HearYou")
                    os.makedirs(ddir, exist_ok=True)
                    dpath = os.path.join(ddir, os.path.basename(path))
                    # v3.5.55: копия уже лежит там же и того же размера — НЕ
                    # копируем заново (дублирование при каждом открытии)
                    if not (os.path.isfile(dpath)
                            and os.path.getsize(dpath)
                            == os.path.getsize(path)):
                        with open(path, "rb") as f1, open(dpath, "wb") as f2:
                            while True:
                                _b = f1.read(65536)
                                if not _b:
                                    break
                                f2.write(_b)
                    saved_pub = dpath
                except Exception:
                    traceback.print_exc()
                    saved_pub = ""
            try:
                Intent = autoclass("android.content.Intent")
                Uri = autoclass("android.net.Uri")
                it = Intent(Intent.ACTION_VIEW)
                if content_uri is not None:
                    it.setDataAndType(content_uri, _mime)
                    # FLAG_ACTIVITY_NEW_TASK | FLAG_GRANT_READ_URI_PERMISSION
                    it.addFlags(0x10000001)
                else:
                    # fallback: file://-путь — на Android < 10 это копия в
                    # Download/HearYou (чужие приложения её читают), иначе
                    # приватный путь. Android 7+ (API 24) кидает
                    # FileUriExposedException на file:// Intent — без StrictMode
                    # LAX вызов просмотрщика валит приложение.
                    if sdk >= 24:
                        StrictMode = autoclass("android.os.StrictMode")
                        VmPolicy = autoclass("android.os.StrictMode$VmPolicy")
                        StrictMode.setVmPolicy(VmPolicy.LAX)
                    it.setDataAndType(Uri.parse("file://" + (saved_pub or path)),
                                      _mime)
                    it.addFlags(0x10000001)
                autoclass("org.kivy.android.PythonActivity") \
                    .mActivity.startActivity(it)
                opened = True
            except Exception as _e:
                traceback.print_exc()
                open_err = str(_e)[:120]
                # v3.5.48: нет приложения под этот mime (ActivityNotFoundException)
                # — второй заход с "*/*", чтобы Android сам показал «Открыть с
                # помощью».
                try:
                    it2 = Intent(Intent.ACTION_VIEW)
                    it2.setDataAndType(
                        content_uri if content_uri is not None
                        else Uri.parse("file://" + (saved_pub or path)),
                        "*/*")
                    it2.addFlags(0x10000001)
                    autoclass("org.kivy.android.PythonActivity") \
                        .mActivity.startActivity(it2)
                    opened = True
                except Exception as _e2:
                    open_err = str(_e2)[:120]
                    opened = False
        if opened:
            self.close_modal()
            self.set_conn("Открываю: " + name, "ok")
            return
        from kivy.core.clipboard import Clipboard
        info = status_label()
        info.color = TXT
        txt = ("[color=" + TXT_MUTED_HEX + "]Открыть системным средством "
               "не удалось. Файл сохранён:[/color]\n"
               "[color=" + FG + "]" + esc(short_path(path)) + "[/color]")
        # v3.5.48: показываем, куда скопировали копию в Загрузках (Android < 10)
        # и реальную ошибку — по ней видно, что именно не сработало.
        if saved_pub:
            txt += ("\n[color=" + TXT_MUTED_HEX + "]Копия в Загрузках: [/color]"
                    "[color=" + FG + "]" + esc(short_path(saved_pub)) + "[/color]")
        if open_err:
            txt += "\n[color=" + WARN + "]" + esc(open_err) + "[/color]"
        info.text = txt

        def _copy(i):
            Clipboard.copy(path)
            self.set_conn("Путь скопирован", "ok")

        row = BoxLayout(size_hint_y=None, height=dp(48), spacing=dp(8))
        row.add_widget(self._modal_btn("Скопировать путь", ACCENT_BTN, _copy))
        row.add_widget(self._modal_btn("Закрыть", GRAY_BTN,
                                       lambda i: self.close_modal()))
        self._show_modal("Файл получен", [info, row])

# ----------------------------------------------------------------------
# UI: выдвижная панель
# ----------------------------------------------------------------------