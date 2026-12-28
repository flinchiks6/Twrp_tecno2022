"""Тесты бэкапа разделов и state.json (без реального устройства)."""

from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

from twrpinstaller.backup import (
    BACKUP_PARTITIONS,
    STATE_FILE,
    create_backup,
    find_latest_backup,
    load_state,
    verify_backup,
)


class FakeFastboot:
    """Заглушка fastboot: пишет фиктивные разделы."""

    def __init__(self, fail: tuple = ()) -> None:
        self.fail = set(fail)
        self.calls = []

    def fetch(self, base_name: str, slot, dest: Path) -> Path:
        name = f"{base_name}_{slot}" if slot else base_name
        self.calls.append(name)
        if name in self.fail:
            from twrpinstaller.device import DeviceError

            raise DeviceError(f"fetch {name} не поддерживается")
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_bytes(name.encode() * 100)
        return dest


class UnsupportedFastboot(FakeFastboot):
    """Загрузчик не знает fetch (MTK: remote 'unknown command')."""

    def __init__(self) -> None:
        super().__init__()
        self.fetch_unsupported = False

    def fetch(self, base_name: str, slot, dest: Path) -> Path:
        self.fetch_unsupported = True
        self.calls.append(f"{base_name}_{slot}" if slot else base_name)
        from twrpinstaller.device import DeviceError

        raise DeviceError("FAILED (remote: 'unknown command')")


class FakeInfo:
    serial = "ABC123"
    product = "KG5"
    current_slot = "a"
    slot_count = 2
    unlocked = True

    @property
    def product_short(self) -> str:
        return "KG5"


class CreateBackupTest(unittest.TestCase):
    def test_full_backup(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            fastboot = FakeFastboot()
            logs = []
            result = create_backup(
                fastboot,  # type: ignore[arg-type]
                FakeInfo(),  # type: ignore[arg-type]
                dest_root=Path(tmp),
                log=logs.append,
            )
            self.assertTrue(result.complete)
            self.assertEqual(set(result.files), set(BACKUP_PARTITIONS))
            self.assertTrue((result.directory / STATE_FILE).is_file())
            state = load_state(result.directory)
            self.assertEqual(state["device"]["serial"], "ABC123")
            self.assertEqual(state["device"]["current_slot"], "a")
            self.assertIn("boot_a", state["partitions"])
            self.assertEqual(len(state["partitions"]["boot_a"]["sha256"]), 64)
            self.assertTrue(verify_backup(result.directory))

    def test_partial_backup_records_failures(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            fastboot = FakeFastboot(fail=("vbmeta_a", "vbmeta_b"))
            result = create_backup(
                fastboot,  # type: ignore[arg-type]
                FakeInfo(),  # type: ignore[arg-type]
                dest_root=Path(tmp),
            )
            self.assertFalse(result.complete)
            self.assertEqual(set(result.failed), {"vbmeta_a", "vbmeta_b"})
            state = load_state(result.directory)
            self.assertIn("vbmeta_a", state["failed"])
            self.assertIn("boot_b", state["partitions"])

    def test_unsupported_fetch_is_not_retried_for_every_partition(self) -> None:
        # Раньше на MTK каждый из 4 разделов пробовался тремя синтаксисами
        # fetch (12 заведомо провальных команд). Теперь после первого
        # 'unknown command' остальные разделы помечаются без попыток.
        with tempfile.TemporaryDirectory() as tmp:
            fastboot = UnsupportedFastboot()
            result = create_backup(
                fastboot,  # type: ignore[arg-type]
                FakeInfo(),  # type: ignore[arg-type]
                dest_root=Path(tmp),
            )
            self.assertEqual(fastboot.calls, ["boot_a"])
            self.assertEqual(set(result.failed), set(BACKUP_PARTITIONS))
            self.assertFalse(result.files)

    def test_verify_detects_corruption(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            result = create_backup(
                FakeFastboot(),  # type: ignore[arg-type]
                FakeInfo(),  # type: ignore[arg-type]
                dest_root=Path(tmp),
            )
            target = result.directory / "boot_a.img"
            target.write_bytes(b"corrupted")
            self.assertFalse(verify_backup(result.directory))

    def test_find_latest_backup(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            self.assertIsNone(find_latest_backup(Path(tmp)))
            first = create_backup(
                FakeFastboot(), FakeInfo(), dest_root=Path(tmp)  # type: ignore[arg-type]
            )
            latest = find_latest_backup(Path(tmp))
            self.assertEqual(latest, first.directory)

    def test_state_is_valid_json(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            result = create_backup(
                FakeFastboot(), FakeInfo(), dest_root=Path(tmp)  # type: ignore[arg-type]
            )
            raw = (result.directory / STATE_FILE).read_text(encoding="utf-8")
            parsed = json.loads(raw)
            self.assertEqual(parsed["schema"], 1)


if __name__ == "__main__":
    unittest.main()
