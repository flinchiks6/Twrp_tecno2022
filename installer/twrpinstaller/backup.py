"""Бэкап разделов boot/vbmeta через fastboot fetch и работа с ним."""

from __future__ import annotations

import json
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable, Optional

from . import APP_NAME, __version__
from .device import DeviceError, DeviceInfo, Fastboot
from .utils import ProgressFn, ensure_dir, format_bytes, now_stamp, sha256_file

LogFn = Callable[[str], None]

#: Разделы, которые имеет смысл сохранить перед прошивкой.
BACKUP_PARTITIONS = ("boot_a", "boot_b", "vbmeta_a", "vbmeta_b")

STATE_FILE = "state.json"
INFO_FILE = "README.txt"
SCHEMA_VERSION = 1

_BACKUP_README = """\
Бэкап разделов TECNO KG5, снятый {app} {version}
Дата: {created}
Устройство: {product} (serial {serial})
Активный слот на момент бэкапа: {slot}

Файлы:
{files}

Как восстановить:
  {app} restore --backup-dir "{directory}"

Или вручную через fastboot (загрузчик в режиме fastboot):
  fastboot flash boot_{slot} boot_{slot}.img
  fastboot flash vbmeta_{slot} vbmeta_{slot}.img
  fastboot --set-active={slot} reboot

Внимание: если какого-то файла нет, значит загрузчик не отдал этот раздел
(fastboot fetch не поддерживается) — восстановите его через mtkclient/SP Flash Tool.
"""


@dataclass
class BackupResult:
    directory: Path
    files: dict = field(default_factory=dict)   # partition -> Path
    failed: dict = field(default_factory=dict)  # partition -> текст ошибки
    state: dict = field(default_factory=dict)

    @property
    def complete(self) -> bool:
        return not self.failed


def backup_root() -> Path:
    from .utils import default_backup_root

    return default_backup_root()


def create_backup(
    fastboot: Fastboot,
    info: DeviceInfo,
    *,
    dest_root: Optional[Path] = None,
    partitions: tuple = BACKUP_PARTITIONS,
    log: LogFn = lambda _: None,
    progress: Optional[ProgressFn] = None,
) -> BackupResult:
    """Снять разделы с устройства и записать ``state.json``."""

    root = Path(dest_root) if dest_root else backup_root()
    directory = ensure_dir(root / now_stamp())
    log(f"Папка бэкапа: {directory}")

    files: dict = {}
    failed: dict = {}
    partitions_state: dict = {}

    total = max(1, len(partitions))
    fetch_skipped_announced = False
    for index, partition in enumerate(partitions):
        if progress is not None:
            progress(index, total)
        base, _, slot = partition.rpartition("_")
        if not base:  # vbmeta без слота (на всякий случай)
            base, slot = partition, ""
        dest = directory / f"{partition}.img"
        log(f"[{index + 1}/{total}] {partition}")
        if getattr(fastboot, "fetch_unsupported", False):
            # Загрузчик не знает команду fetch (MTK отвечает
            # ``unknown command``): остальные разделы тем же способом
            # не сниммутся, даже не пробуем — иначе на каждый раздел
            # уйдёт по три бесполезных попытки.
            message = (
                "fastboot fetch не поддерживается загрузчиком "
                "(unknown command) — раздел не снят"
            )
            failed[partition] = message
            if not fetch_skipped_announced:
                log(f"  пропущено: {message}; остальные разделы пропускаю")
                fetch_skipped_announced = True
            else:
                log(f"  пропущено: {message}")
            continue
        try:
            fastboot.fetch(base, slot or None, dest)
        except DeviceError as exc:
            failed[partition] = str(exc)
            log(f"  пропущено: {str(exc).splitlines()[0]}")
            continue

        files[partition] = dest
        digest = sha256_file(dest)
        partitions_state[partition] = {
            "file": dest.name,
            "size": dest.stat().st_size,
            "sha256": digest,
        }
        log(f"  {partition}: {format_bytes(dest.stat().st_size)}, sha256 {digest[:16]}…")

    if progress is not None:
        progress(total, total)

    created = time.strftime("%Y-%m-%d %H:%M:%S")
    state = {
        "schema": SCHEMA_VERSION,
        "app": {"name": APP_NAME, "version": __version__},
        "created": created,
        "device": {
            "serial": info.serial,
            "product": info.product,
            "current_slot": info.current_slot,
            "slot_count": info.slot_count,
            "unlocked": info.unlocked,
        },
        "partitions": partitions_state,
        "failed": failed,
    }
    (directory / STATE_FILE).write_text(
        json.dumps(state, ensure_ascii=False, indent=2), encoding="utf-8"
    )

    files_text = "\n".join(
        f"  {name}.img — {format_bytes(directory.joinpath(f'{name}.img').stat().st_size)}"
        for name in sorted(files)
    ) or "  (разделы не сняты)"
    (directory / INFO_FILE).write_text(
        _BACKUP_README.format(
            app=APP_NAME,
            version=__version__,
            created=created,
            product=info.product_short,
            serial=info.serial,
            slot=info.current_slot or "?",
            files=files_text,
            directory=directory,
        ),
        encoding="utf-8",
    )

    log(
        "Бэкап завершён: "
        + (f"{len(files)} раздел(ов)" if files else "ничего не снято")
        + (f", проблем: {len(failed)}" if failed else "")
    )
    return BackupResult(directory=directory, files=files, failed=failed, state=state)


def load_state(directory: Path) -> dict:
    state_path = Path(directory) / STATE_FILE
    if not state_path.is_file():
        raise DeviceError(f"В папке нет {STATE_FILE}: {directory}")
    try:
        return json.loads(state_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise DeviceError(f"Не удалось прочитать {state_path}: {exc}") from exc


def find_latest_backup(root: Optional[Path] = None) -> Optional[Path]:
    base = Path(root) if root else backup_root()
    if not base.is_dir():
        return None
    candidates = [path for path in base.iterdir() if (path / STATE_FILE).is_file()]
    if not candidates:
        return None
    return max(candidates, key=lambda path: path.stat().st_mtime)


def verify_backup(directory: Path, log: LogFn = lambda _: None) -> bool:
    """Сверить контрольные суммы файлов бэкапа с ``state.json``."""

    state = load_state(directory)
    ok = True
    for partition, meta in (state.get("partitions") or {}).items():
        file_path = Path(directory) / meta.get("file", f"{partition}.img")
        if not file_path.is_file():
            log(f"  {partition}: файл отсутствует")
            ok = False
            continue
        digest = sha256_file(file_path)
        if digest != meta.get("sha256"):
            log(f"  {partition}: контрольная сумма не совпадает")
            ok = False
        else:
            log(f"  {partition}: OK")
    return ok
