# RawlineMobile (Fork)

**Форк:** [ttrroyy/RawlineMobile](https://github.com/ttrroyy/RawlineMobile) (ветка `dev`)  
**Базовая версия:** `1.1.9` (`VERSION_CODE 115`, `THRONE_CORE_REF 75b842b`)

Android-клиент на ядрах `sing-box` и `Xray` с поддержкой `qWDTT`, `CSQTT`, `olcRTC`, `MRTT`, `FreeTurn` и других транспортов.

---

## Что отличается от оригинала

- **Убраны WakeLock'и (`BoxInstance.kt`):** удалены `PARTIAL_WAKE_LOCK` (`cpuLock`) и `WifiManager.WifiLock` (`wifiLock`) при работе carrier-профилей — устройство может засыпать при выключенном экране, а истёкшие в глубоком сне сессии переподключаются через `checkAfterWake()` при разблокировке.
- **Обновлён qWDTT до `1.5.1` и режим VK Teams:** добавлены `scripts/prepare_qwdtt151.py` и `scripts/prepare_qwdtt_teams.py`; обновлены `Qwdtt.kt`, `QwdttPing.kt`, `VkTurnPayload.kt`, `VkTurnScripts.kt`, `NativeHashPolicy.kt`, `NativeCaptchaPolicy.kt`, `CarrierCaptchaBridge.kt`, `MobileCaptchaController.kt`.
- **Поддержка VK Teams в CSQTT и olcRTC:**
  - `CSQTT`: добавлен `scripts/prepare_csqtt_teams_mobile.py` и режим `vk_auth="teams"` в `Csqtt.kt`.
  - `olcRTC`: добавлен режим `vk_auth="teams"` в `OlcRtc.kt`, обновлена обёртка `carriers/olcrtc/main.go` и `scripts/prepare_mobile_olcrtc.py`.
- **Доработки carrier-подсистемы и тестов:** обновлены `CarrierPool.kt`, `CarrierPlan.kt`, `CarrierProcess.kt`, `CarrierLogRedactor.kt`, `CarrierUiRequests.kt`, `NativeTransportSettingsActivity.kt`, `UrlTestRunner.kt` (добавлен `OLCRTC` в `NativeConnectionStatus`), а также юнит-тесты (`FourNativeProfilesTest`, `CsqttRebirthTest`, `OlcRtcLinkTest`, `AccountLabTest`, `NativeSubscriptionImportTest` и др.).
- **Нативная сборка под Windows:** добавлена папка `win/` (`build.ps1`, `build.cmd`, `README.md`) для сборки APK и carrier-библиотек без WSL.

---

## Лицензия

Распространяется под лицензией **GNU GPL v3** ([LICENSE](LICENSE)).  
Оригинальный репозиторий: [ttrroyy/RawlineMobile](https://github.com/ttrroyy/RawlineMobile).
