# Прошивка TWRP на Tecno Spark Go 2022 (TECNO KG5)

Инструкция для образа `twrp-kg5-boot.img`, собранного этим репозиторием.

> ⚠️ **Прочитайте до конца и сделайте бэкап.** Разблокировка загрузчика стирает все
> данные. Неверная прошивка разделов `boot`/`vbmeta` → устройство не загрузится.
> Восстановление возможно почти всегда (mtkclient / SP Flash Tool), но требует
> стоковой прошивки и ПК. Всё на ваш риск.

---

## 0. Особенности KG5, которые важно понять

* На KG5 **нет раздела recovery** — TWRP ставится в раздел `boot`
  (`BOARD_USES_RECOVERY_AS_BOOT`). То есть образ в слоте заменяет собой загрузку
  Android из этого слота.
* Устройство **A/B**: есть `boot_a` и `boot_b`. Активный слот выбирает загрузчик.
* Поэтому безопасная схема — **прошить TWRP в неактивный слот**, переключиться на него,
  поработать и вернуть активным стоковый слот. Один слот всегда остаётся рабочим.
* Загрузчик проверяет `boot` через AVB. Модифицированный образ он примет только после
  отключения проверки (`vbmeta` с `--disable-verity --disable-verification`).
* `super` (system/vendor/product) — общий для слотов (Virtual A/B), данные не стираются
  при переключении слота.

Что понадобится:

* разблокированный загрузчик;
* ПК с `adb`/`fastboot` ([platform-tools](https://developer.android.com/tools/releases/platform-tools));
* [mtkclient](https://github.com/bkerler/mtkclient) для бэкапа и восстановления;
* заряженный телефон (>50%), исправный USB-кабель, желательно USB 2.0.

---

## 1. Бэкап стоковых разделов (обязательно)

Сначала снимаем `boot_a`, `boot_b`, `vbmeta_a`, `vbmeta_b` — это «страховка»,
через которую телефон возвращается в строй.

Установка mtkclient:

```bash
git clone https://github.com/bkerler/mtkclient
cd mtkclient
pip install -r requirements.txt
```

Вход в BROM-режим MTK:

1. Выключите телефон полностью.
2. Зажмите **Vol+ и Vol−** и, не отпуская, подключите USB-кабель к ПК.
3. Через 3–5 секунд отпустите — телефон определится как MTK BROM/Preloader.

> Windows: нужны драйверы **MediaTek USB VCOM** (и отключённая проверка подписи
> драйверов). Linux: запускайте `sudo` и настройте udev-правила из репозитория mtkclient.
> Если BROM не ловится — попробуйте зажать только **Vol+** и подключить кабель,
> либо **Vol−**. Иногда помогает начать зажимать кнопки уже после подключения кабеля.

Проверка и дамп:

```bash
python mtk.py printgpt                       # покажет таблицу разделов
python mtk.py r boot_a   boot_a.img
python mtk.py r boot_b   boot_b.img
python mtk.py r vbmeta_a vbmeta_a.img
python mtk.py r vbmeta_b vbmeta_b.img
```

Полный дамп (место на диске — десятки ГБ, зато восстанавливается всё):

```bash
python mtk.py rl stock_dump
```

Сложите файлы в надёжное место (не только на телефон).

---

## 2. Разблокировка загрузчика

1. Настройки → «Для разработчиков» → включить **OEM unlocking** и **USB debugging**.
2. Подключите телефон, разрешите отладку:

   ```bash
   adb devices
   adb reboot bootloader
   fastboot devices
   ```

3. Разблокируйте:

   ```bash
   fastboot flashing unlock
   # если команда не поддерживается:
   # fastboot oem unlock
   ```

4. Подтвердите на экране телефона (кнопки громкости + питание). **Данные будут стёрты.**
5. `fastboot reboot`.

После разблокировки при загрузке может появляться предупреждение об «оранжевом»
состоянии загрузчика — это нормально.

---

## 3. Отключение проверки AVB

Прошейте `vbmeta` с флагами отключения. Файл `vbmeta-disabled.img`:

* лежит в Release полной сборки TWRP (рядом с `boot.img`);
* либо берётся из Release отдельного workflow **«VBmeta (AVB off) · KG5»** (1 минута);
* либо генерируется локально:

  ```bash
  curl -fsSLO https://raw.githubusercontent.com/LineageOS/android_external_avb/lineage-24.0/avbtool.py
  curl -fsSL https://raw.githubusercontent.com/LineageOS/android_external_avb/lineage-24.0/test/data/testkey_rsa2048.pem -o testkey.pem
  python3 avbtool.py make_vbmeta_image --algorithm SHA256_RSA2048 \
      --key testkey.pem --flags 3 --output vbmeta-disabled.img
  ```

Можно вместо него использовать `vbmeta_a.img`/`vbmeta_b.img` из своего бэкапа — они
тоже подойдут с этими флагами.

```bash
fastboot --disable-verity --disable-verification flash vbmeta_a vbmeta-disabled.img
fastboot --disable-verity --disable-verification flash vbmeta_b vbmeta-disabled.img
```

Если fastboot ругается на `vbmeta_a` — попробуйте без слота:

```bash
fastboot --disable-verity --disable-verification flash vbmeta vbmeta-disabled.img
```

> `vbmeta-disabled.img` — пустой vbmeta (`avbtool make_vbmeta_image --flags 3`),
> стандартный способ отключить проверку на MTK. Если после прошивки телефон не
> загружается, верните стоковый `vbmeta` из бэкапа:
>
> ```bash
> python mtk.py w vbmeta_a vbmeta_a.img
> python mtk.py w vbmeta_b vbmeta_b.img
> ```
>
> После этого можно попробовать прошить стоковый `vbmeta` с теми же флагами
> `--disable-verity --disable-verification` либо оставить всё как есть и пользоваться
> TWRP без отключения AVB (если загрузчик разрешает загрузку модифицированного `boot`
> на разблокированном устройстве).

---

## 4. Прошивка TWRP в неактивный слот

> ⚠️ **Сначала проверьте размер образа.** Раздел `boot` на KG5 — 33554432 байта
> (32 МиБ). Образ больше раздела загрузчик не прошьёт (`remote: 'size too large'`).
> Именно такой — 67108864 байта (64 МиБ) — лежит в старом Release
> `twrp-kg5-52141190090`: он собран с неверным
> `BOARD_BOOTIMAGE_PARTITION_SIZE := 67108864` в дереве устройства, и `avbtool`
> дополнил его нулями до 64 МиБ. Такой файл не «обрезайте» вручную (в конце
> лежит AVB footer) — пересоберите образ workflow сборки: он теперь сам ставит
> правильный размер 33554432 в дерево и не публикует образ больше раздела.
> Проверка вручную:
>
> ```bash
> stat -c%s twrp-kg5-boot.img        # Linux: должно быть <= 33554432
> # Windows PowerShell: (Get-Item .\twrp-kg5-boot.img).Length
> fastboot getvar partition-size:boot_b   # 33554432 или 0x2000000
> ```

Узнайте текущий активный слот:

```bash
fastboot getvar current-slot
```

Дальше пример для активного слота **a** (если у вас `b` — просто поменяйте местами
`a` и `b` в командах):

```bash
# TWRP -> неактивный слот b
fastboot flash boot_b twrp-kg5-boot.img

# сделать слот b активным
fastboot --set-active=b
# в некоторых версиях fastboot:
# fastboot set_active b

# загрузиться в recovery
fastboot reboot recovery
# если не поддерживается:
# fastboot reboot  -> и потом: adb reboot recovery
```

**Вход в TWRP:**

* `fastboot reboot recovery` / `adb reboot recovery`;
* либо выключить телефон и зажать **Vol+ + Power** (комбинация recovery на Tecno);
* если после `fastboot reboot` загрузился Android (нормальная загрузка слота b) —
  просто выполните `adb reboot recovery`.

Не прошивайте TWRP сразу в оба слота: второй слот — ваша страховка.

### Через mtkclient (если fastboot недоступен)

```bash
python mtk.py w boot_b twrp-kg5-boot.img
```

Переключить активный слот mtkclient не умеет — это делается через fastboot или из TWRP
(меню **Reboot → Slot**). Если fastboot совсем недоступен: прошейте TWRP в **активный**
слот (`boot_a`), входите в recovery кнопками, а возвращаетесь, записав обратно стоковый
`boot_a.img` тем же mtkclient.

---

## 5. Работа в TWRP

1. На первом экране разрешите изменения (**Swipe to Allow Modifications**), иначе
   backup/restore работать не будут.
2. Если `/data` зашифрован — введите PIN/графический ключ, когда TWRP попросит
   (расшифровка FBE v2 поддерживается).
3. Первым делом сделайте бэкап: **Backup → Boot, System Image, Vendor Image, Data**.
4. Дальше — что нужно: Magisk/патчи, установка zip, очистка данных, восстановление.
5. MTP: **Mount → Enable MTP**, чтобы видеть файлы с ПК. ADB работает сразу.
6. Для USB-OTG (флешка/мышь/клавиатура) — **Mount → USB OTG**.

Полезно знать:

* «Reboot to system» из меню TWRP на KG5 не работает — выходите через переключение слота.
* Ошибка монтирования хранилища: **Wipe → Advanced Wipe → Repair or Change File System**,
  переключите на `ext4`, затем обратно на `f2fs`.

---

## 6. Возврат в стоковую систему

```bash
fastboot --set-active=a      # ваш стоковый слот
fastboot reboot
```

Или из TWRP: **Reboot → Slot A** (в дереве есть `bootctl` и MTK boot HAL).

Слот с TWRP останется на месте — в него можно вернуться в любой момент, снова
переключив активный слот на `b`.

---

## 7. Если что-то пошло не так

| Симптом | Что делать |
| --- | --- |
| Загрузка падает в recovery/цикл | `fastboot --set-active=a` и `fastboot reboot` |
| После прошивки всё время грузится TWRP, Android не запускается | Активен слот с TWRP в `boot` — это ожидаемо: TWRP заменяет загрузку Android из этого слота. Активируйте стоковый слот: `fastboot --set-active=<стоковый> reboot` (текущий активный слот покажет `fastboot getvar current-slot`, стоковый — противоположный). Если в систему этого слота прошили GSI, в нём должен быть стоковый `boot` (не TWRP) и отключённая проверка AVB |
| «Your device has failed verification», не грузится | перепрошейте `vbmeta` с `--disable-verity --disable-verification` или стоковый `vbmeta` из бэкапа |
| Не работает тач, экран работает (KG5m: `getevent` видит `mtk-tpd`, в dmesg `Direct firmware load for novatek_ts_fw.bin failed with error -2`) | в дереве upstream нет прошивки тача Novatek — снять `novatek_ts_fw.bin` со своего телефона (`adb pull` из смонтированного vendor), положить в `firmware/` репозитория и пересобрать — см. [firmware/README.md](../firmware/README.md) |
| Не работает тач/экран в TWRP | kernel/DTB в дереве не от вашей прошивки — см. README (подложить свои и пересобрать) |
| Не монтируется `/data` | введите PIN/ключ; если не помогает — Format Data (стирает данные) |
| `remote: 'size too large'`, `skip copying ... avb footer (partition size: 33554432, image size: 67108864)` | образ больше раздела boot (32 МиБ). Старая сборка на 64 МиБ не прошьётся — пересоберите образ (workflow теперь ставит `BOARD_BOOTIMAGE_PARTITION_SIZE=33554432` и проверяет размер перед публикацией) |
| `remote: not allowed in locked state` | загрузчик не разблокирован (шаг 2) |
| fastboot не видит телефон | другой кабель/порт, переустановить platform-tools, на Windows — драйверы |
| Телефон вообще не включается | BROM через mtkclient: `python mtk.py w boot_a boot_a.img`, при необходимости `python mtk.py wl stock_dump` |
| Всё плохо | SP Flash Tool + стоковая прошивка именно для KG5 (ваш регион) |

Полное восстановление из дампа mtkclient:

```bash
python mtk.py wl stock_dump
```

> Если телефон не входит в BROM: держите зажатыми **Vol+ и Vol−** при подключении USB,
> попробуйте другой порт/кабель, на Windows поставьте драйвер MediaTek VCOM и отключите
> проверку подписи драйверов, на Linux запускайте через `sudo`.

---

## 8. Частые вопросы

**Нужно ли стирать данные при прошивке TWRP?**
Нет. Стирание происходит только при разблокировке загрузчика и при Format Data.

**Можно ли оставить TWRP в слоте b навсегда?**
Можно, но тогда Android будет грузиться из слота a, а обновления системы (OTA) могут
переключать слоты. Надёжнее держать TWRP в неактивном слоте и переключаться по мере
необходимости.

**Безопасно ли прошивать `vbmeta-disabled.img`?**
Это отключает проверку целостности. Для кастомного recovery это обычно необходимо,
но после этого устройство меньше защищено. Стоковый `vbmeta` со своего устройства
с теми же флагами — предпочтительнее.

**Где взять стоковую прошивку?**
В сообществах Tecno KG5 (4PDA, XDA, Telegram) или из фирменного обновления; для
SP Flash Tool нужны scatter/DA под MT6761 и именно KG5.
