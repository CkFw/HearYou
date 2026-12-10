[app]
title = HearYou
package.name = hearyou
package.domain = org.hearyou
package.namelen = 10
source.dir = .
source.include_exts = py,png,jpg,kv,atlas,ico,json
version = 3.5.38
requirements = python3,kivy,certifi
orientation = portrait
fullscreen = False
icon.filename = call.png
presplash.filename = call.png

android.api = 34
android.archs = arm64-v8a, armeabi-v7a
android.accept_sdk_license = True
android.skip_update = True
android.permissions = INTERNET,RECORD_AUDIO,POST_NOTIFICATIONS

# стабильный релиз python-for-android: в master сломана установка pyjnius
p4a.branch = v2024.01.21

log_level = 2

[buildozer]
log_level = 2
warn_on_root = 0
