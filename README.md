<div align="center">

# HEARYOU

**P2P-мессенджер с голосовыми звонками — без серверов, без аккаунтов, без слежки.**

Чаты · Файлы · Голосовые сообщения · Звонки · WebRTC

![version](https://img.shields.io/badge/version-3.5.38-7C6BF0)
![python](https://img.shields.io/badge/python-3.8%2B-4ADE80)
![kivy](https://img.shields.io/badge/UI-Kivy-8A92A2)
![platform](https://img.shields.io/badge/platform-Android%20%7C%20Windows%20%7C%20Linux-8A92A2)
![license](https://img.shields.io/badge/license-AGPL--3.0-blue)

</div>

---

## Зачем это

HEARYOU общается **напрямую между устройствами** (P2P через librats) или через
публичные MQTT-брокеры как ретранслятор. Посредник видит только шифротрафик:
ключи сессий получаются эфемерным Диффи-Хеллманом, переписка не привязана
к номеру телефона или e-mail. Регистрация — просто выбор ника.

## Скриншот

<div align="center">

<img src="docs/screenshot.png" alt="HEARYOU — чат: текст, файлы, голосовое сообщение с волной" width="900">

*Чат в HEARYOU.*

</div>

## Возможности

- **Голосовые сообщения** — запись одним касанием, волна как в Telegram, скорость 1x/1.5x/2x
- **Видеосообщения-кружки** — до 15 секунд, с звуком
- **Голосовые звонки** — «режим телефонной линии»: непрерывный звук благодаря HY-FEC, HY-DTX и джиттер-буферу
- **Видеозвонки и демонстрация экрана** — WebRTC (aiortc) поверх собственного сигналинга
- **Передача файлов** до 200 МБ — окно по квитанциям, ретраи чанков, докачка после обрыва
- **Поиск пиров** — по нику через presence/want, без центрального реестра
- **История** — SQLite + шифрованные файлы, ленивая загрузка, мгновенный поиск
- **Кроссплатформенность** — один код для Android (Pydroid 3) и ПК

## Безопасность

| Механизм | Что защищает |
|---|---|
| Эфемерный DH (RFC 3526, группа 14) | Ключ сессии не выводится из ников — перехват истории бесполезен |
| Encrypt-then-MAC (HMAC-SHA256) | Брокер не может подменить байты пакета |
| TOFU-аутентификация ника | Подмену пира видно при первом же несовпадении токена |
| Replay-защита (монотонные номера) | Повтор старых пакетов отбрасывается |
| Шифрованное хранилище на диске | История, пиры и аватар зашифрованы ключом `store.key` |

## Быстрый старт

### ПК (Windows / Linux)

```bash```
git clone https://github.com/ClarkFw/p2pMessenger.git
cd p2pMessenger
pip install kivy
python main.py
``````

### Android (Pydroid 3)

1. Установи [Pydroid 3](https://play.google.com/store/apps/details?id=ru.iiec.pydroid3)
2. Внутри — `pip install kivy`
3. Открой `main.py` и нажми ▶

### Опциональные зависимости

```bash```
pip install numpy opuslib aiortc sounddevice Pillow ffpyplayer pystray
``````

Всё опционально: без них приложение работает (см. флаги `*_OK` в `hearyou/compat.py`).
Для звонков на ПК нужен `sounddevice`, для Opus-кодека — `opuslib` (нативная libopus).

### Сборка exe (PyInstaller)

```bash```
pyinstaller --onefile --name hearyou main.py
``````

Данные хранятся рядом с исполняемым файлом (портативный режим).

## Архитектура

Монолит разложен в пакет со строгими слоями и без циклических импортов:

```text```
main.py                     точка входа (hearyou.ui.app.main)
hearyou/
  common.py                 константы, пути, утилиты, шифрованное хранилище
  compat.py                 опциональные зависимости + флаги *_OK
  crypto.py                 E2E: DH, ключи сессий, TOFU-аутентификация
  mqtt.py                   мини-клиент MQTT 3.1.1 без внешних зависимостей
  history.py                сессии чатов и история (SQLite + .bin)
  audio.py                  звук: захват/вывод, ГС, DSP, HY-FEC / HY-DTX
  design.py                 дизайн-система Kivy: темы, кнопки, пузыри
  events.py                 очередь событий сеть -> UI (потокобезопасная)
  node.py                   узел librats (прямой P2P)
  relay_logic.py            ретранслятор MQTT: presence / want / room
  roster.py  discovery.py   пиры и их поиск
  sending.py                отправка сообщений и файлов
  webrtc.py  calls.py       WebRTC и голосовые звонки
  backend.py                сборка сетевых миксинов в один Backend
  ui/                       экраны Kivy: регистрация, чат, лента,
                            панель, звонок, модальные окна, app
``````

Направление зависимостей:

```text```
compat + common -> crypto / mqtt / history / audio
                -> node / relay_logic / roster / discovery / sending / webrtc / calls
                -> backend
compat + common -> design -> ui/*
``````

Сеть не знает про UI: связь только через очередь событий (`events.py`).

## Данные

- Хранятся рядом с точкой входа (портативно); если папка только для чтения — в домашнем каталоге
- Файлы: `hearyou.json` (настройки), `hearyou_history.db` (история), `hearyou_files/`, `hearyou_voice/`
- Ключ шифрования хранилища — `.hearyou_id/store.key` (chmod 600)

## Дорожная карта

- [ ] Групповые чаты
- [ ] Сквозная верификация ключей (сравнение отпечатков)
- [ ] Свой брокер в один клик (Docker)
- [ ] Автосборки APK и exe в CI

## Лицензия

Проект распространяется по лицензии [**GNU AGPL-3.0**](LICENSE).

Если ты доработаешь HEARYOU и откроешь доступ к нему по сети (например, поднимешь
свой брокер или сервис поверх него), по условиям AGPL ты обязан открыть исходники
своей версии под той же лицензией.
