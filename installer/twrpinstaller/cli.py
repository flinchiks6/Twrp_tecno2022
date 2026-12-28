"""Командный интерфейс установщика."""

from __future__ import annotations

import argparse
import platform
import sys
from pathlib import Path
from typing import Optional, Sequence

from . import APP_NAME, DEVICE_NAME, DEFAULT_REPO, __version__
from .backup import backup_root, create_backup, find_latest_backup, verify_backup
from .device import DeviceError, validate_boot_image
from .download import DownloadError, fetch_latest_images, resolve_token
from .gsi import GsiInstaller, GsiOptions, collect_apk_files, validate_gsi_image
from .installer import InstallOptions, Installer, connect_fastboot, probe, restore_backup
from .tools import Tools, ToolsError, require_tools, tools_version
from .utils import default_backup_root, format_bytes, tail_lines

OK = "[ok]"
INFO = "[i]"
WARN = "[!]"
ERR = "[x]"
STEP = "[..]"


class Console:
    """Вывод в консоль и, опционально, в файл лога."""

    def __init__(self, log_file: Optional[Path] = None) -> None:
        self.log_file = Path(log_file) if log_file else None
        if self.log_file is not None:
            self.log_file.parent.mkdir(parents=True, exist_ok=True)
            self.log_file.write_text("", encoding="utf-8")

    def __call__(self, message: str) -> None:
        text = str(message)
        print(text)
        if self.log_file is not None:
            try:
                with self.log_file.open("a", encoding="utf-8") as handle:
                    handle.write(text + "\n")
            except OSError:
                pass


def _confirm(question: str, *, assume_yes: bool, default: bool = False) -> bool:
    if assume_yes:
        return True
    suffix = "[Y/n]" if default else "[y/N]"
    try:
        answer = input(f"{question} {suffix}: ").strip().lower()
    except (EOFError, KeyboardInterrupt):
        print()
        return False
    if not answer:
        return default
    return answer in {"y", "yes", "д", "да"}


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="twrp-installer",
        description=(
            f"{APP_NAME} — автоматическая установка TWRP на {DEVICE_NAME}. "
            "Без аргументов запускается графический интерфейс."
        ),
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog=(
            "Примеры:\n"
            "  twrp-installer                                     # GUI\n"
            "  twrp-installer doctor                              # проверка окружения\n"
            "  twrp-installer install --download                  # скачать образ и прошить\n"
            "  twrp-installer install --image boot.img --vbmeta vbmeta-disabled.img\n"
            "  twrp-installer restore                             # вернуть последний бэкап\n"
        ),
    )
    parser.add_argument("--version", action="version", version=f"{APP_NAME} {__version__}")
    parser.add_argument("--serial", help="серийный номер устройства (если подключено несколько)")
    parser.add_argument("--token", help="токен GitHub для приватного репозитория (или GITHUB_TOKEN)")
    parser.add_argument("--log-file", help="duplicate логов в файл")
    parser.add_argument("--install-tools", action="store_true", help="скачать platform-tools при необходимости")
    parser.add_argument("-y", "--yes", action="store_true", help="не задавать вопросов подтверждения")
    parser.add_argument("--dry-run", action="store_true", help="показать команды, ничего не меняя")

    subparsers = parser.add_subparsers(dest="command")

    install = subparsers.add_parser("install", help="установить TWRP")
    install.add_argument("--image", help="путь к boot.img с TWRP")
    install.add_argument("--vbmeta", help="путь к vbmeta-disabled.img")
    install.add_argument("--download", action="store_true", help="скачать образы из GitHub Releases")
    install.add_argument("--repo", default=DEFAULT_REPO, help=f"репозиторий с релизами (по умолчанию {DEFAULT_REPO})")
    install.add_argument("--download-dir", help="куда скачивать образы")
    install.add_argument("--slot", choices=["auto", "a", "b"], default="auto", help="слот для прошивки")
    install.add_argument("--backup-dir", help="куда сохранить бэкап разделов")
    install.add_argument("--no-backup", action="store_true", help="не делать бэкап (опасно)")
    install.add_argument("--reboot", choices=["recovery", "bootloader", "none"], default="recovery")
    install.add_argument("--allow-unknown-device", action="store_true", help="не проверять модель")
    install.add_argument("--allow-active-slot", action="store_true", help="разрешить прошивку в активный слот")
    install.add_argument("--timeout", type=float, default=180.0, help="сколько ждать устройство, сек.")

    restore = subparsers.add_parser("restore", help="вернуть стоковые boot/vbmeta из бэкапа")
    restore.add_argument("--backup-dir", help="папка бэкапа (по умолчанию — самый свежий)")
    restore.add_argument("--slot", choices=["a", "b"], help="слот для восстановления")
    restore.add_argument("--reboot", choices=["bootloader", "recovery", "none"], default="bootloader")

    backup = subparsers.add_parser("backup", help="сделать бэкап boot/vbmeta")
    backup.add_argument("--backup-dir", help="куда сохранить бэкап")
    backup.add_argument("--verify", action="store_true", help="только проверить последний бэкап")

    doctor = subparsers.add_parser("doctor", help="проверить окружение и устройство")

    download = subparsers.add_parser("download", help="скачать образы из GitHub Releases")
    download.add_argument("--repo", default=DEFAULT_REPO)
    download.add_argument("--dest", help="папка для файлов")

    gsi = subparsers.add_parser(
        "gsi", help="прошить GSI в логический system (fastbootd) и установить приложения"
    )
    gsi.add_argument("--image", required=True, help="GSI system .img (sparse или ext4 образ)")
    gsi.add_argument("--vbmeta", help="vbmeta-disabled.img — прошить с отключённой проверкой AVB")
    gsi.add_argument("--slot", choices=["auto", "a", "b"], default="auto", help="слот для GSI (по умолчанию стоковый из бэкапа установщика, иначе текущий активный)")
    gsi.add_argument(
        "--app", dest="apps", action="append", default=[], metavar="APK|DIR",
        help="приложение для установки после GSI: .apk файл или папка с .apk (флаг можно повторять)",
    )
    gsi.add_argument(
        "--apps-mode", choices=["system", "regular"], default="system",
        help="system — копировать в /system/app через TWRP (предустановленные); "
        "regular — adb install после загрузки GSI",
    )
    gsi.add_argument("--wipe-data", action="store_true", help="стереть userdata после прошивки (fastboot -w)")
    gsi.add_argument("--timeout", type=float, default=180.0, help="сколько ждать устройство, сек.")

    # Дублируем общие флаги в подкомандах, чтобы работали оба порядка:
    #   twrp-installer --token X install
    #   twrp-installer install --token X
    # SUPPRESS не перетирает значение, заданное до подкоманды.
    shared = (
        (("--serial",), {"help": "серийный номер устройства"}),
        (("--token",), {"help": "токен GitHub"}),
        (("--log-file",), {"help": "дублировать лог в файл"}),
        (("--install-tools",), {"action": "store_true", "help": "скачать platform-tools при необходимости"}),
        (("-y", "--yes"), {"action": "store_true", "help": "без вопросов подтверждения"}),
        (("--dry-run",), {"action": "store_true", "help": "показать команды, ничего не меняя"}),
    )
    for sub in (install, restore, backup, doctor, download, gsi):
        for flags, kwargs in shared:
            sub.add_argument(*flags, default=argparse.SUPPRESS, **kwargs)

    return parser


def _resolve_tools(args, console: Console) -> Tools:
    return require_tools(console, auto_install=bool(getattr(args, "install_tools", False)))


def _download_images(args, console: Console) -> tuple:
    from .tools import app_data_dir

    dest = Path(args.download_dir) if getattr(args, "download_dir", None) else app_data_dir() / "images"
    images = fetch_latest_images(
        dest,
        repo=args.repo,
        token=resolve_token(getattr(args, "token", None)),
        log=console,
    )
    return images.boot, images.vbmeta


def cmd_doctor(args, console: Console) -> int:
    console(f"{APP_NAME} {__version__}")
    console(f"Платформа: {platform.platform()} · Python {platform.python_version()}")
    console("")

    tools = Tools()
    try:
        tools = require_tools(console, auto_install=bool(args.install_tools))
    except ToolsError as exc:
        console(f"{ERR} {exc}")

    if tools.adb is not None:
        console(f"{OK} adb: {tools.adb} — {tools_version(tools.adb)}")
    if tools.fastboot is not None:
        console(f"{OK} fastboot: {tools.fastboot} — {tools_version(tools.fastboot)}")

    console("")
    report = probe(tools, serial=args.serial)
    adb_entries = report.get("adb") or []
    fastboot_serials = report.get("fastboot") or []

    if adb_entries:
        for entry in adb_entries:
            console(f"{INFO} adb: {entry.serial} ({entry.state})")
    else:
        console(f"{INFO} adb: устройств нет")

    if fastboot_serials:
        for serial in fastboot_serials:
            console(f"{INFO} fastboot: {serial}")
        info = report.get("info")
        if info is not None:
            console("")
            console("Параметры устройства:")
            console(f"  product:      {info.product_short}")
            console(f"  current-slot: {info.current_slot or '?'}")
            console(f"  slot-count:   {info.slot_count}")
            unlocked = {True: "да", False: "нет", None: "неизвестно"}[info.unlocked]
            console(f"  unlocked:     {unlocked}")
            console(f"  поддерживается: {'да' if info.is_supported_product else 'НЕТ'}")
    else:
        console(f"{INFO} fastboot: устройств нет")

    backups = find_latest_backup()
    if backups is not None:
        console("")
        console(f"{INFO} последний бэкап: {backups}")
        console(f"  файлов в бэкапе: {len(list(backups.glob('*.img')))}")

    return 0 if tools.ready else 1


def cmd_download(args, console: Console) -> int:
    try:
        boot, vbmeta = _download_images(args, console)
    except DownloadError as exc:
        console(f"{ERR} {exc}")
        return 1
    console(f"{OK} boot:   {boot} ({format_bytes(boot.stat().st_size)})")
    if vbmeta is not None:
        console(f"{OK} vbmeta: {vbmeta} ({format_bytes(vbmeta.stat().st_size)})")
    else:
        console(f"{WARN} vbmeta не найден в релизах")
    return 0


def cmd_install(args, console: Console) -> int:
    image = Path(args.image) if args.image else None
    vbmeta = Path(args.vbmeta) if args.vbmeta else None

    if args.download or image is None:
        if image is not None:
            console(f"{WARN} Указан --image и --download: скачивание пропущено.")
        else:
            try:
                image, vbmeta_from_release = _download_images(args, console)
            except DownloadError as exc:
                console(f"{ERR} {exc}")
                return 1
            if vbmeta is None:
                vbmeta = vbmeta_from_release

    try:
        validate_boot_image(image)
    except DeviceError as exc:
        console(f"{ERR} {exc}")
        return 1
    if vbmeta is not None and not vbmeta.is_file():
        console(f"{ERR} Файл vbmeta не найден: {vbmeta}")
        return 1

    try:
        tools = _resolve_tools(args, console)
    except ToolsError as exc:
        console(f"{ERR} {exc}")
        return 1

    console("")
    console(f"{STEP} План установки:")
    console(f"   образ:       {image}")
    console(f"   vbmeta:      {vbmeta if vbmeta else 'не указан (AVB не будет отключён)'}")
    console(f"   слот:        {'неактивный (авто)' if args.slot == 'auto' else args.slot}")
    console(f"   бэкап:       {'нет (--no-backup)' if args.no_backup else (args.backup_dir or default_backup_root())}")
    console(f"   перезагрузка: {args.reboot}")
    console("")

    if not args.dry_run and not _confirm("Продолжить установку TWRP?", assume_yes=args.yes):
        console("Отменено.")
        return 1

    options = InstallOptions(
        image=image,
        vbmeta=vbmeta,
        target_slot=None if args.slot == "auto" else args.slot,
        do_backup=not args.no_backup,
        require_backup=not args.no_backup,
        backup_dir=Path(args.backup_dir) if args.backup_dir else None,
        reboot=args.reboot,
        dry_run=args.dry_run,
        serial=args.serial,
        allow_unknown_device=args.allow_unknown_device,
        allow_active_slot=args.allow_active_slot,
        wait_timeout=args.timeout,
    )

    try:
        Installer(tools, options, log=console).run()
    except DeviceError as exc:
        console("")
        console(f"{ERR} {exc}")
        return 1
    console("")
    console(f"{OK} Готово.")
    return 0


def cmd_gsi(args, console: Console) -> int:
    try:
        image = validate_gsi_image(Path(args.image))
        apps = collect_apk_files(getattr(args, "apps", []) or [])
    except DeviceError as exc:
        console(f"{ERR} {exc}")
        return 1

    vbmeta = Path(args.vbmeta) if args.vbmeta else None
    if vbmeta is not None and not vbmeta.is_file():
        console(f"{ERR} Файл vbmeta не найден: {vbmeta}")
        return 1

    try:
        tools = _resolve_tools(args, console)
    except ToolsError as exc:
        console(f"{ERR} {exc}")
        return 1

    console("")
    console(f"{STEP} План прошивки GSI:")
    console(f"   образ system: {image} ({format_bytes(image.stat().st_size)})")
    console(f"   vbmeta:       {vbmeta if vbmeta else 'не указан (verity не отключается)'}")
    console(f"   слот:         {'текущий (авто)' if args.slot == 'auto' else args.slot}")
    if apps:
        mode_text = (
            "в /system/app через TWRP (предустановленные)"
            if args.apps_mode == "system"
            else "обычной установкой после загрузки (adb install)"
        )
        console(f"   приложения:   {len(apps)} шт. — {mode_text}")
        for apk in apps:
            console(f"     - {apk}")
    else:
        console("   приложения:   нет")
    console(f"   стереть userdata: {'да' if args.wipe_data else 'нет'}")
    console("")
    console(
        f"{WARN} GSI пишется в логический раздел system внутри super через fastbootd, "
        "сам раздел super не перезаписывается."
    )

    if not args.dry_run and not _confirm("Продолжить прошивку GSI?", assume_yes=args.yes):
        console("Отменено.")
        return 1

    options = GsiOptions(
        image=image,
        vbmeta=vbmeta,
        slot=None if args.slot == "auto" else args.slot,
        apps=tuple(apps),
        apps_mode=args.apps_mode,
        wipe_data=args.wipe_data,
        dry_run=args.dry_run,
        serial=args.serial,
        wait_timeout=args.timeout,
    )

    try:
        result = GsiInstaller(tools, options, log=console).run()
    except DeviceError as exc:
        console("")
        console(f"{ERR} {exc}")
        return 1
    console("")
    console(f"{OK} Готово.")
    console(result.summary())
    return 0


def cmd_backup(args, console: Console) -> int:
    if args.verify:
        directory = Path(args.backup_dir) if args.backup_dir else find_latest_backup()
        if directory is None:
            console(f"{ERR} Бэкапы не найдены.")
            return 1
        console(f"{STEP} Проверка {directory}")
        ok = verify_backup(directory, log=console)
        console(f"{OK} Бэкап цел." if ok else f"{ERR} Бэкап повреждён.")
        return 0 if ok else 1

    try:
        tools = _resolve_tools(args, console)
        fastboot, serial = connect_fastboot(
            tools,
            serial=args.serial,
            log=console,
            timeout=getattr(args, "timeout", 180.0),
        )
        info = fastboot.info(serial=serial)
        console(f"{OK} Устройство: {info.describe()}")
        result = create_backup(
            fastboot,
            info,
            dest_root=Path(args.backup_dir) if args.backup_dir else backup_root(),
            log=console,
        )
    except (ToolsError, DeviceError) as exc:
        console(f"{ERR} {exc}")
        return 1

    console("")
    if result.files:
        console(f"{OK} Сохранено разделов: {len(result.files)} → {result.directory}")
    if result.failed:
        console(f"{WARN} Не удалось снять: {', '.join(result.failed)}")
        return 1
    return 0


def cmd_restore(args, console: Console) -> int:
    try:
        tools = _resolve_tools(args, console)
        if not args.dry_run and not _confirm(
            "Восстановить стоковые boot/vbmeta из бэкапа?", assume_yes=args.yes
        ):
            console("Отменено.")
            return 1
        restore_backup(
            tools,
            backup_dir=Path(args.backup_dir) if args.backup_dir else None,
            slot=args.slot,
            reboot=args.reboot,
            serial=args.serial,
            dry_run=args.dry_run,
            log=console,
        )
    except (ToolsError, DeviceError) as exc:
        console("")
        console(f"{ERR} {exc}")
        return 1
    console("")
    console(f"{OK} Готово.")
    return 0


def main(argv: Optional[Sequence[str]] = None) -> int:
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8", errors="replace")  # type: ignore[attr-defined]
        except Exception:
            pass

    parser = build_parser()
    args = parser.parse_args(list(argv) if argv is not None else None)
    console = Console(Path(args.log_file) if getattr(args, "log_file", None) else None)

    handlers = {
        "doctor": cmd_doctor,
        "download": cmd_download,
        "install": cmd_install,
        "backup": cmd_backup,
        "restore": cmd_restore,
        "gsi": cmd_gsi,
    }
    handler = handlers.get(args.command)
    if handler is None:
        parser.print_help()
        return 2

    try:
        return handler(args, console)
    except KeyboardInterrupt:
        console("")
        console("Прервано пользователем.")
        return 130
    except DeviceError as exc:
        console(f"{ERR} {exc}")
        return 1
    except DownloadError as exc:
        console(f"{ERR} {exc}")
        return 1
    except ToolsError as exc:
        console(f"{ERR} {exc}")
        return 1
    except Exception as exc:  # неожиданная ошибка — показываем хвост стека
        import traceback

        console(f"{ERR} Непредвиденная ошибка: {type(exc).__name__}: {exc}")
        console(tail_lines(traceback.format_exc(), 8))
        return 1
