#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""HEARYOU — точка входа.

Pydroid 3: открой этот файл и нажми ▶.
ПК:        python main.py
"""
import os
import traceback


def _show_fatal(exc):
    err = "".join(traceback.format_exception(type(exc), exc, exc.__traceback__))
    traceback.print_exc()
    try:
        from hearyou.common import DATA_HOME
        with open(os.path.join(DATA_HOME, "hearyou_error.txt"),
                  "w", encoding="utf-8") as fp:
            fp.write(err)
    except Exception:
        pass
    try:
        from kivy.app import App
        from kivy.core.window import Window
        from kivy.uix.label import Label
        from kivy.uix.scrollview import ScrollView

        class _FatalApp(App):
            def build(self):
                Window.clearcolor = (0.07, 0.08, 0.09, 1)
                lbl = Label(text="[color=#ff6b6b][b]HEARYOU: ОШИБКА ЗАПУСКА[/b][/color]\n\n"
                                 + err.replace("&", "&amp;").replace("<", "&lt;")
                                      .replace("[", "&lbrack;"),
                            markup=True,
                            size_hint=(1, None),
                            halign="left",
                            valign="top")
                lbl.bind(width=lambda *a: setattr(lbl, "text_size",
                                                  (lbl.width, None)))
                lbl.bind(texture_size=lambda *a: setattr(lbl, "height",
                                                         lbl.texture_size[1]))
                sv = ScrollView()
                sv.add_widget(lbl)
                return sv

        _FatalApp().run()
    except Exception:
        pass


if __name__ == "__main__":
    try:
        from hearyou.ui.app import main
    except Exception as exc:
        _show_fatal(exc)
    else:
        try:
            main()
        except Exception as exc:
            _show_fatal(exc)
