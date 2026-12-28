"""Работа с устройством через adb/fastboot: поиск, getvar, бэкап, прошивка."""

from __future__ import annotations

import re
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable, Iterable, Optional, Sequence

from . import BOOT_IMAGE_MAGIC, DEVICE_PRODUCTS
from .utils import CommandResult, run_command, tail_lines

LogFn = Callable[[str], None]

GETVAR_TIMEOUT = 90
FLASH_TIMEOUT = 900
FETCH_TIMEOUT = 900


class DeviceError(RuntimeError):
    """Устройство не найдено, не в том режиме или команда не удалась."""


@dataclass
class AdbEntry:
    serial: str
    state: str  # device | unauthorized | offline | recovery | sideload


@dataclass
class DeviceInfo:
    """Сведения о найденном fastboot-устройстве."""

    serial: str
    product: Optional[str] = None
    current_slot: Optional[str] = None
    slot_count: int = 2
    unlocked: Optional[bool] = None
    mode: str = "fastboot"
    raw: dict = field(default_factory=dict)

    @property
    def product_short(self) -> str:
        return (self.product or "неизвестно").strip()

    @property
    def is_supported_product(self) -> bool:
        product = (self.product or "").lower().replace("_", "-")
        return any(item in product for item in DEVICE_PRODUCTS)

    def describe(self) -> str:
        slot = self.current_slot or "?"
        unlocked = {True: "да", False: "нет", None: "неизвестно"}[self.unlocked]
        return (
            f"device={self.product_short} · serial={self.serial} · "
            f"слот={slot} · разблокирован={unlocked}"
        )


def parse_getvar(output: str) -> dict:
    """Разобрать вывод ``fastboot getvar all``/``getvar <name>``.

    Поддерживаются строки вида ``current-slot: a``,
    ``(bootloader) current-slot: a`` и мусорные строки вроде ``Finished. Total time``.
    """

    values: dict = {}
    for raw_line in (output or "").splitlines():
        line = raw_line.strip()
        if not line:
            continue
        if line.startswith("(bootloader)"):
            line = line[len("(bootloader)"):].strip()
        if line.lower().startswith("finished."):
            continue
        if ": " in line:
            # ключи вида "has-slot:boot" тоже содержат двоеточие
            key, value = line.rsplit(": ", 1)
        elif ":" in line:
            key, value = line.split(":", 1)
        else:
            continue
        key = key.strip()
        value = value.strip()
        if not key or " " in key:
            continue
        if "FAILED" in value.upper():
            continue
        values[key] = value
    return values


def parse_slot(value: Optional[str]) -> Optional[str]:
    """Привести значение слота к ``a``/``b``."""

    if value is None:
        return None
    text = str(value).strip().lower()
    if not text:
        return None
    if text in {"a", "b", "_a", "_b"}:
        return text.replace("_", "")
    if text in {"0", "1"}:
        return "a" if text == "0" else "b"
    if text in {"slot_a", "slot_b"}:
        return text[-1]
    return None


def parse_int_size(value: object) -> Optional[int]:
    """Разобрать размер раздела из вывода fastboot.

    Загрузчики отдают размер по-разному: десятичным числом
    (``33554432``), hex-строкой (``0x2000000``) или с суффиксом.
    Возвращает ``None``, если числа в строке нет.
    """

    if value is None:
        return None
    if isinstance(value, int):
        return value if value > 0 else None
    text = str(value).strip()
    match = re.search(r"0x[0-9a-fA-F]+", text)
    if match:
        return int(match.group(0), 16)
    match = re.search(r"\d+", text)
    if match:
        return int(match.group(0))
    return None


def parse_avb_footer_warning(output: str) -> dict:
    """Разобрать предупреждение fastboot про AVB-footer.

    Пример строки хостового fastboot при слишком большом образе::

        Warning: skip copying boot_b image avb footer
        (boot_b partition size: 33554432, boot_b image size: 67108864).

    Возвращает словарь вида ``{"partition_size": 33554432,
    "image_size": 67108864}`` (ключи могут отсутствовать).
    """

    values: dict = {}
    text = output or ""
    match = re.search(r"partition size:\s*(\d+)", text, re.IGNORECASE)
    if match:
        values["partition_size"] = int(match.group(1))
    match = re.search(r"image size:\s*(\d+)", text, re.IGNORECASE)
    if match:
        values["image_size"] = int(match.group(1))
    return values


def inactive_slot(current: Optional[str]) -> str:
    """Неактивный слот: если текущий ``a`` — вернуть ``b``, и наоборот."""

    return "b" if parse_slot(current) != "b" else "a"


def validate_boot_image(path: Path) -> None:
    """Убедиться, что файл похож на Android boot image."""

    image = Path(path)
    if not image.is_file():
        raise DeviceError(f"Файл образа не найден: {image}")
    size = image.stat().st_size
    if size < 1024 * 1024:
        raise DeviceError(f"Файл слишком мал для boot image: {size} байт")
    with image.open("rb") as handle:
        header = handle.read(8)
    if header != BOOT_IMAGE_MAGIC:
        raise DeviceError(
            "Это не Android boot image: ожидалась сигнатура ANDROID! в первых 8 байтах. "
            "Проверьте, что выбран именно boot.img с TWRP."
        )


def list_adb_devices(adb: Path) -> list:
    result = run_command([adb, "devices"], timeout=30)
    entries: list = []
    for line in (result.stdout or "").splitlines():
        line = line.strip()
        if not line or line.startswith("List of devices"):
            continue
        parts = line.split()
        if len(parts) >= 2:
            entries.append(AdbEntry(serial=parts[0], state=parts[1]))
    return entries


def list_fastboot_devices(fastboot: Path) -> list:
    return [serial for serial, _mode in list_fastboot_modes(fastboot)]


def list_fastboot_modes(fastboot: Path) -> list:
    """Пары ``(serial, режим)`` из ``fastboot devices`` (``fastboot``/``fastbootd``)."""

    result = run_command([fastboot, "devices"], timeout=30)
    entries = []
    for line in (result.stdout or "").splitlines():
        parts = line.split()
        if len(parts) >= 2 and parts[1] in {"fastboot", "fastbootd"}:
            entries.append((parts[0], parts[1]))
    return entries


def list_fastbootd_devices(fastboot: Path) -> list:
    """Серийники устройств именно в fastbootd (нужен для логических разделов)."""

    return [serial for serial, mode in list_fastboot_modes(fastboot) if mode == "fastbootd"]


def reboot_to_bootloader(adb: Path, serial: Optional[str] = None, *, log: LogFn = lambda _: None) -> None:
    args: Sequence[str] = [str(adb)]
    if serial:
        args = [str(adb), "-s", serial]
    args = list(args) + ["reboot", "bootloader"]
    log("Перезагрузка устройства в режим bootloader...")
    run_command(args, timeout=60)
    time.sleep(3)


def wait_for_fastboot(
    fastboot: Path,
    *,
    serial: Optional[str] = None,
    timeout: float = 120.0,
    log: LogFn = lambda _: None,
) -> str:
    """Ждать появления устройства в режиме fastboot."""

    deadline = time.time() + timeout
    announced = False
    while time.time() < deadline:
        serials = list_fastboot_devices(fastboot)
        if serial and serial in serials:
            return serial
        if serials and not serial:
            return serials[0]
        if not announced:
            log("Ожидание устройства в режиме fastboot (bootloader)...")
            announced = True
        time.sleep(2)
    hint = (
        "Устройство не появилось в fastboot. Проверьте кабель, драйверы "
        "(Windows: MediaTek/Google USB driver) и что загрузчик разблокирован."
    )
    if serial:
        hint += f" Ожидался serial={serial}."
    raise DeviceError(hint)


def wait_for_fastbootd(
    fastboot: Path,
    *,
    serial: Optional[str] = None,
    timeout: float = 120.0,
    log: LogFn = lambda _: None,
) -> str:
    """Ждать появления устройства в режиме fastbootd."""

    deadline = time.time() + timeout
    announced = False
    while time.time() < deadline:
        serials = list_fastbootd_devices(fastboot)
        if serial and serial in serials:
            return serial
        if serials and not serial:
            return serials[0]
        if not announced:
            log("Ожидание устройства в режиме fastbootd...")
            announced = True
        time.sleep(2)
    hint = (
        "Устройство не появилось в fastbootd. Нужен режим fastbootd (логические "
        "разделы внутри super), а не обычный fastboot загрузчика."
    )
    if serial:
        hint += f" Ожидался serial={serial}."
    raise DeviceError(hint)


def wait_for_adb_device(
    adb: Path,
    *,
    serial: Optional[str] = None,
    timeout: float = 180.0,
    states: Iterable[str] = ("device",),
    log: LogFn = lambda _: None,
) -> str:
    """Ждать устройство в adb в одном из нужных состояний (device/recovery)."""

    wanted = set(states)
    deadline = time.time() + timeout
    announced = False
    while time.time() < deadline:
        ready = [entry for entry in list_adb_devices(adb) if entry.state in wanted]
        if serial:
            if any(entry.serial == serial for entry in ready):
                return serial
        elif ready:
            return ready[0].serial
        if not announced:
            log(f"Ожидание устройства в adb ({'/'.join(sorted(wanted))})...")
            announced = True
        time.sleep(2)
    raise DeviceError(
        f"Устройство не появилось в adb в состоянии {sorted(wanted)} за {timeout:.0f} с. "
        "Проверьте кабель и разрешение отладки по USB на экране телефона."
    )


def _adb_args(adb: Path, serial: Optional[str], rest: Sequence[str]) -> list:
    command = [str(adb)]
    if serial:
        command.extend(["-s", serial])
    command.extend(str(arg) for arg in rest)
    return command


def adb_shell(
    adb: Path,
    command: str,
    *,
    serial: Optional[str] = None,
    timeout: float = 180.0,
) -> str:
    """Выполнить одну shell-команду на телефоне, вернуть вывод."""

    result = run_command(_adb_args(adb, serial, ["shell", command]), timeout=timeout)
    if not result.ok:
        raise DeviceError(
            f"Команда на устройстве не выполнилась: {command}\n{tail_lines(result.output)}"
        )
    return result.output


def adb_push(
    adb: Path,
    local: Path,
    remote: str,
    *,
    serial: Optional[str] = None,
    timeout: float = 900.0,
) -> None:
    """Скопировать файл с ПК на телефон (``adb push``)."""

    result = run_command(
        _adb_args(adb, serial, ["push", str(local), remote]), timeout=timeout
    )
    if not result.ok:
        raise DeviceError(
            f"Не удалось скопировать {local} на устройство ({remote}).\n"
            f"{tail_lines(result.output)}"
        )


def adb_install(
    adb: Path,
    apk: Path,
    *,
    serial: Optional[str] = None,
    timeout: float = 900.0,
) -> "CommandResult":
    """Обычная установка APK (``adb install -r``); результат не бросает, возвращаем его."""

    return run_command(
        _adb_args(adb, serial, ["install", "-r", str(apk)]), timeout=timeout
    )


class Fastboot:
    """Обёртка над fastboot с поддержкой dry-run и логированием."""

    def __init__(
        self,
        exe: Path,
        *,
        serial: Optional[str] = None,
        dry_run: bool = False,
        log: LogFn = lambda _: None,
    ) -> None:
        self.exe = Path(exe)
        self.serial = serial
        self.dry_run = dry_run
        self.log = log
        #: Загрузчик ответил ``unknown command`` на fetch:
        #: дальнейшие попытки снять разделы бессмысленны (см. ``fetch``).
        self.fetch_unsupported = False

    def _args(self, args: Sequence[str]) -> list:
        command = [str(self.exe)]
        if self.serial:
            command.extend(["-s", self.serial])
        command.extend(str(arg) for arg in args)
        return command

    def run(self, args: Sequence[str], *, timeout: float = GETVAR_TIMEOUT, check: bool = True) -> CommandResult:
        command = self._args(args)
        if self.dry_run:
            self.log(f"[dry-run] {' '.join(command)}")
            return CommandResult(command, 0, "", "")

        result = run_command(command, timeout=timeout)
        if check and not result.ok:
            details = tail_lines(result.output)
            raise DeviceError(f"Команда не удалась: {' '.join(command)}\n{details}")
        return result

    # --- переменные -----------------------------------------------------
    def getvars(self, names: Iterable[str]) -> dict:
        values: dict = {}
        for name in names:
            result = self.run(["getvar", name], check=False)
            parsed = parse_getvar(result.stdout + "\n" + result.stderr)
            if name in parsed:
                values[name] = parsed[name]
        return values

    def partition_size(self, partition: str) -> Optional[int]:
        """Размер раздела в байтах (``getvar partition-size:<имя>``).

        Сначала спрашиваем точное имя (``boot_b``), затем базовое
        (``boot``) — загрузчики поддерживают то одно, то другое.
        ``None``, если загрузчик размер не отдаёт (частый случай на MTK)
        или это dry-run.
        """

        names = [partition]
        base, _, slot = partition.rpartition("_")
        if base and slot in {"a", "b"}:
            names.append(base)
        for name in names:
            result = self.run(["getvar", f"partition-size:{name}"], check=False)
            text = result.output or ""
            match = re.search(
                rf"partition-size:{re.escape(name)}:\s*(0x[0-9a-fA-F]+|\d+)",
                text,
                re.IGNORECASE,
            )
            if match:
                size = parse_int_size(match.group(1))
                if size:
                    return size
            size = parse_int_size(parse_getvar(text).get(f"partition-size:{name}"))
            if size:
                return size
        return None

    def info(self, *, serial: Optional[str] = None) -> DeviceInfo:
        serial_value = serial or self.serial or "unknown"
        values = self.getvars(["product", "current-slot", "slot-count", "unlocked", "has-slot:boot"])
        slot_count = values.get("slot-count", "2")
        try:
            slots = int(str(slot_count).strip())
        except ValueError:
            slots = 2

        unlocked_raw = (values.get("unlocked") or "").strip().lower()
        unlocked: Optional[bool]
        if unlocked_raw in {"yes", "true", "1", "unlocked"}:
            unlocked = True
        elif unlocked_raw in {"no", "false", "0", "locked"}:
            unlocked = False
        else:
            unlocked = None

        return DeviceInfo(
            serial=serial_value,
            product=values.get("product"),
            current_slot=parse_slot(values.get("current-slot")),
            slot_count=max(1, slots),
            unlocked=unlocked,
            raw=values,
        )

    # --- операции -------------------------------------------------------
    def fetch(self, base_name: str, slot: Optional[str], dest: Path) -> Path:
        """Скачать раздел с устройства (с фолбэком на синтаксис ``--slot``)."""

        dest = Path(dest)
        dest.parent.mkdir(parents=True, exist_ok=True)
        attempts = []
        if slot:
            attempts.append((["fetch", f"{base_name}_{slot}", str(dest)], f"fetch {base_name}_{slot}"))
            attempts.append((["--slot", slot, "fetch", base_name, str(dest)], f"--slot {slot} fetch {base_name}"))
        attempts.append((["fetch", base_name, str(dest)], f"fetch {base_name}"))

        errors = []
        for args, label in attempts:
            self.log(f"Бэкап раздела: fastboot {label}")
            result = self.run(args, timeout=FETCH_TIMEOUT, check=False)
            if result.ok and dest.is_file() and dest.stat().st_size > 0:
                self.log(f"  сохранено {dest.name} ({dest.stat().st_size} байт)")
                return dest
            dest.unlink(missing_ok=True)
            errors.append(f"{label}: {tail_lines(result.output, 3) or 'нет вывода'}")
            if "unknown command" in (result.output or "").lower():
                # Загрузчик команду fetch не знает вовсе (типично для MTK):
                # остальные синтаксисы и разделы тоже обречены, не тратим время.
                self.fetch_unsupported = True
                break

        raise DeviceError(
            "Не удалось снять раздел через fastboot fetch (загрузчик может не поддерживать "
            "чтение разделов).\n" + "\n".join(errors)
        )

    def flash(self, partition: str, image: Path, *, extra: Sequence[str] = ()) -> None:
        args = list(extra) + ["flash", partition, str(image)]
        self.log(f"Прошивка: fastboot {' '.join(args)}")
        result = self.run(args, timeout=FLASH_TIMEOUT, check=False)
        if not result.ok:
            if "size too large" in (result.output or "").lower():
                # Образ больше раздела: загрузчик отказал уже после отправки.
                # Не повторяем дословно загадочный remote-ответ, а сразу
                # говорим, в чём дело (размеры fastboot печатает в Warning).
                warning = parse_avb_footer_warning(result.output)
                sizes = ""
                if warning.get("partition_size") and warning.get("image_size"):
                    sizes = (
                        f" Размер раздела {partition}: {warning['partition_size']} байт, "
                        f"размер образа: {warning['image_size']} байт."
                    )
                advice = (
                    "Для TECNO KG5 раздел boot — 33554432 байт (32 МиБ): образ должен быть не "
                    "больше раздела. Образ в 64 МиБ (67108864 байт) собран с "
                    "неверным BOARD_BOOTIMAGE_PARTITION_SIZE и на KG5 не "
                    "прошьётся — нужна пересборка с размером 33554432."
                    if partition.startswith("boot")
                    else "Образ больше целевого раздела: для логических разделов внутри "
                    "super (system и т.п.) не хватает места в группе super либо раздел "
                    "меньше образа — проверьте размер образа и свободное место в super."
                )
                raise DeviceError(
                    f"Не удалось прошить {partition}: образ больше размера раздела "
                    f"(fastboot: remote: 'size too large').{sizes} {advice}\n"
                    + tail_lines(result.output)
                )
            raise DeviceError(
                f"Не удалось прошить {partition}.\n{tail_lines(result.output)}"
            )
        self.log(f"  {partition}: OK")

    def set_active(self, slot: str) -> None:
        self.log(f"Переключение активного слота на {slot}...")
        for args in (["set_active", slot], [f"--set-active={slot}", "reboot", "bootloader"]):
            result = self.run(args, check=False)
            if result.ok:
                return
        raise DeviceError(
            f"Не удалось переключить активный слот на {slot}. "
            "Переключите вручную: fastboot --set-active=" + slot + " reboot"
        )

    def reboot(self, target: str = "") -> None:
        args = ["reboot"] + ([target] if target else [])
        if target:
            self.log(f"Перезагрузка: {target}")
        self.run(args, timeout=60, check=False)
