# Сборка на Windows 10 без WSL

`build.cmd` — запуск, `build.ps1` — сам скрипт. Bash, WSL и Git Bash не нужны.

## Что нужно

- JDK 17 и `JAVA_HOME`.
- Go (1.27 или новее; если старее, Go сам дотянет тулчейн).
- Python 3 (`python` или `py`), Git.
- Android SDK: platform 35, build-tools 35.0.1, NDK 28.2.13676358.
- `ANDROID_HOME` (или `ANDROID_SDK_ROOT`). NDK ищется в `<SDK>\ndk\28.2.13676358`,
  можно задать свой через `ANDROID_NDK_HOME`.
- Путь к SDK и NDK — без пробелов (gomobile подставляет путь к clang без кавычек).

## Запуск

```
cd win
build.cmd
```

По умолчанию собирается только `arm64-v8a`. Все три ABI:

```
build.cmd -Abi arm64-v8a,armeabi-v7a,x86_64
```

Повторная сборка без ядра и без снапшотов:

```
build.cmd -SkipCore -SkipAssets
```

Ключи: `-SkipTransports`, `-SkipCore`, `-SkipCarriers`, `-SkipAssets`, `-SkipGradle`, `-OlcrtcSrc`, `-CsqttSrc`, `-QwdttTeamsSrc`.

## Что делает

1. `scripts\stage_native_transports.py` — качает и проверяет транспорты.
2. Клонирует `ttrroyy/Rawline` на коммит `THRONE_AAR_REF`, применяет патчи,
   собирает `app\libs\RawlineCore.aar` и схему `sing-box.json`.
3. Снапшоты `routeprofiles` и `sing-box dashboard`.
4. Собирает qWDTT 1.4.5 (`THRONE_QWDTT_REF` из `nb4a.properties` + патчи VK Teams из `QwdttTeamsSrc`), локальный olcRTC (`OlcrtcSrc`), локальный CSQTT (`CsqttSrc`) и FreeTurn для выбранных ABI.
5. `gradlew.bat app:assembleOssDebug`.

APK появится в `app\build\outputs\apk\oss\debug\`.

## Что сделано специально для Windows

- В NDK для Windows clang — это `.cmd`-обёртка, а gomobile проверяет наличие файла
  без расширения. Скрипт один раз кладёт рядом 6 копий `*-clang` / `*-clang++`
  без расширения. Go сам находит `.cmd` по `PATHEXT` и запускает через `cmd.exe`.
- Скачивание и распаковка — встроенными `curl.exe` и `tar.exe`.
- Ядро собирается для всех трёх ABI, как в CI; `-Abi` влияет только на APK.

## О чём знать

- `gomobile bind` на Windows в этом репозитории не проверялся: CI собирает на
  Linux. Если шаг упадёт — пришли полный лог. Запасной путь — GitHub Actions или
  Linux-машина.
- Go-тесты из CI (trusttunnel, socks, obfs) скрипт не запускает: это проверки
  регрессий, на сборку они не влияют. Патчи ядра проверяют себя сами.
- Debug-сборка ставится как `app.rawline.mobile.debug` и не заменяет
  установленный Rawline. Профили переносятся экспортом/импортом бэкапа.
- Первая сборка — десятки минут и несколько гигабайт.
