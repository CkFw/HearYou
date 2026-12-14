[app]
title = HearYou
package.name = hearyou
package.domain = org.hearyou
package.namelen = 10
source.dir = .
source.include_exts = py,png,jpg,kv,atlas,ico,json
version = 3.5.38
# v3.5.45: +pillow — без PIL на Android не собирается GIF «кружка»
# (vmv_build_gif возвращал None → «Не удалось собрать кружок»)
requirements = python3,kivy,certifi,pillow
orientation = portrait
fullscreen = False
icon.filename = android_icon.png
presplash.filename = presplash.png

android.icon_adaptive_background = #121418
android.icon_adaptive_foreground = android_icon_fg.png

android.api = 34
android.archs = arm64-v8a, armeabi-v7a
android.accept_sdk_license = True
android.skip_update = True
android.permissions = INTERNET,RECORD_AUDIO,CAMERA,WRITE_EXTERNAL_STORAGE,FOREGROUND_SERVICE,FOREGROUND_SERVICE_MEDIA_PROJECTION,POST_NOTIFICATIONS

# стабильный релиз python-for-android: в master сломана установка pyjnius
p4a.branch = v2024.01.21

log_level = 2

[buildozer]
log_level = 2
warn_on_root = 0
