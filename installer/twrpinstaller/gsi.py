"""Прошивка GSI (Generic System Image) с ПК и установка приложений после неё.

GSI — это образ системного раздела. На KG5/KG5m ``system`` — логический
раздел внутри ``super`` (dynamic partitions), поэтому пишется он не в
``super`` целиком, а в логический ``system`` из режима **fastbootd** —
либо через TWRP (Install Image → System Image).

После прошивки приложения с ПК можно либо

* скопировать в ``/system/app`` внутри уже прошитого ``system`` (через TWRP,
  приложения становятся предустановленными системными), либо
* установить обычной ``adb install`` после первого запуска GSI.
"""

from __future__ import annotations

import re
import shlex
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable, Iterable, Optional

from . import APP_NAME, DEVICE_NAME, __version__
from .device import (
    DeviceError,
    Fastboot,
    adb_install,
    adb_push,
    adb_shell,
    inactive_slot,
    list_fastbootd_devices,
    parse_slot,
    reboot_to_bootloader,
    wait_for_adb_device,
    wait_for_fastboot,
    wait_for_fastbootd,
)
from .installer import AVB_FLAGS, connect_fastboot
from .tools import Tools
from .utils import CommandResult, ProgressFn, format_bytes, tail_lines

LogFn = Callable[[str], None]

#: Магия sparse-образа (почти все .img GSI лежат в sparse-формате).
SPARSE_MAGIC = b"\xed\x26\xff\x3a"
#: Магия ext4 стоит по смещению 1080 (1024 + 56), два байта 53 EF.
EXT4_MAGIC_OFFSET = 1080
EXT4_MAGIC = b"\x53\xef"
#: GSI system.img невозможно уложиться в меньший размер — отсекаем мусор/ошибки выбора файла.
MIN_GSI_SIZE = 50 * 1024 * 1024

APPS_MODE_SYSTEM = "system"
APPS_MODE_REGULAR = "regular"
APPS_MODE_NONE = "none"


def validate_gsi_image(path) -> Path:
    """Убедиться, что файл похож на GSI system image (sparse или ext4, не boot.img)."""

    image = Path(path)
    if not image.is_file():
        raise DeviceError(f"Файл GSI-образа не найден: {image}")
    size = image.stat().st_size
    if size < MIN_GSI_SIZE:
        raise DeviceError(
            f"Файл слишком мал для GSI system image: {size} байт. "
            "Нужен именно образ системного раздела (.img), а не boot/recovery."
        )
    with image.open("rb") as handle:
        head = handle.read(8)
        if head == b"ANDROID!":
            raise DeviceError(
                "Это Android boot image (сигнатура ANDROID!), а не GSI system image. "
                "GSI прошивают в логический раздел system, а boot.img — в boot."
            )
        if head[:4] == SPARSE_MAGIC:
            return image
        handle.seek(EXT4_MAGIC_OFFSET)
        if handle.read(2) == EXT4_MAGIC:
            return image
    raise DeviceError(
        "Файл не похож на system image: нет ни сигнатуры sparse-образа, ни ext4 magic. "
        "GSI должен быть .img образом системного раздела."
    )


def collect_apk_files(inputs: Iterable) -> list:
    """Собрать список APK из файлов и папок (папка — все .apk внутри, по алфавиту)."""

    collected: list = []
    seen: set = set()
    for raw in inputs or ():
        path = Path(raw)
        if not path.exists():
            raise DeviceError(f"Приложение не найдено: {path}")
        if path.is_dir():
            apks = sorted(
                (item for item in path.iterdir() if item.is_file() and item.suffix.lower() == ".apk"),
                key=lambda item: item.name.lower(),
            )
            if not apks:
                raise DeviceError(f"В папке нет .apk файлов: {path}")
        else:
            if path.suffix.lower() != ".apk":
                raise DeviceError(f"Ожидался .apk файл, а не {path.name}.")
            apks = [path]
        for apk in apks:
            key = str(apk.resolve()) if apk.exists() else str(apk)
            if key not in seen:
                seen.add(key)
                collected.append(apk)
    return collected


def apk_system_dir_name(apk) -> str:
    """Безопасное имя папки в /system/app по имени APK."""

    stem = Path(apk).stem
    name = re.sub(r"[^A-Za-z0-9._-]+", "_", stem).strip("._-")
    return (name or "app")[:64].strip("._-") or "app"


@dataclass
class GsiOptions:
    image: Path
    vbmeta: Optional[Path] = None
    slot: Optional[str] = None  # None = текущий активный слот
    apps: tuple = ()  # файлы .apk (см. collect_apk_files)
    apps_mode: str = APPS_MODE_SYSTEM  # system | regular | none
    wipe_data: bool = False
    dry_run: bool = False
    serial: Optional[str] = None
    wait_timeout: float = 180.0


@dataclass
class GsiResult:
    slot: str
    image: Path
    apps_mode: str = APPS_MODE_NONE
    apps_installed: list = field(default_factory=list)
    apps_failed: dict = field(default_factory=dict)
    vbmeta_flashed: bool = False
    wiped: bool = False
    notes: list = field(default_factory=list)

    def summary(self) -> str:
        lines = [
            f"GSI прошит в логический раздел system_{self.slot} (внутри super).",
        ]
        if self.vbmeta_flashed:
            lines.append("vbmeta прошит с отключённой проверкой (verity/verification).")
        if self.wiped:
            lines.append("userdata очищен (fastboot -w).")
        if self.apps_mode == APPS_MODE_SYSTEM and self.apps_installed:
            lines.append(
                "Приложения установлены как системные (/system/app): "
                + ", ".join(self.apps_installed)
            )
        elif self.apps_mode == APPS_MODE_REGULAR and self.apps_installed:
            lines.append("Приложения установлены (adb install): " + ", ".join(self.apps_installed))
        if self.apps_failed:
            lines.append("Не удалось установить:")
            lines.extend(f"  {name}: {reason}" for name, reason in self.apps_failed.items())
        lines.extend(self.notes)
        return "\n".join(lines)


class GsiInstaller:
    """Пошаговая прошивка GSI с ПК: fastbootd → system → (vbmeta) → приложения."""

    def __init__(
        self,
        tools: Tools,
        options: GsiOptions,
        *,
        log: LogFn = lambda _: None,
        progress: Optional[ProgressFn] = None,
    ) -> None:
        self.tools = tools
        self.options = options
        self.log = log
        self.progress = progress
        self._serial: Optional[str] = options.serial
        self._fastboot: Optional[Fastboot] = None

    # ------------------------------------------------------------------
    def _step(self, fraction: float, text: str) -> None:
        if self.progress is not None:
            self.progress(max(0, min(100, int(fraction * 100))), text)

    def _adb_shell(self, command: str, *, timeout: float = 180.0) -> str:
        if self.options.dry_run:
            label = f"[dry-run] adb shell {command}"
            self.log(label)
            return ""
        return adb_shell(self.tools.adb, command, serial=self._serial, timeout=timeout)

    def _adb_push(self, local: Path, remote: str) -> None:
        if self.options.dry_run:
            self.log(f"[dry-run] adb push {local} {remote}")
            return
        adb_push(self.tools.adb, Path(local), remote, serial=self._serial)

    def _adb_install(self, apk: Path) -> CommandResult:
        if self.options.dry_run:
            self.log(f"[dry-run] adb install -r {apk}")
            return CommandResult(["adb", "install", "-r", str(apk)], 0, "Success", "")
        return adb_install(self.tools.adb, Path(apk), serial=self._serial)

    # ------------------------------------------------------------------
    def _ensure_fastbootd(self, fastboot) -> Optional[str]:
        """Гарантировать fastbootd; вернуть текущий слот, если удалось узнать."""

        if self.options.dry_run:
            self.log("[dry-run] Пропускаю проверку fastbootd и логического раздела system.")
            return None

        serials = list_fastbootd_devices(self.tools.fastboot)
        if self._serial and self._serial not in serials:
            self.log("Устройство не в fastbootd — перезагружаю в fastbootd...")
            fastboot.reboot("fastboot")
            self._serial = wait_for_fastbootd(
                self.tools.fastboot,
                serial=self._serial,
                timeout=self.options.wait_timeout,
                log=self.log,
            )
        elif not self._serial and not serials:
            self.log("Устройство не в fastbootd — перезагружаю в fastbootd...")
            fastboot.reboot("fastboot")
            self._serial = wait_for_fastbootd(
                self.tools.fastboot, timeout=self.options.wait_timeout, log=self.log
            )

        values = fastboot.getvars(["is-logical:system", "current-slot"])
        logical = (values.get("is-logical:system") or "").strip().lower()
        if logical == "no":
            raise DeviceError(
                "Раздел system не является логическим — вы не в fastbootd. "
                "GSI пишется в логический system внутри super именно из fastbootd "
                "(fastboot reboot fastboot), а не из обычного fastboot загрузчика."
            )
        if logical != "yes":
            self.log(
                "Предупреждение: не удалось подтвердить, что system — логический раздел "
                "(getvar is-logical:system). Продолжаю."
            )
        return parse_slot(values.get("current-slot"))

    def _choose_slot(self, fastboot, current_slot: Optional[str]) -> str:
        requested = parse_slot(self.options.slot)
        if requested:
            return requested
        if current_slot:
            return current_slot
        try:
            from_slot = fastboot.info(serial=self._serial).current_slot
        except Exception:
            from_slot = None
        if from_slot:
            return from_slot
        self.log("Предупреждение: текущий слот не определился, считаю активным слот a.")
        return "a"

    # ------------------------------------------------------------------
    def _install_apps_regular(self, fastboot, result: GsiResult) -> bool:
        """Приложения обычной установкой после загрузки GSI. True = уже перезагрузились."""

        apps = list(self.options.apps)
        if self.options.dry_run:
            for apk in apps:
                self._adb_install(apk)
                result.apps_installed.append(Path(apk).name)
            return False

        self.log("Перезагрузка в только что прошитую систему для установки приложений...")
        fastboot.reboot()
        self._serial = wait_for_adb_device(
            self.tools.adb,
            serial=self._serial,
            timeout=self.options.wait_timeout,
            states=("device",),
            log=self.log,
        )
        for apk in apps:
            apk = Path(apk)
            outcome = self._adb_install(apk)
            if outcome.ok and "Success" in outcome.output:
                result.apps_installed.append(apk.name)
                self.log(f"  {apk.name}: установлено")
            else:
                reason = tail_lines(outcome.output, 3) or f"код {outcome.returncode}"
                result.apps_failed[apk.name] = reason
                self.log(f"  {apk.name}: НЕ удалось установить ({reason})")
        return True

    def _wait_mapper(self, mapper: str) -> None:
        for _attempt in range(15):
            try:
                output = self._adb_shell(f"ls {mapper}", timeout=30)
            except DeviceError:
                output = ""
            if mapper in output or output.strip():
                return
            time.sleep(2)
        raise DeviceError(
            f"В TWRP нет устройства {mapper}. Откройте в TWRP экран Mount и вернитесь "
            "сюда — либо установите приложения после загрузки системы (apps_mode=regular)."
        )

    def _install_apps_to_system(self, fastboot, gsi_slot: str, result: GsiResult) -> bool:
        """Копировать APK в /system/app прошитого слота через TWRP. True = сами всё перезагрузили."""

        apps = [Path(apk) for apk in self.options.apps]
        twrp_slot = inactive_slot(gsi_slot)
        mountpoint = "/mnt/system_gsi"
        mapper = f"/dev/block/mapper/system_{gsi_slot}"

        if self.options.dry_run:
            self.log(f"[dry-run] fastboot --set-active={twrp_slot} reboot recovery")
            self._adb_shell(f"mount -t ext4 -o rw {mapper} {mountpoint}")
            for apk in apps:
                remote = f"{mountpoint}/app/{apk_system_dir_name(apk)}/{apk.name}"
                self._adb_push(apk, remote)
                result.apps_installed.append(apk.name)
            self.log(f"[dry-run] adb shell umount {mountpoint}")
            self.log(f"[dry-run] fastboot --set-active={gsi_slot} reboot")
            return True

        self.log(
            f"Копирую приложения в /system/app слота {gsi_slot} через TWRP "
            f"(сам раздел system не трогаем целиком... прошитый GSI остаётся на месте)."
        )
        fastboot.set_active(twrp_slot)
        fastboot.reboot("recovery")
        self._serial = wait_for_adb_device(
            self.tools.adb,
            serial=self._serial,
            timeout=self.options.wait_timeout,
            states=("device", "recovery"),
            log=self.log,
        )
        self._wait_mapper(mapper)
        try:
            self._adb_shell(
                f"mkdir -p {shlex.quote(mountpoint)} && "
                f"mount -t ext4 -o rw {mapper} {shlex.quote(mountpoint)} && echo MOUNT_OK"
            )
        except DeviceError as exc:
            raise DeviceError(
                f"Не удалось смонтировать {mapper} на запись в TWRP: {exc}\n"
                f"Активный слот сейчас {twrp_slot} (TWRP). Вернуть систему: "
                f"fastboot --set-active={gsi_slot} reboot bootloader, затем "
                f"fastboot --set-active={gsi_slot} reboot"
            ) from exc

        try:
            for apk in apps:
                remote_dir = f"{mountpoint}/app/{apk_system_dir_name(apk)}"
                remote_file = f"{remote_dir}/{apk.name}"
                self._step(0.75, f"В систему: {apk.name}")
                self._adb_shell(f"mkdir -p {shlex.quote(remote_dir)}")
                self._adb_push(apk, remote_file)
                self._adb_shell(
                    f"chmod 755 {shlex.quote(remote_dir)} && "
                    f"chmod 644 {shlex.quote(remote_file)} && "
                    f"chown 0:0 {shlex.quote(remote_file)}"
                )
                result.apps_installed.append(apk.name)
                self.log(f"  {apk.name} → /system/app/{apk_system_dir_name(apk)}/{apk.name}")
        except Exception:
            try:
                self._adb_shell(f"umount {shlex.quote(mountpoint)}", timeout=60)
            except Exception:
                pass
            raise

        self._adb_shell("sync")
        self._adb_shell(f"umount {shlex.quote(mountpoint)}", timeout=60)

        self.log(f"Возвращаю активный слот {gsi_slot} и перезагружаю систему...")
        reboot_to_bootloader(self.tools.adb, self._serial, log=self.log)
        chosen = wait_for_fastboot(
            self.tools.fastboot,
            serial=self._serial,
            timeout=self.options.wait_timeout,
            log=self.log,
        )
        self._serial = chosen
        fastboot.serial = chosen
        fastboot.set_active(gsi_slot)
        fastboot.reboot()
        return True

    # ------------------------------------------------------------------
    def run(self) -> GsiResult:
        options = self.options
        if self.tools.fastboot is None:
            raise DeviceError("fastboot не найден")

        self.log(f"{APP_NAME} {__version__} · GSI · {DEVICE_NAME}")
        self.log(f"adb/fastboot: {self.tools.describe()}")

        image = validate_gsi_image(options.image)
        self.log(f"GSI-образ: {image} ({format_bytes(image.stat().st_size)})")
        if options.vbmeta is not None and not Path(options.vbmeta).is_file():
            raise DeviceError(f"Файл vbmeta не найден: {options.vbmeta}")

        apps = collect_apk_files(options.apps)
        options.apps = tuple(apps)
        apps_mode = options.apps_mode if apps else APPS_MODE_NONE
        if apps_mode not in {APPS_MODE_SYSTEM, APPS_MODE_REGULAR, APPS_MODE_NONE}:
            raise DeviceError(f"Неизвестный режим установки приложений: {apps_mode}")

        self._step(0.05, "Поиск устройства")
        fastboot, serial = connect_fastboot(
            self.tools,
            serial=options.serial,
            log=self.log,
            timeout=options.wait_timeout,
        )
        fastboot.dry_run = options.dry_run
        self._fastboot = fastboot
        self._serial = serial

        current_slot = self._ensure_fastbootd(fastboot)
        gsi_slot = self._choose_slot(fastboot, current_slot)
        self.log(
            f"GSI будет прошит в логический раздел system_{gsi_slot} внутри super "
            "(сам super как раздел не перезаписывается)."
        )

        result = GsiResult(slot=gsi_slot, image=image, apps_mode=apps_mode)

        self._step(0.3, "Прошивка GSI в system")
        extra = [f"--slot={gsi_slot}"] if parse_slot(options.slot) else []
        fastboot.flash("system", image, extra=extra)

        if options.vbmeta is not None:
            self._step(0.45, "Отключение проверки AVB (vbmeta)")
            fastboot.flash(
                f"vbmeta_{gsi_slot}", Path(options.vbmeta), extra=list(AVB_FLAGS)
            )
            result.vbmeta_flashed = True
        else:
            self.log(
                "vbmeta не указан — проверка verity не отключается. Если GSI не загрузится, "
                "прошейте vbmeta-disabled.img с --disable-verity --disable-verification."
            )

        if options.wipe_data:
            self._step(0.55, "Очистка userdata")
            fastboot.run(["-w"], timeout=300)
            result.wiped = True

        rebooted = False
        if apps_mode == APPS_MODE_REGULAR:
            self._step(0.65, "Установка приложений после загрузки")
            rebooted = self._install_apps_regular(fastboot, result)
        elif apps_mode == APPS_MODE_SYSTEM:
            self._step(0.65, "Копирование приложений в /system/app")
            rebooted = self._install_apps_to_system(fastboot, gsi_slot, result)

        if not rebooted:
            self._step(0.9, "Перезагрузка")
            fastboot.reboot()

        if options.dry_run:
            result.notes.append("Это был dry-run: на устройстве ничего не изменилось.")

        self._step(1.0, "Готово")
        self.log("")
        self.log(result.summary())
        return result
