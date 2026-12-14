# v3.5.53: уведомления в шторке Android (pyjnius).
#
# Раньше при входящем сообщении в фоне не показывалось вообще ничего:
# _tray_notify рассчитан на pystray (ПК), _win_flash/_msg_beep — только
# Windows. Теперь на Android шлём локальное уведомление через
# NotificationManager: заголовок — ник отправителя, текст — превью
# сообщения/файла/ГС (учитывает настройку notify_mode).
#
# Особенности:
# - канал «hearyou_msgs» создаётся один раз (Android 8+ / API 26+),
#   на старых версиях используется конструктор Builder(context);
# - small icon — иконка приложения (applicationInfo.icon), R-класса у
#   python-приложения нет;
# - тап по уведомлению поднимает приложение (PendingIntent -> Activity);
# - autoCancel: уведомление исчезает после тапа;
# - id инкрементный — сообщения не затирают друг друга в шторке.
import threading

_lock = threading.Lock()
_next_id = [1]
_chan_ok = [False]


def is_android():
    """True на Android (по kivy.utils.platform; вне kivy — False)."""
    try:
        from kivy.utils import platform
        return platform == "android"
    except Exception:
        return False


def android_notify(title, text):
    """Показать уведомление в шторке. Безопасно из любого потока.
    На не-Android молча возвращает False (вызывающий код падает назад
    на обычный механизм трея)."""
    if not is_android():
        return False
    try:
        with _lock:
            return _notify_locked(str(title or "HEARYOU"),
                                  str(text or "").strip() or "Сообщение")
    except Exception:
        import traceback
        traceback.print_exc()
        return False


def _notify_locked(title, text):
    from jnius import autoclass

    PythonActivity = autoclass("org.kivy.android.PythonActivity")
    ctx = PythonActivity.mActivity
    if ctx is None:
        # активити ещё не создано — уведомлять некому/некуда
        return False

    manager = ctx.getSystemService(ctx.NOTIFICATION_SERVICE)
    if manager is None:
        return False

    build_ver = autoclass("android.os.Build$VERSION")

    # ---- канал (Android 8+; IMPORTANCE_DEFAULT = 3) ----
    if not _chan_ok[0] and build_ver.SDK_INT >= 26:
        try:
            nm_cls = autoclass("android.app.NotificationManager")
            chan_cls = autoclass("android.app.NotificationChannel")
            chan = chan_cls("hearyou_msgs", "Сообщения",
                            nm_cls.IMPORTANCE_DEFAULT)
            chan.setDescription("Входящие сообщения HearYou")
            manager.createNotificationChannel(chan)
        except Exception:
            import traceback
            traceback.print_exc()
        _chan_ok[0] = True

    # ---- Builder: на 26+ нужен channel-id, ниже — старый конструктор ----
    builder_cls = autoclass("android.app.Notification$Builder")
    if build_ver.SDK_INT >= 26:
        b = builder_cls(ctx, "hearyou_msgs")
    else:
        b = builder_cls(ctx)

    b.setContentTitle(title)
    b.setContentText(text)
    # длинный текст — разворачиваем в шторке целиком
    try:
        big = autoclass("android.app.Notification$BigTextStyle")()
        big.bigText(text)
        b.setStyle(big)
    except Exception:
        pass
    b.setSmallIcon(ctx.getApplicationInfo().icon)
    b.setAutoCancel(True)
    try:
        b.setWhen(autoclass("java.lang.System").currentTimeMillis())
        b.setShowWhen(True)
    except Exception:
        pass

    # ---- тап по уведомлению поднимает приложение ----
    try:
        Intent = autoclass("android.content.Intent")
        PendingIntent = autoclass("android.app.PendingIntent")
        intent = Intent(ctx, ctx.getClass())
        # FLAG_UPDATE_CURRENT(0x8000000) | FLAG_IMMUTABLE(0x4000000) —
        # IMMUTABLE обязателен на API 31+ (иначе ActivityNotFound/SecurityEx)
        flags = PendingIntent.FLAG_UPDATE_CURRENT | PendingIntent.FLAG_IMMUTABLE
        # requestCode уникален per-уведомление, чтобы не переиспользовать PI
        rq = _next_id[0]
        pi = PendingIntent.getActivity(ctx, rq, intent, flags)
        b.setContentIntent(pi)
    except Exception:
        import traceback
        traceback.print_exc()

    nid = _next_id[0] & 0x7fffffff
    _next_id[0] = (_next_id[0] + 1) & 0x7fffffff or 1
    manager.notify(nid, b.build())
    return True
