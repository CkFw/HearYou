# -*- coding: utf-8 -*-
# HEARYOU — WebRTC (aiortc) поверх существующего сигналинга librats/MQTT.
# Канал "webrtc": {a: "offer"/"answer"/"candidate", id: cid, sdp/candidate}.
# aiortc делает non-trickle ICE: все кандидаты уже внутри SDP после
# setLocalDescription, поэтому candidate-сообщения — резерв.
# Стратегия: WebRTC включается только если ОБЕ стороны сообщили "wrtc": 1
# (в invite/accept). Пока connectionState != "connected", call["wrtc_on"]
# остаётся False и классический PCM-транспорт работает параллельно —
# обрыва звука и двойного воспроизведения нет. Если aiortc не установлен
# (Android/Pydroid) — звонок полностью идёт по PCM-транспорту.


from kivy.uix.image import Image
import asyncio
import fractions
import io
import os
import threading
import time
import traceback
from hearyou.audio import RATE, _VoiceOut, _jni
_WRTC_LOOP = None
_WRTC_LOCK = threading.Lock()


def _wrtc_available():
    """aiortc доступен? Ленивый импорт, результат кэшируется."""
    global _WRTC_LOOP
    with _WRTC_LOCK:
        try:
            import aiortc  # noqa: F401
            import av      # noqa: F401
            return True
        except Exception:
            return False


def _wrtc_get_loop():
    """Свой event-loop для aiortc (один на процесс, daemon-поток)."""
    global _WRTC_LOOP
    with _WRTC_LOCK:
        if _WRTC_LOOP is None or _WRTC_LOOP.is_closed():
            _WRTC_LOOP = asyncio.new_event_loop()
            threading.Thread(target=_WRTC_LOOP.run_forever,
                             name="hy-wrtc-loop", daemon=True).start()
        return _WRTC_LOOP


SCREEN_FPS = 10          # v3.5.4: кадры демонстрации экрана
SCREEN_MAX_W = 1280      # v3.5.4: даунскейл ширины кадра
SCREEN_JPEG_Q = 70       # v3.5.4: качество JPEG для отображения у получателя
SCREEN_FPS_MQTT = 3      # v3.5.9: демка через релей — экономим трафик брокера
SCREEN_MAX_W_MQTT = 480  # v3.5.9: ширина кадра демки через релей
SCREEN_JPEG_Q_MQTT = 40  # v3.5.9: качество JPEG демки через релей
MQTT_VID_BPS = 128 * 1024    # v3.5.9: бюджет исходящего видео по релею, байт/с
MQTT_VID_BURST = 320 * 1024  # v3.5.9: запас бюджета (2.5 с) — сглаживает пики


def _screen_jpeg(img, max_w=SCREEN_MAX_W, quality=SCREEN_JPEG_Q):
    """v3.5.4: PIL-кадр экрана -> JPEG bytes (downscale до max_w)."""
    try:
        if img.mode != "RGB":
            img = img.convert("RGB")
        if img.width > max_w:
            h = max(1, int(img.height * max_w / img.width))
            img = img.resize((max_w, h))
        buf = io.BytesIO()
        img.save(buf, format="JPEG", quality=quality)
        return buf.getvalue()
    except Exception:
        return None


def _screen_grab():
    """v3.5.4: снимок экрана (PIL ImageGrab); None при неудаче."""
    try:
        from PIL import ImageGrab
        return ImageGrab.grab()
    except Exception:
        return None


# v3.5.8: Android — захват экрана для демонстрации в звонке
# (MediaProjection + ImageReader через pyjnius). Кадры RGBA конвертируются
# в PIL и отдаются отправителю через _android_screen_grab().
_ANDROID_SCR = {"mp": None, "disp": None, "reader": None, "listener": None,
                "handler": None, "last": None, "lock": threading.Lock()}


def _android_screen_grab():
    """Последний захваченный кадр экрана (PIL Image) или None."""
    with _ANDROID_SCR["lock"]:
        return _ANDROID_SCR["last"]


def _android_scr_release():
    """Остановка трансляции: освобождаем VirtualDisplay/проекцию."""
    s = _ANDROID_SCR
    with s["lock"]:
        s["last"] = None
    for key in ("reader", "disp", "mp", "listener", "handler"):
        obj = s.get(key)
        s[key] = None
        if obj is None:
            continue
        try:
            if key == "reader":
                obj.close()
            elif key == "disp":
                obj.release()
            elif key == "mp":
                obj.stop()
        except Exception:
            traceback.print_exc()


def _android_screen_request(st):
    """UI-поток: системный диалог Android «Начать запись?».
    Результат приходит через android.activity.bind(on_activity_result)."""
    autoclass, _ja = _jni()
    activity = None
    for cls, attr in (("org.kivy.android.PythonActivity", "mActivity"),
                      ("ru.iiec.pydroid3.PydroidActivity", "mActivity"),
                      ("ru.iiec.pydroid3.MainActivity", "mActivity")):
        try:
            activity = getattr(autoclass(cls), attr, None)
        except Exception:
            activity = None
        if activity is not None:
            break
    if activity is None:
        st["err"] = "Экран: Android-activity не найдена"
        st["ready"].set()
        return
    try:
        import android.activity as _aact
    except Exception:
        st["err"] = ("Экран: нет модуля android.activity "
                     "(обнови Pydroid 3)")
        st["ready"].set()
        return
    msm = activity.getSystemService(
        autoclass("android.content.Context").MEDIA_PROJECTION_SERVICE)

    def _res(req_code, res_code, data):
        try:
            _aact.unbind(on_activity_result=_res)
        except Exception:
            pass
        if res_code != -1:
            st["err"] = "Экран: разрешение не выдано"
            st["ready"].set()
            return
        _android_screen_start(st, activity, msm, res_code, data)

    _aact.bind(on_activity_result=_res)
    try:
        activity.startActivityForResult(
            msm.createScreenCaptureIntent(), 4243)
    except Exception:
        traceback.print_exc()
        try:
            _aact.unbind(on_activity_result=_res)
        except Exception:
            pass
        st["err"] = "Экран: диалог записи не открылся"
        st["ready"].set()


def _android_screen_start(st, activity, msm, res_code, data):
    """UI-поток: MediaProjection + VirtualDisplay + ImageReader (RGBA_8888).
    Кадры приходят в главный поток Android — быстро копируем буфер и
    отдаём PIL-образ отправителю в фоновом потоке."""
    from jnius import PythonJavaClass, java_method
    autoclass, _ja = _jni()
    s = _ANDROID_SCR
    try:
        ImageReader = autoclass("android.media.ImageReader")
        PixelFormat = autoclass("android.graphics.PixelFormat")
        Handler = autoclass("android.os.Handler")
        Looper = autoclass("android.os.Looper")
        dm = activity.getResources().getDisplayMetrics()
        w = int(dm.widthPixels)
        h = int(dm.heightPixels)
        dpi = int(dm.densityDpi)

        class _ImgCb(PythonJavaClass):
            __javainterfaces__ = ["android/media/ImageReader$OnImageAvailableListener"]
            __javacontext__ = "app"

            @java_method("(Landroid/media/ImageReader;)V")
            def onImageAvailable(self, reader):
                jimg = None
                try:
                    jimg = reader.acquireLatestImage()
                except Exception:
                    return
                if jimg is None:
                    return
                try:
                    if s.get("mp") is None:
                        return
                    plane = jimg.getPlanes()[0]
                    buf = plane.getBuffer()
                    iw = jimg.getWidth()
                    ih = jimg.getHeight()
                    stride = plane.getRowStride()
                    raw = bytearray(buf.remaining())
                    buf.get(raw)
                    from PIL import Image as PILImage
                    im = PILImage.frombuffer("RGBA", (iw, ih), bytes(raw),
                                             "raw", "RGBA", stride, 1)
                    with s["lock"]:
                        s["last"] = im.convert("RGB")
                except Exception:
                    traceback.print_exc()
                finally:
                    try:
                        jimg.close()
                    except Exception:
                        pass

        mp = msm.getMediaProjection(res_code, data)
        cb = _ImgCb()
        handler = Handler(Looper.getMainLooper())
        reader = ImageReader.newInstance(w, h, PixelFormat.RGBA_8888, 2)
        reader.setOnImageAvailableListener(cb, handler)
        flag = autoclass("android.hardware.display.DisplayManager") \
            .VIRTUAL_DISPLAY_FLAG_AUTO_MIRROR
        disp = mp.createVirtualDisplay("hearyou-scr", w, h, dpi, flag,
                                       reader.getSurface(), None, None)
        s["mp"] = mp
        s["reader"] = reader
        s["disp"] = disp
        s["listener"] = cb
        s["handler"] = handler
    except Exception:
        traceback.print_exc()
        _android_scr_release()
        st["err"] = ("Экран: Android не дал запись "
                     "(на Android 14+ нужна поддержка в Pydroid)")
        st["ready"].set()
        return
    st["ready"].set()


def _screen_track_cls():
    """v3.5.4: класс трека демонстрации экрана (только при живом aiortc)."""
    import av
    from aiortc import MediaStreamTrack

    class ScreenTrack(MediaStreamTrack):
        kind = "video"

        def __init__(self, call, be, grab=None):
            super().__init__()
            self.call = call
            self.be = be
            self._grab = grab or _screen_grab
            self._t0 = None
            self._next = 0.0

        async def recv(self):
            loop = asyncio.get_running_loop()
            while True:
                call = self.call
                if call is None or call.get("stop") \
                        or not call.get("scr_on"):
                    raise RuntimeError("screen stopped")
                now = time.time()
                if now < self._next:
                    await asyncio.sleep(self._next - now)
                self._next = time.time() + 1.0 / SCREEN_FPS
                img = await loop.run_in_executor(None, self._grab)
                if img is None:
                    call["scr_on"] = False
                    try:
                        self.be.post(self.be.app.on_call_status,
                                     "Экран: не удалось снять кадр", "bad")
                    except Exception:
                        pass
                    raise RuntimeError("screen grab failed")
                frame = av.VideoFrame.from_image(img)
                if self._t0 is None:
                    self._t0 = time.time()
                frame.pts = int((time.time() - self._t0) * 90000)
                frame.time_base = fractions.Fraction(1, 90000)
                return frame

    return ScreenTrack


class _WebRTCSession:
    """Один RTCPeerConnection на звонок.

    Микрофон -> MicTrack (aiortc кодирует в Opus, шифрует DTLS-SRTP),
    удалённый трек -> существующий _VoiceOut (audio.play) без изменений.
    """

    def __init__(self, be, call, initiator):
        from aiortc import (RTCConfiguration, RTCIceServer,
                            RTCPeerConnection, MediaStreamTrack)
        import av
        self.be = be
        self.call = call
        self.initiator = initiator
        self.loop = _wrtc_get_loop()
        self.answered = False
        self.closed = False
        self.pc = RTCPeerConnection(RTCConfiguration(
            iceServers=[RTCIceServer(urls=["stun:stun.l.google.com:19302"])]))
        self.q = asyncio.Queue(maxsize=40)

        class MicTrack(MediaStreamTrack):
            kind = "audio"

            def __init__(self, q):
                super().__init__()
                self.q = q
                self._pts = 0

            async def recv(self):
                data = await self.q.get()
                samples = len(data) // 2
                frame = av.AudioFrame(format="s16", layout="mono",
                                      samples=samples)
                frame.sample_rate = RATE
                frame.pts = self._pts
                frame.time_base = fractions.Fraction(1, RATE)
                self._pts += samples
                frame.planes[0].update(data)
                return frame

        self.track = MicTrack(self.q)
        # v2.6.0: Opus 64 кбит/с + inband FEC + minptime 10 (как в Telegram)
        try:
            from aiortc import RTCRtpSender
            capabilities = RTCRtpSender.getCapabilities("audio")
            for codec in capabilities.codecs:
                if codec.name == "opus":
                    codec.parameters.update(
                        {"minptime": "10", "useinbandfec": "1",
                         "maxaveragebitrate": "64000"})
        except Exception:
            pass
        try:
            transceiver = self.pc.addTransceiver("audio",
                                                 direction="sendrecv")
            transceiver.sender.replaceTrack(self.track)
        except Exception:
            self.pc.addTrack(self.track)
        # v3.5.4: видео-млайн согласуем сразу — демонстрацию экрана потом
        # включаем replaceTrack'ом без ренеготиации (aiortc >= 1.3)
        self.vid_sender = None
        try:
            vt = self.pc.addTransceiver("video", direction="sendrecv")
            vt.sender.replaceTrack(None)
            self.vid_sender = vt.sender
        except Exception:
            self.vid_sender = None

        @self.pc.on("connectionstatechange")
        async def _on_state():
            st = self.pc.connectionState
            call = self.call
            call.setdefault("diag", {})["wrtc"] = st
            if st == "connected":
                call["wrtc_on"] = True
                self.be.post(self.be.app.on_call_status,
                             "WebRTC: соединено (Opus + шифрование)", "good")
            elif st in ("failed", "closed"):
                call["wrtc_on"] = False

        @self.pc.on("track")
        async def _on_track(track):
            if getattr(track, "kind", "") == "video":
                await self._screen_player(track)
            else:
                await self._player(track)

    async def _player(self, track):
        import av
        rs = av.AudioResampler(format="s16", layout="mono", rate=RATE)
        while True:
            try:
                frame = await track.recv()
            except Exception:
                break
            call = self.call
            if call is None or call.get("stop"):
                break
            for out in rs.resample(frame):
                pcm = bytes(out.planes[0])
                if not pcm:
                    continue
                call["last_rx"] = time.time()
                audio = call.get("audio")
                if audio is not None:
                    try:
                        audio.play(pcm)
                    except Exception:
                        pass

    async def _screen_player(self, track):
        """v3.5.4: приём демонстрации экрана -> JPEG-кадры в on_video_frame."""
        ended = False
        while True:
            try:
                # v3.5.4: таймаут — собеседник погасил экран / связь рваная;
                # отмена Queue.get внутри recv безопасна
                frame = await asyncio.wait_for(track.recv(), timeout=3.0)
            except asyncio.TimeoutError:
                ended = True
                break
            except Exception:
                break
            call = self.call
            if call is None or call.get("stop"):
                break
            try:
                jpeg = _screen_jpeg(frame.to_image())
                if jpeg:
                    call["scr_rx"] = time.time()
                    self.be.post(self.be.app.on_video_frame, jpeg)
            except Exception:
                pass
        if ended:
            call = self.call
            if call is not None and not call.get("stop"):
                self.be.post(self.be.app.on_screen_state, False)

    def set_screen_track(self, track):
        """v3.5.4: вкл/выкл демонстрацию экрана (replaceTrack, без ренеготиации)."""
        s = getattr(self, "vid_sender", None)
        if s is None:
            return
        try:
            s.replaceTrack(track)
        except Exception:
            pass

    def active(self):
        try:
            return self.pc.connectionState == "connected"
        except Exception:
            return False

    def feed(self, pcm):
        if self.closed or self.q.qsize() >= 40:
            return
        try:
            self.loop.call_soon_threadsafe(self.q.put_nowait, pcm)
        except Exception:
            pass

    def _send(self, payload):
        self.be._signal_wrtc(self.call, payload)

    def connect(self):
        async def _go():
            offer = await self.pc.createOffer()
            await self.pc.setLocalDescription(offer)
            self._send({"a": "offer", "id": self.call.get("id"),
                        "sdp": self.pc.localDescription.sdp})
        asyncio.run_coroutine_threadsafe(_go(), self.loop)

    def accept_offer(self, sdp):
        async def _go():
            from aiortc import RTCSessionDescription
            await self.pc.setRemoteDescription(
                RTCSessionDescription(sdp=sdp, type="offer"))
            answer = await self.pc.createAnswer()
            await self.pc.setLocalDescription(answer)
            self._send({"a": "answer", "id": self.call.get("id"),
                        "sdp": self.pc.localDescription.sdp})
        asyncio.run_coroutine_threadsafe(_go(), self.loop)

    def accept_answer(self, sdp):
        if self.answered:
            return
        self.answered = True

        async def _go():
            from aiortc import RTCSessionDescription
            await self.pc.setRemoteDescription(
                RTCSessionDescription(sdp=sdp, type="answer"))
        asyncio.run_coroutine_threadsafe(_go(), self.loop)

    def add_candidate(self, c):
        async def _go():
            try:
                from aiortc.sdp import candidate_from_sdp
                cand = candidate_from_sdp(c)
                cand.sdpMid = "0"
                cand.sdpMLineIndex = 0
                await self.pc.addIceCandidate(cand)
            except Exception:
                pass
        asyncio.run_coroutine_threadsafe(_go(), self.loop)

    def close(self):
        if self.closed:
            return
        self.closed = True
        self.call["wrtc_on"] = False

        async def _go():
            try:
                await self.pc.close()
            except Exception:
                pass
        try:
            asyncio.run_coroutine_threadsafe(_go(), self.loop)
        except Exception:
            pass


# ----------------------------------------------------------------------
# СЕТЬ: звонки (сигналинг + звук)
# ----------------------------------------------------------------------