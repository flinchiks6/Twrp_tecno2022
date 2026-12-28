# Прошивка тачскрина Novatek (`novatek_ts_fw.bin`) для KG5m

В этой папке должен лежать файл `novatek_ts_fw.bin`, снятый **со своего телефона**.
Workflow сборки TWRP сам положит его в recovery-ramdisk
(`recovery/root/vendor/firmware/novatek_ts_fw.bin` в дереве устройства).

## Зачем он нужен

Тачскрин бывает двух видов:

* **FocalTech** (KG5/KG5h) — в дереве upstream уже лежит
  `recovery/root/vendor/firmware/focaltech_ts_fw.bin`, тач работает из коробки;
* **Novatek NVT-ts** (KG5m) — такого файла в дереве нет. Драйвер при входе
  в recovery делает suspend/resume и на resume скачивает прошивку чипа:

  ```
  [NVT-ts] nvt_ts_resume ... update_firmware_request 311: filename is novatek_ts_fw.bin
  NVT-ts spi2.0: Direct firmware load for novatek_ts_fw.bin failed with error -2
  ```

  Файла нет → прошивка не скачалась → сенсор не работает, хотя `getevent -lp`
  показывает устройство `mtk-tpd` (`event2`, 720×1600) и в dmesg видно
  `This is NVT touch IC`.

Чужие `novatek_ts_fw.bin` с GitHub/форумов подставлять нельзя: в файле прошивка
и конфигурация именно вашей панели, от другого устройства сенсор может не заработать.

## Как снять файл со своего телефона

Файл лежит в стоковой прошивке, обычно `/vendor/firmware/novatek_ts_fw.bin`.
Его можно достать прямо из текущего TWRP — тач для этого не нужен, работает adb:

```bash
adb shell
twrp mount vendor          # смонтировать раздел vendor (super) в /vendor
find /vendor /odm /system -name "novatek_ts_fw.bin" 2>/dev/null
exit
adb pull /vendor/firmware/novatek_ts_fw.bin .
ls -l novatek_ts_fw.bin
sha256sum novatek_ts_fw.bin
```

Если `find` показал другой путь (например, `/odm/firmware/...`) — pull именно его.

### Если `twrp mount vendor` падает с `Failed to mount '/vendor' (Invalid argument)`

На KG5 Virtual A/B: активный слот после прошивки TWRP — `b`, а реальный
раздел в `super` — `vendor_a` (снапшота `vendor_b` нет), поэтому mount по
имени `vendor` (slotselect → `vendor_b`) может падать. Варианты:

**Вариант 1 (проще) — снять файл из обычной Android.** Вернуться в стоковый слот:

```bat
adb reboot bootloader
fastboot --set-active=a
fastboot reboot
```

Дождаться загрузки Android, затем с ПК (команды по одной, не вставлять блоком
в шелл телефона):

```bash
adb shell ls -l /vendor/firmware/novatek_ts_fw.bin
adb pull /vendor/firmware/novatek_ts_fw.bin .
```

Если файла по этому пути нет — посмотреть `adb shell ls /vendor/firmware`
и `adb shell ls /odm/firmware` и pull найденный файл.

> На части прошивок этот путь не сработает: в обычной Android пользователь
> `shell` не имеет прав на `/vendor/firmware` — `ls`/`pull` отдадут
> `Permission denied`. Это Selinux, не поломка: файл на месте, просто без root
> его не прочитать. Тогда используйте вариант 2 (в TWRP adb идёт от root).

**Вариант 2 — не выходя из TWRP, смонтировать `vendor_a` вручную:**

```bash
adb shell "ls /dev/block/mapper"
adb shell "mkdir -p /mnt/vendor_stock; mount -t ext4 -o ro /dev/block/mapper/vendor_a /mnt/vendor_stock; ls /mnt/vendor_stock/firmware"
adb pull /mnt/vendor_stock/firmware/novatek_ts_fw.bin .
```

Команды в TWRP выполнять по одной через `adb shell "..."` с ПК: если вставить
несколько команд подряд в открытый шелл телефона, `twrp` может съесть их как
script file и команды исказятся.

**Вариант 3 — если mapper-устройства нет** (`ls /dev/block/mapper` пуст или
в нём нет `vendor_a`): в TWRP мышью нажать Reboot → Fastboot (режим fastbootd),
затем с ПК снять логический раздел целиком, уже без монтирования на телефоне:

```bat
fastboot fetch vendor_a vendor_a.img
```

`vendor_a.img` — ext4-образ раздела (сотни МБ). Достать файл из него на ПК:
в WSL/Linux — `debugfs -R "dump /firmware/novatek_ts_fw.bin novatek_ts_fw.bin" vendor_a.img`,
в Windows — открыть `vendor_a.img` архиватором 7-Zip и извлечь `firmware/novatek_ts_fw.bin`.

Альтернатива: скачать стоковую прошивку именно вашей версии KG5m
(`KG5m-H6125C-...`), распаковать `super.img`, вытащить из него `vendor`
и достать `firmware/novatek_ts_fw.bin` из vendor-образа — дольше, через телефон проще.

## Что сделать с файлом

1. Положить файл в эту папку как `firmware/novatek_ts_fw.bin` и закоммитить в репозиторий.
2. Запустить сборку TWRP (workflow «TWRP: Tecno Spark Go 2022 (KG5)»).
   В логе шага «Дерево устройства» должно появиться:
   `Прошивка Novatek в ramdisk: ... (<размер> байт)` — и не должно быть
   предупреждения про отсутствующий файл.
3. Прошить новый образ как обычно (см. `docs/FLASHING.md`) и проверить тач.

Если файл не положен, сборка всё равно проходит (воркфлоу пишет `::warning::`),
но образ будет с мёртвым тачем на KG5m — для KG5/KG5h с FocalTech ничего не меняется.
