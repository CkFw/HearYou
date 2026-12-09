# ----------------------------------------------------------------------
# СЕТЬ: очередь событий
# ----------------------------------------------------------------------
# -*- coding: utf-8 -*-
# HEARYOU — очередь событий сеть → UI (потокобезопасно).


import queue
import traceback
class BusMixin:
    def post(self, fn, *args):
        self.q.put((fn, args))

    def drain(self, dt):
        while True:
            try:
                fn, args = self.q.get_nowait()
            except queue.Empty:
                return
            try:
                fn(*args)
            except Exception:
                traceback.print_exc()

# ----------------------------------------------------------------------
# СЕТЬ: librats-узел (здесь IMPORT_ERROR)
# ----------------------------------------------------------------------