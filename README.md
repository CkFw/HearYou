# HEARYOU (p2pMessenger)

P2P-мессенджер: чаты, передача файлов, голосовые сообщения и звонки.
Работает напрямую (librats) или через публичные MQTT-брокеры с E2E-шифрованием.
Интерфейс — Kivy (Android/Pydroid 3, Windows, Linux).

## Запуск

```bash```
pip install kivy            # + опционально: opuslib, aiortc, sounddevice, Pillow, numpy
python main.py
``````

Pydroid 3: открыть main.py и нажать ▶.
Сборка exe: PyInstaller main.py (данные хранятся рядом с исполняемым файлом).

## Структура

``````
main.py                  — точка входа (запуск hearyou.ui.app.main)
hearyou/
  __init__.py            — версия пакета
  common.py              — константы, пути, утилиты, шифрованное хранилище, помощники профиля/файлов
  compat.py              — опциональные зависимости (numpy, opuslib, ffpyplayer, pystray, winsound)
  crypto.py              — E2E: DH (RFC 3526-14), ключи сессий, TOFU-аутентификация
  mqtt.py                — мини-клиент MQTT 3.1.1 (TCP/TLS, QoS 1, тени-слушатели, voice-линия)
  history.py             — сессии чатов и история (SQLite + зашифрованные .bin)
  audio.py               — захват/вывод звука, ГС, DSP, HY-FEC / HY-DTX
  design.py              — дизайн-система Kivy: палитра, темы, кнопки, пузыри
  events.py              — потокобезопасная очередь событий сеть -> UI
  node.py                — узел librats: старт, колбэки, hello/msg
  relay_logic.py         — ретранслятор MQTT: presence / want / room, E2E-конверты
  roster.py              — поиск по нику, память о пирах, статус сети
  discovery.py           — discovery пиров (want/presence, прямые адреса)
  sending.py             — отправка сообщений и файлов (окно квитанций, ретраи)
  webrtc.py              — WebRTC (aiortc) поверх сигналинга librats/MQTT
  calls.py               — голосовые звонки: сигналинг + звуковая линия
  backend.py             — Backend: сборка всех сетевых миксинов
  ui/                    — экраны: регистрация, чат, лента, панель, звонок, модалки, app
``````

## Слои зависимостей (без циклов)

``````
compat + common -> crypto / mqtt / history / audio
                -> node / relay_logic / roster / discovery / sending / webrtc / calls
                -> backend
compat + common -> design -> ui/*
``````

- common и compat не зависят ни от чего внутри пакета;
- сетевые модули знают только общее ядро;
- UI знает про сеть через hearyou.backend.Backend и hearyou.ui.net_events;
- обратных зависимостей (сеть -> UI) нет: связь только через очередь событий.

## Данные

Хранятся рядом с точкой входа (портативный режим); если папка недоступна
для записи — в домашнем каталоге. История, пиры и аватар шифруются ключом
из .hearyou_id/store.key.

## Версия

hearyou.common.VERSION — единая точка версии (сейчас 3.5.38).
