# Приложение-установщик TWRP (Windows, Linux x86_64 и arm64)

`twrp-installer` — небольшое приложение, которое делает всё «в один клик»:

1. находит телефон (через `adb`/`fastboot`);
2. скачивает актуальный `boot.img` с TWRP (и `vbmeta-disabled.img`) из Releases этого репозитория;
3. снимает бэкап `boot_a/boot_b/vbmeta_a/vbmeta_b` через `fastboot fetch`;
4. отключает проверку AVB (`--disable-verity --disable-verification`);
5. прошивает TWRP **в неактивный слот A/B**;
6. переключает активный слот и перезагружает в recovery;
7. умеет возвращать стоковые разделы из бэкапа одной командой.

Есть графический интерфейс (по умолчанию) и командный режим для скриптов/автоматизации.

> ⚠️ Приложение не отменяет правила безопасности: загрузчик должен быть разблокирован,
> а бэкап — снят. Если `fastboot fetch` не поддерживается вашим загрузчиком, полный
> бэкап нужно сделать через [mtkclient](https://github.com/bkerler/mtkclient).

---

## Где взять

Готовые файлы собираются workflow **«Installer build (Windows + Linux)»** и лежат в
Release с тегом `installer-…`. Актуальная сборка — **`installer-52158704861`**
([страница релиза](https://github.com/calfetka6/Twrp_tecno2022/releases/tag/installer-52158704861)):

| файл | размер | для чего |
| --- | --- | --- |
| `twrp-installer.exe` | 12.2 МБ | Windows 10/11 x64, запуск двойным щелчком |
| `twrp-installer` | 11.5 МБ | Linux x86_64 (`chmod +x` перед запуском) |
| `twrp-installer-linux-x86_64.tar.gz` | 11.4 МБ | то же в архиве |
| `twrp-installer-arm64` | 11.3 МБ | Linux arm64 / aarch64 (`chmod +x` перед запуском) |
| `twrp-installer-linux-arm64.tar.gz` | 11.2 МБ | то же в архиве |
| `SHA256SUMS.txt` | 454 Б | контрольные суммы всех файлов |

`uname -m` подскажет, какой файл нужен: `x86_64` → `twrp-installer`,
`aarch64`/`arm64` → `twrp-installer-arm64`.

Проверка суммы: `sha256sum -c SHA256SUMS.txt` (Linux) или
`Get-FileHash .\twrp-installer.exe -Algorithm SHA256` (Windows).

Собрать самому: **Actions → Installer build (Windows + Linux) → Run workflow**
(включённый `UPLOAD_RELEASE` публикует файлы в Release).

---

## Требования

| | |
| --- | --- |
| ОС | Windows 10/11 x64; Linux x86_64 и arm64 (Ubuntu 22.04+, Debian 12+, Fedora 36+, Raspberry Pi OS 64-bit) |
| Телефон | TECNO KG5 (Spark Go 2022), разблокированный загрузчик |
| Кабель | исправный USB, желательно USB 2.0 |
| adb/fastboot | приложение найдёт их в `PATH`, рядом с собой или в своём каталоге; при отсутствии — скачает официальные platform-tools |
| GitHub token | только если репозиторий приватный (поле в GUI или переменная `GITHUB_TOKEN`) |

Linux: чтобы `adb` видел телефон без `sudo`, добавьте udev-правила Android
(`/etc/udev/rules.d/51-android.rules`) и пользователя в группу `plugdev`.

---

## Быстрый старт (GUI)

1. Запустите `twrp-installer.exe` (Windows), `./twrp-installer` (Linux x86_64)
   или `./twrp-installer-arm64` (Linux arm64).
2. Подключите телефон, включите «Отладка по USB».
3. В блоке **Устройство** нажмите **«Проверить»**:
   * «Android: …» — нажмите **«В fastboot»**, приложение перезагрузит телефон в загрузчик;
   * «Fastboot: …» — всё готово.
4. В блоке **Образ TWRP**:
   * оставьте «Скачать последний образ из GitHub» и нажмите **«Скачать образ»**
     (для приватного репозитория вставьте токен в поле ниже);
   * либо выберите «Указать файл» и укажите свой `boot.img` (+ `vbmeta-disabled.img`).
5. Проверьте параметры: бэкап включён, слот «авто (неактивный)», «Перезагрузить в recovery».
6. Нажмите **«Установить TWRP»** и подтвердите.
7. После завершения телефон загрузится в TWRP. В журнале будет путь бэкапа и команда
   возврата на сток.

Кнопки **«Только бэкап»** и **«Вернуть сток»** делают соответствующие операции отдельно.

Кнопка **«Прошить GSI…»** открывает отдельное окно прошивки GSI (Generic System Image)
с автоматической установкой выбранных приложений после прошивки — см. раздел
«Прошивка GSI и установка приложений» ниже.

---

## Командный режим (CLI)

```bash
# Проверить окружение и телефон
twrp-installer doctor

# Скачать образы из релизов (для приватного репо — токен)
twrp-installer --token "$GITHUB_TOKEN" download

# Полная установка: скачать образы и прошить
twrp-installer install --download --yes

# Установка из локальных файлов
twrp-installer install --image boot.img --vbmeta vbmeta-disabled.img

# Только бэкап разделов
twrp-installer backup

# Проверить целостность последнего бэкапа
twrp-installer backup --verify

# Вернуть стоковые boot/vbmeta из бэкапа
twrp-installer restore                 # последний бэкап
twrp-installer restore --backup-dir ./TWRP-Installer-Backups/20261227-181500

# Показать команды, ничего не меняя
twrp-installer install --download --dry-run -y

# Прошить GSI и установить приложения (подробно — раздел «Прошивка GSI» ниже)
twrp-installer gsi --image system.img --vbmeta vbmeta-disabled.img -y
twrp-installer gsi --image system.img --app myapp.apk --app ./apps/ -y
twrp-installer gsi --image system.img --app myapp.apk --apps-mode regular --wipe-data -y

# Скачать официальные platform-tools, если их нет
twrp-installer doctor --install-tools
```

Полезные флаги:

| Флаг | Значение |
| --- | --- |
| `--serial` | серийный номер, если подключено несколько устройств |
| `--slot a\|b` | явно выбрать слот (по умолчанию неактивный) |
| `--backup-dir` | куда сохранять бэкапы (по умолчанию `~/TWRP-Installer-Backups`) |
| `--no-backup` | не делать бэкап (опасно) |
| `--reboot recovery\|bootloader\|none` | что делать после прошивки |
| `--allow-unknown-device` | не проверять модель (не только KG5) |
| `--allow-active-slot` | разрешить прошивку в активный слот (не рекомендуется) |
| `--log-file` | дублировать вывод в файл |
| `-y/--yes` | без вопросов подтверждения |

Коды выхода: `0` — успех, `1` — ошибка/отмена, `2` — неверное использование,
`130` — прервано пользователем.

---

## Что происходит при установке

1. **Проверка образа** — файл должен начинаться с сигнатуры `ANDROID!` (это boot image).
2. **Подключение** — если телефон в Android, приложение само отправит его в bootloader.
3. **Проверки** — разблокирован ли загрузчик, модель (`product` содержит `kg5`),
   количество слотов, текущий слот.
4. **Проверка размера образа** — размер файла сравнивается с размером раздела
   `boot_<слот>` (`getvar partition-size:boot_<слот>`, для KG5 это 33554432 байта).
   Если образ больше раздела (старая сборка на 64 МиБ), приложение останавливается
   **до** бэкапа и до прошивки vbmeta и объясняет, что образ не прошьётся;
   устройство при этом не изменяется.
5. **Бэкап** — `fastboot fetch boot_a/boot_b/vbmeta_a/vbmeta_b` в
   `~/TWRP-Installer-Backups/<дата-время>/` + `state.json`, `README.txt` и SHA-256.
6. **AVB** — `fastboot --disable-verity --disable-verification flash vbmeta_<слот> vbmeta-disabled.img`.
7. **Прошивка** — `fastboot flash boot_<слот> boot.img` (слот неактивный!).
8. **Слот и перезагрузка** — `fastboot --set-active=<слот>`, `fastboot reboot recovery`.

Возврат на сток: `twrp-installer restore` прошивает `boot_<исходный слот>` и
`vbmeta_<исходный слот>` из бэкапа, включает исходный слот и перезагружает телефон.

---

## Прошивка GSI и установка приложений

GSI (Generic System Image) — готовый образ системного раздела от Google/прошивочных
сообществ (LineageOS GSI, crDroid и т.п.). На KG5/KG5m `system` — **логический**
раздел внутри `super` (dynamic partitions), поэтому GSI нельзя прошивать как
«весь super»: образ пишется в логический `system_<слот>` из режима **fastbootd**
(`fastboot reboot fastboot`), а метаданные `super` и остальные логические разделы
при этом не трогаются. Стоковая система в другом слоте остаётся рабочей.

> Для этого устройства (VNDK 30, MT6761) берите GSI от **Android 11**
> («a-only»/«arm64v8a» по описанию сборки). GSI от более новых Android на VNDK 30
> обычно не загружаются.

### Как прошить (GUI)

1. Подключите телефон в fastboot (кнопка GSI активна, когда найдены fastboot и adb).
2. Нажмите **«Прошить GSI…»** — откроется отдельное окно из четырёх шагов:
   1. **Образ GSI** — `system.img` (sparse или ext4; приложение само отклонит
      boot-образ, мусор и слишком маленький файл);
   2. **vbmeta** — необязательно, но рекомендуется `vbmeta-disabled.img` из релиза:
      он прошьётся с отключённой проверкой AVB, без чего GSI часто не загружается;
   3. **Слот и очистка** — «авто (текущий активный)» или явно `a`/`b`; галочка
      «стереть userdata», если GSI не загружается со старыми данными (полный сброс!);
   4. **Приложения** — список APK (можно добавлять файлы по одному или целую папку)
      и режим установки (см. ниже).
3. Нажмите **«Прошить GSI и установить приложения»** и подтвердите сводку.

### Режимы установки приложений

| Режим | Что происходит |
| --- | --- |
| **В систему (/system/app)** — по умолчанию | после прошивки приложение переключает активный слот на TWRP, монтирует только что прошитый `system_<слот>` и копирует каждый APK в `/system/app/<имя приложения>/<имя>.apk` с правами 755/644. Приложения становятся предустановленными системными — видны сразу после первого запуска GSI, без ручной установки |
| **Обычные (после загрузки)** | телефон перезагружается в GSI, ждёт `adb device` и ставит приложения обычным `adb install -r` — как из проводника; приложение можно потом удалить из настроек |
| **Не устанавливать** | прошивается только сам GSI |

Если приложений в списке нет, режим игнорируется и ставится только GSI.

### Как прошить (CLI)

```bash
# Только GSI (в текущий активный слот), без vbmeta
twrp-installer gsi --image system.img -y

# GSI + vbmeta с отключённой проверкой AVB
twrp-installer gsi --image system.img --vbmeta vbmeta-disabled.img -y

# GSI и приложения в /system/app (файл и папка можно смешивать, --app повторяется)
twrp-installer gsi --image system.img --app chat.apk --app ./apps/ -y

# Приложения обычной установкой после загрузки + очистка userdata
twrp-installer gsi --image system.img --app chat.apk --apps-mode regular --wipe-data -y

# Явный слот и «посмотреть, что будет», ничего не меняя
twrp-installer gsi --image system.img --slot b --dry-run -y
```

Флаги: `--slot auto|a|b` (по умолчанию `auto` — стоковый слот из последнего
бэкапа установщика; если бэкапа нет — текущий активный),
`--apps-mode system|regular`, `--wipe-data` (`fastboot -w` после прошивки),
`--timeout` — сколько секунд ждать устройство на каждом переходе
(по умолчанию 180).

### Что происходит по шагам

1. Проверяется, что файл похож на system image (sparse или ext4, не boot.img).
2. Телефон переводится в **fastbootd** (`fastboot reboot fastboot`), если ещё не там,
   и проверяется, что `system` действительно логический раздел.
3. `fastboot flash system system.img` в выбранный слот.
4. Если указан vbmeta — `fastboot --disable-verity --disable-verification flash vbmeta_<слот> …`.
5. Если включена очистка — `fastboot -w`.
6. Приложения устанавливаются выбранным способом (см. таблицу выше), телефон
   перезагружается в прошитую систему.

> Перед заменой системы в слоте полезно сделать в TWRP бэкап раздела System Image
> (Backup → System Image) — тогда стоковую систему можно вернуть из TWRP,
> не перепрошивая всю прошивку. Бэкапы boot/vbmeta в `~/TWRP-Installer-Backups`
> к system отношения не имеют: они нужны для возврата загрузчика, а не системы.

---

## Ограничения и частые проблемы

**`fastboot fetch` не поддерживается загрузчиком.** Приложение сообщит, какие разделы
снять не удалось, и по умолчанию остановится. Если загрузчик отвечает на `fetch`
`unknown command` (типично для MTK), приложение пробует только первый раздел и
сразу помечает остальные как неснятые, а не повторяет заведомо провальные попытки.
Сделайте полный бэкап через mtkclient:

```bash
python mtk.py rl stock_dump
```

и запустите установку с `--no-backup` (или повторите без флага `--backup`), понимая риск.

**«Образ не помещается в раздел» / `size too large`.** Образ больше раздела
`boot` на телефоне (у KG5 это 33554432 байта). Чаще всего это старая сборка на
64 МиБ (67108864 байта) из Release `twrp-kg5-52141190090`: она собрана с
неверным `BOARD_BOOTIMAGE_PARTITION_SIZE` и на KG5 не прошьётся ни в какой слот.
Пересоберите TWRP workflow сборки этого репозитория (исправление внесено туда)
и возьмите новый образ — его размер будет ровно 33554432 байта. Не обрезайте
образ вручную: в конце файла AVB footer, такой файл загрузчик может не принять.

**Windows SmartScreen** ругается на неподписанный exe — «Подробнее» → «Выполнить всё равно».

**Linux: `error while loading shared libraries` / старая glibc.** Оба бинарника собраны
на Ubuntu 22.04 (glibc 2.35) — x86_64 и arm64. На более старых системах запускайте
из исходников (см. ниже) или обновите дистрибутив.

**`Exec format error` на arm64.** Запущен x86_64-файл: возьмите `twrp-installer-arm64`
(проверка — `file ./twrp-installer-arm64` должен показать `ARM aarch64`).

**Телефон не виден.** Проверьте кабель/порт, драйверы (Windows: MediaTek/Google USB driver),
что включена отладка и подтверждён запрос на телефоне. Для Linux — udev-правила.

**Загрузчик заблокирован.** Включите «OEM unlocking» в настройках для разработчиков и
выполните `fastboot flashing unlock` (данные будут стёрты).

**Не работает тач, экран работает (KG5m).** Сенсор Novatek: драйвер поднимается
(`getevent -lp` показывает `mtk-tpd`), но при входе в recovery не может загрузить
прошивку — в dmesg `Direct firmware load for novatek_ts_fw.bin failed with error -2`.
В дереве upstream лежит только файл FocalTech. Снимите `novatek_ts_fw.bin` со своего
телефона (в текущем TWRP работает adb: `twrp mount vendor`, затем найти и pull файл),
положите в `firmware/` репозитория и пересоберите образ — инструкция:
[firmware/README.md](../firmware/README.md).

**Не работает тач/экран в TWRP** в других случаях. Значит kernel/DTB в образе не от
вашей версии прошивки — нужно пересобрать образ с вашими kernel/DTB (см. README)
и повторить установку.

---

## Сборка из исходников

```bash
python3 -m pip install "pyinstaller>=6.0"
python3 -m PyInstaller --onefile --name twrp-installer \
    --paths installer \
    --distpath installer/dist --workpath installer/build --specpath installer/build \
    --clean --noconfirm installer/launcher.py
```

Без сборки:

```bash
cd installer && PYTHONPATH=. python3 -m twrpinstaller          # GUI
cd installer && PYTHONPATH=. python3 -m twrpinstaller doctor   # CLI
```

Тесты:

```bash
PYTHONPATH=installer python3 -m unittest discover -s installer/tests -v
```

---

## Структура кода

```
installer/
  launcher.py              # точка входа для PyInstaller
  twrpinstaller/
    app.py                 # GUI по умолчанию, CLI при аргументах
    cli.py                 # команды install/restore/backup/doctor/download/gsi
    gui.py                 # Tkinter-интерфейс (+ окно прошивки GSI)
    installer.py           # сценарии установки и восстановления
    gsi.py                 # прошивка GSI в логический system + установка приложений
    backup.py              # бэкап разделов, state.json, проверка сумм
    device.py              # adb/fastboot: getvar, fetch, flash, слоты
    download.py            # GitHub Releases → boot.img/vbmeta
    tools.py               # поиск/скачивание platform-tools
    utils.py               # процессы, хеши, пути, форматирование
  tests/                   # unit-тесты (unittest)
```

Приложение использует только стандартную библиотеку Python (Tkinter, urllib,
subprocess) — никаких внешних зависимостей в рантайме.
