# -*- coding: utf-8 -*-
"""v3.5.68: запись логов в общую папку Download через MediaStore.

Приватная папка приложения недоступна снаружи, а прямой путь
/storage/emulated/0/Download на Android 11+ (scoped storage) приложению
запрещён. MediaStore.Downloads — единственный способ положить файл в
Download БЕЗ каких-либо разрешений (API 29+), и он виден любым проводником
и по USB. Если что-то не получилось — вызывающий код просто молча пропускает.
"""
import os

_URIS = {}          # fname -> MediaStore uri (кэш на время процесса)
_MSTOR = {"ready": None}


def ms_append(fname, text):
    """Дописать text в конец Download/hearyou_logs/<fname> (MediaStore).
    Возвращает True при успехе, False если MediaStore недоступен/не вышло."""
    if _MSTOR["ready"] is False:
        return False
    try:
        from hearyou.audio import _jni
        autoclass, _ = _jni()
    except Exception:
        _MSTOR["ready"] = False
        return False
    try:
        if _MSTOR["ready"] is not True:
            autoclass("android.provider.MediaStore$Downloads")
            autoclass("android.content.ContentUris")
            autoclass("android.content.ContentValues")
            _MSTOR["ready"] = True
    except Exception:
        _MSTOR["ready"] = False
        return False
    try:
        MediaStore = autoclass("android.provider.MediaStore")
        Downloads = MediaStore.Downloads
        ContentUris = autoclass("android.content.ContentUris")
        ContentValues = autoclass("android.content.ContentValues")

        activity = autoclass("org.kivy.android.PythonActivity").mActivity
        resolver = activity.getContentResolver()

        if fname not in _URIS:
            sel = "_display_name='" + str(fname).replace("'", "") + "'"
            cur = resolver.query(Downloads.EXTERNAL_CONTENT_URI, None,
                                 sel, None, None)
            uri = None
            if cur is not None:
                try:
                    if int(cur.getCount()) > 0:
                        cur.moveToFirst()
                        _id = int(cur.getLong(
                            int(cur.getColumnIndexOrThrow("_id"))))
                        uri = ContentUris.withAppendedId(
                            Downloads.EXTERNAL_CONTENT_URI, _id)
                except Exception:
                    uri = None
                finally:
                    try:
                        cur.close()
                    except Exception:
                        pass
            if uri is None:
                vals = ContentValues()
                vals.put(MediaStore.MediaColumns.DISPLAY_NAME, str(fname))
                vals.put(MediaStore.MediaColumns.MIME_TYPE, "text/plain")
                vals.put(MediaStore.MediaColumns.RELATIVE_PATH,
                         "Download/hearyou_logs")
                uri = resolver.insert(Downloads.EXTERNAL_CONTENT_URI, vals)
            if uri is None:
                return False
            _URIS[fname] = uri

        os_stream = resolver.openOutputStream(_URIS[fname], "wa")
        if os_stream is None:
            return False
        try:
            os_stream.write(str(text).encode("utf-8"))
            os_stream.flush()
        finally:
            try:
                os_stream.close()
            except Exception:
                pass
        return True
    except Exception:
        return False
