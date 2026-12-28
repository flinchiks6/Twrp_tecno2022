# TWRP для Tecno Spark Go 2022 (TECNO KG5)

Сборка TWRP через **GitHub Actions** на готовых проектах: запускаете workflow, через
~1–1,5 часа забираете `boot.img` из Release/Artifacts. Ничего не нужно собирать локально.

> ⚠️ Всё, что вы делаете с загрузчиком и разделами, — на ваш риск. Разблокировка
> загрузчика стирает данные, а неверная прошивка может превратить телефон в кирпич.
> Сначала прочитайте [инструкцию по прошивке](docs/FLASHING.md) и **сделайте бэкап**
> стоковых `boot` и `vbmeta` через mtkclient.

---

## Что это за устройство

| Параметр | Значение |
| --- | --- |
| Модель | TECNO KG5 / KG5h — **Spark Go 2022** |
| Платформа | MediaTek MT6761 (Helio A20), 4×Cortex-A53, PowerVR GE8300 |
| Android | 11 (Go edition), HiOS 7.6, ядро 4.19.127 |
| Экран | 720×1600; тач бывает FocalTech (KG5/KG5h) и Novatek NVT-ts (KG5m) |
| Разметка | **A/B + Virtual A/B**, dynamic partitions (`super`) |
| Recovery | отдельного раздела **нет** — recovery «внутри» `boot` (recovery-as-boot) |
| Шифрование | FBE v2 + metadata encryption |

Образ собран под ветку Android 11 (`twrp-11`), собирается как `boot.img`.

> Это дерево/образ **только для KG5 (Spark Go 2022)**. Для `KG5j` (Spark 8C) и других
> моделей Tecno оно не подходит. **KG5m** (тот же Spark Go 2022, но с NFC) — отдельная
> модель: ядро/DTB от KG5 подходят, а тач у неё Novatek, для него нужен свой файл
> прошивки сенсора — см. [firmware/README.md](firmware/README.md).

---

## Как это устроено

В репозитории нет исходников Android — только workflow, который на runner'е GitHub:

1. клонирует **готовый minimal-manifest TWRP** — [`minimal-manifest-twrp/platform_manifest_twrp_aosp`](https://github.com/minimal-manifest-twrp/platform_manifest_twrp_aosp), ветка `twrp-11` (это и есть «builder»);
2. подкладывает **готовое проверенное дерево устройства KG5** — [`AradhayPlayChannel/twrp_tenma_v2_6761`](https://github.com/AradhayPlayChannel/twrp_tenma_v2_6761) (prebuilt kernel + DTB, recovery blobs, fstab, decrypt `/data`, MTP, touch);
3. собирает `bootimage` и публикует `boot.img`, `vbmeta-disabled.img` и `SHA256SUMS.txt` в Release и в Artifacts.

Отдельный быстрый workflow **«VBmeta (AVB off) · KG5»** (~1 минута) генерирует только
`vbmeta-disabled.img` — если нужен лишь этот файл, полную сборку ждать не обязательно.

Ссылки на источники и альтернативные готовые билдеры — в конце документа.

---

## Быстрый старт

1. Убедитесь, что эти файлы есть в ветке `main` (workflow должен лежать в основной ветке).
2. Откройте репозиторий на GitHub → вкладка **Actions**.
3. Слева выберите **«TWRP: Tecno Spark Go 2022 (KG5)»** → **Run workflow** → **Run workflow**.
   Параметры по умолчанию уже правильные — менять ничего не нужно.
4. Дождитесь окончания (первый раз ~1–1,5 часа: `repo sync` + холодная сборка на 2-ядерном раннере).
5. Готовый образ:
   * **Releases** — тег вида `twrp-kg5-<run_id>`, файл `twrp-kg5-boot.img`;
   * либо **Artifacts** внизу страницы запуска (`twrp-kg5-<номер>`).
6. Прошейте по инструкции: **[docs/FLASHING.md](docs/FLASHING.md)**.

### Уже собранные файлы

* `twrp-kg5-boot.img` — [Release `twrp-kg5-52141190090`](https://github.com/calfetka6/Twrp_tecno2022/releases/tag/twrp-kg5-52141190090);
* `vbmeta-disabled.img` — [Release `vbmeta-kg5-52152232708`](https://github.com/calfetka6/Twrp_tecno2022/releases/tag/vbmeta-kg5-52152232708);
* контрольные суммы — в `SHA256SUMS.txt` рядом с файлами.

> ⚠️ **Образ из Release `twrp-kg5-52141190090` прошить нельзя:** его размер —
> 67108864 байта (64 МиБ), а раздел `boot` на KG5 — всего 33554432 байта
> (32 МиБ), загрузчик отвечает `remote: 'size too large'`. Причина — неверный
> `BOARD_BOOTIMAGE_PARTITION_SIZE := 67108864` в дереве устройства: `avbtool`
> дополняет образ нулями ровно до этого размера. Workflow сборки теперь сам
> исправляет размер на 33554432 в клонируемом дереве и отказывается публиковать
> образ больше раздела — просто запустите сборку заново и возьмите новый образ
> (его размер — ровно 33554432 байта). Вручную образ не «обрезайте»: в конце
> файла лежит AVB footer, обрезанный файл может не приняться загрузчиком.

> Репозиторий сейчас **приватный**: запуск workflow в приватном репозитории тратит минуты
> GitHub Actions (бесплатный лимит — 2000 минут/месяц, одна сборка ~1–1,5 часа).
> Если сделать репозиторий публичным, минуты не расходуются.

### Параметры запуска

Все параметры необязательно трогать — значения по умолчанию рабочие.

| Input | По умолчанию | Зачем |
| --- | --- | --- |
| `MANIFEST_URL` | `.../platform_manifest_twrp_aosp` | готовый манифест TWRP |
| `MANIFEST_BRANCH` | `twrp-11` | ветка = Android 11 tree (как в стоке) |
| `DEVICE_TREE_URL` | `.../twrp_tenma_v2_6761` | готовое дерево устройства |
| `DEVICE_TREE_BRANCH` | `main` | ветка дерева |
| `DEVICE_PATH` | `device/tecno/kg5` | куда его положить в исходниках |
| `DEVICE_NAME` | `kg5` | имя продукта (`out/target/product/kg5`) |
| `MAKEFILE_NAME` | `twrp_kg5` | lunch-цель |
| `BUILD_TARGET` | `boot` | `boot` → `boot.img` (для KG5 нужен именно boot) |
| `UPLOAD_RELEASE` | `true` | публиковать Release с образом |

Если положить дерево в сам репозиторий в папку `device/tecno/kg5`, workflow
использует **локальную** копию вместо клонирования — удобно, когда нужно поправить
яркость, offsets или подменить kernel/DTB под свою прошивку.

## Приложение-установщик (Windows и Linux)

Есть готовое приложение, которое делает всё автоматически: находит телефон, скачивает
образ, снимает бэкап `boot`/`vbmeta`, отключает AVB, прошивает TWRP в неактивный слот и
умеет возвращать сток одной командой.

* **GUI + CLI**, только стандартная библиотека Python (Tkinter, urllib, subprocess);
* готовые файлы — в Release с тегом `installer-…` (собираются workflow
  **«Installer build (Windows + Linux)»**): `twrp-installer.exe` для Windows,
  `twrp-installer` для Linux x86_64 и `twrp-installer-arm64` для Linux arm64 —
  актуальная сборка
  **[installer-52158704861](https://github.com/calfetka6/Twrp_tecno2022/releases/tag/installer-52158704861)**;
* если `adb`/`fastboot` не установлены, приложение может скачать официальные platform-tools;
* умеет прошивать **GSI** с ПК в логический `system` внутри `super` (через fastbootd,
  сам `super` не перезаписывается) и автоматически ставить после этого выбранные
  приложения — либо как системные в `/system/app`, либо обычной установкой после загрузки:
  кнопка «Прошить GSI…» в GUI или команда `twrp-installer gsi --image system.img --app myapp.apk`.

Подробная инструкция: **[docs/INSTALLER.md](docs/INSTALLER.md)**.

---

## Прошивка (кратко)

Подробно, с бэкапом и восстановлением после «кирпича»: **[docs/FLASHING.md](docs/FLASHING.md)**.

```bash
# 0) Бэкап стоковых boot/vbmeta через mtkclient — обязательно!
# 1) Отключить проверку AVB
fastboot --disable-verity --disable-verification flash vbmeta_a vbmeta-disabled.img
fastboot --disable-verity --disable-verification flash vbmeta_b vbmeta-disabled.img

# 2) Узнать активный слот и размер раздела (образ должен быть не больше него)
fastboot getvar current-slot          # например: a
fastboot getvar partition-size:boot_b # ожидается 33554432 или 0x2000000

# 3) Прошить TWRP в НЕАКТИВНЫЙ слот (a → boot_b)
fastboot flash boot_b twrp-kg5-boot.img
fastboot --set-active=b
fastboot reboot recovery              # или: adb reboot recovery

# 4) После работы вернуть стоковый слот
fastboot --set-active=a
fastboot reboot
```

Главное:

* recovery-раздела нет — образ ставится в `boot`, поэтому **не прошивайте оба слота**;
  один слот остаётся стоковым «аварийным»;
* раздел `boot` на KG5 — **32 МиБ (33554432 байта)**: образ больше этого размера
  (например, старая сборка на 64 МиБ) не прошьётся — `size too large`. Проверяйте
  размер файла перед прошивкой; установщик приложения делает это автоматически
  и останавливается до прошивки vbmeta;
* модифицированный `boot` загрузчик примет только с отключённой проверкой AVB;
* `vbmeta-disabled.img` — пустой vbmeta с флагами отключения проверки (штатный способ
  для MTK). Если после него телефон не загружается — верните стоковый vbmeta из бэкапа
  через mtkclient или прошейте его с теми же флагами;
* взять `vbmeta-disabled.img` можно из Release полной сборки, из отдельного workflow
  **«VBmeta (AVB off) · KG5»** (1 минута) или сгенерировать самому командой из
  [docs/FLASHING.md](docs/FLASHING.md#3-отключение-проверки-avb).

---

## Что работает (по данным дерева устройства)

Проверено авторами дерева на KG5:

* ✔ корректный размер экрана, тач, яркость, скриншоты (на KG5m с Novatek тач
  заработает после добавления `novatek_ts_fw.bin` — см. ниже);
* ✔ backup/restore на внутреннюю память, microSD и USB-OTG;
* ✔ ADB, MTP, sideload `update.zip`, USB mass storage;
* ✔ расшифровка `/data` (FBE v2 + metadata), шифрованные бэкапы;
* ✔ ext4/F2FS/exFAT, разметка SD, переключение слотов A/B;
* ✔ battery/temperature, reboot to bootloader/recovery, poweroff;
* ✖ «Reboot to system» из меню TWRP не работает — возвращайтесь в систему через
  переключение слота (`fastboot --set-active=a`), как в инструкции.

Известные мелочи:

* ошибка монтирования хранилища — переключите файловую систему на ext4 и обратно на f2fs
  (Wipe → Advanced Wipe → Repair or Change File System);
* образ собран с kernel/DTB из стоковой прошивки 2023 года. Если на вашей версии
  прошивки не работает тач/экран — подложите kernel и DTB из своего стокового `boot.img`
  в `prebuilt/` дерева и пересоберите;
* **KG5m: тач не работает, а экран работает.** Драйвер Novatek (`mtk-tpd`) поднимается,
  но при входе в recovery на resume просит файл `novatek_ts_fw.bin`, которого нет в
  дереве upstream (там только `focaltech_ts_fw.bin`). В dmesg это выглядит как
  `Direct firmware load for novatek_ts_fw.bin failed with error -2`. Лечение: снять
  файл со своего телефона и положить в `firmware/novatek_ts_fw.bin` — сборка подхватит
  его сама. Подробно — в [firmware/README.md](firmware/README.md).

---

## Генерация дерева из своей прошивки

Если у вас другой регион/версия KG5, пригодится второй workflow
**«TWRP device tree generator (twrpdtgen)»**:

1. Actions → **TWRP device tree generator (twrpdtgen)** → Run workflow;
2. `IMAGE_URL` — прямая ссылка на стоковый `boot.img` (для A/B-устройств нужен именно
   `boot.img`, не `recovery.img`);
3. на выходе zip с деревом (`output/<производитель>/<codename>`).

Дерево можно положить в `device/tecno/kg5` этого репозитория и запустить основную сборку —
workflow подхватит локальную копию. Но учтите: автоматически сгенерированное дерево почти
всегда требует ручной доводки (fstab, decrypt, touch, яркость), поэтому по умолчанию
используется уже проверенное готовое дерево.

---

## Готовые репозитории, которые используются/пригодятся

| Репозиторий | Что это |
| --- | --- |
| [`minimal-manifest-twrp/platform_manifest_twrp_aosp`](https://github.com/minimal-manifest-twrp/platform_manifest_twrp_aosp) | минимальный манифест TWRP (ветки `twrp-11`, `twrp-12.1`, …) |
| [`AradhayPlayChannel/twrp_tenma_v2_6761`](https://github.com/AradhayPlayChannel/twrp_tenma_v2_6761) | актуальное готовое дерево KG5 (используется здесь) |
| [`AradhayPlayChannel/twrp_device_tree_tenma`](https://github.com/AradhayPlayChannel/twrp_device_tree_tenma) | первая стабильная версия дерева + свой workflow-билдер |
| [`twrpdtgen/twrpdtgen`](https://github.com/twrpdtgen/twrpdtgen) | генератор TWRP-дерева из stock `boot.img`/`recovery.img` |
| [`LineageOS/android_external_avb`](https://github.com/LineageOS/android_external_avb) | `avbtool.py` (python3) + тестовые ключи для `vbmeta` |
| [`azwhikaru/Action-TWRP-Builder`](https://github.com/azwhikaru/Action-TWRP-Builder) | универсальный GitHub Actions билдер TWRP (если нужен другой движок) |
| [`dextterblog/Twrp-builder`](https://github.com/dextterblog/Twrp-builder) | ещё один actions-билдер (использовался для KG5j) |

---

## Структура репозитория

```
.github/workflows/
  build-twrp.yml       # основная сборка TWRP для KG5
  build-installer.yml  # сборка приложения для Windows и Linux (PyInstaller)
  make-vbmeta.yml      # быстрая генерация vbmeta-disabled.img (AVB off)
  twrpdtgen.yml        # генерация дерева из стокового образа
installer/             # приложение-установщик (GUI + CLI)
  launcher.py
  twrpinstaller/       # код приложения
  tests/               # unit-тесты
docs/
  FLASHING.md          # прошивка, слоты A/B, AVB, восстановление
  INSTALLER.md         # приложение-установщик: GUI, CLI, сборка
firmware/
  README.md            # прошивка тача Novatek для KG5m (novatek_ts_fw.bin)
README.md
```

---

## Благодарности и лицензии

* TWRP — [Team Win Recovery Project](https://twrp.me/) (GPL).
* Дерево устройства KG5 — [AradhayPlayChannel](https://github.com/AradhayPlayChannel/twrp_tenma_v2_6761) (GPL-3.0).
* Минимальный манифест — minimal-manifest-twrp (Apache-2.0/GPL, как в AOSP).
* `slimhub_actions`, `setup-java`, `upload-artifact`, `action-gh-release` — соответствующие авторы.

Workflow и документация в этом репозитории — просто обвязка над этими проектами.
