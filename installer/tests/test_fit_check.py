"""Тесты проверки «образ помещается в раздел boot» (регрессия на образ 64 МиБ).

История проблемы: релизный ``twrp-kg5-boot.img`` имел размер 67108864 байта
(64 МиБ), а раздел boot_b на KG5 — 33554432 байта (32 МиБ). Установщик
прошивал vbmeta и только потом получал от загрузчика ``size too large``.
Теперь проверка происходит до бэкапа и до любой прошивки.
"""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path
from unittest import mock

from twrpinstaller import KG5_BOOT_PARTITION_SIZE
from twrpinstaller.device import DeviceError, DeviceInfo
from twrpinstaller.installer import Installer, InstallOptions, check_image_fits
from twrpinstaller.tools import Tools

MiB = 1024 * 1024


def make_image(directory: Path, size: int, name: str = "boot.img") -> Path:
    path = directory / name
    with path.open("wb") as handle:
        handle.write(b"ANDROID!")
        handle.truncate(size)
    return path


class FakePartitionFastboot:
    """Заглушка с заранее заданным размером раздела."""

    def __init__(self, partition_size):
        self._partition_size = partition_size
        self.dry_run = False
        self.flash_calls = []
        self.fetch_calls = []
        self.active_slot = None

    def partition_size(self, partition):  # noqa: ARG002 - размер один для всех
        return self._partition_size

    def info(self, *, serial=None):
        return DeviceInfo(
            serial=serial or "08878372AM002085",
            product="kg5_h6125",
            current_slot="a",
            slot_count=2,
            unlocked=True,
        )

    def flash(self, partition, image, extra=()):
        self.flash_calls.append((partition, Path(image)))

    def fetch(self, base_name, slot, dest):
        self.fetch_calls.append((base_name, slot))
        raise DeviceError("fetch не должен вызываться до проверки размера")

    def set_active(self, slot):
        self.active_slot = slot

    def reboot(self, target=""):
        pass


class CheckImageFitsTest(unittest.TestCase):
    def test_oversized_image_rejected_by_getvar_size(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            image = make_image(Path(tmp), 64 * MiB)
            fastboot = FakePartitionFastboot(KG5_BOOT_PARTITION_SIZE)
            with self.assertRaises(DeviceError) as ctx:
                check_image_fits(fastboot, "boot_b", image)
            message = str(ctx.exception)
            self.assertIn("67108864", message)
            self.assertIn("33554432", message)
            self.assertIn("не помещается", message)

    def test_exact_fit_and_smaller_pass(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            fastboot = FakePartitionFastboot(KG5_BOOT_PARTITION_SIZE)
            exact = make_image(Path(tmp), KG5_BOOT_PARTITION_SIZE, "exact.img")
            small = make_image(Path(tmp), 2 * MiB, "small.img")
            self.assertEqual(check_image_fits(fastboot, "boot_b", exact), KG5_BOOT_PARTITION_SIZE)
            self.assertEqual(check_image_fits(fastboot, "boot_b", small), KG5_BOOT_PARTITION_SIZE)

    def test_kg5_fallback_when_getvar_silent(self) -> None:
        # MTK-загрузчик часто не отдаёт partition-size: тогда для KG5
        # используем известный размер раздела (32 МиБ).
        with tempfile.TemporaryDirectory() as tmp:
            image = make_image(Path(tmp), 64 * MiB)
            fastboot = FakePartitionFastboot(None)
            with self.assertRaises(DeviceError):
                check_image_fits(
                    fastboot, "boot_b", image, fallback_size=KG5_BOOT_PARTITION_SIZE
                )

    def test_unknown_size_only_warns(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            image = make_image(Path(tmp), 64 * MiB)
            fastboot = FakePartitionFastboot(None)
            logs = []
            result = check_image_fits(fastboot, "boot_b", image, log=logs.append)
            self.assertIsNone(result)
            self.assertTrue(any("не удалось определить" in line for line in logs))


class InstallerFitCheckTest(unittest.TestCase):
    def _run(self, fake, image: Path, **overrides):
        kwargs = dict(do_backup=False, require_backup=False)
        kwargs.update(overrides)
        options = InstallOptions(
            image=image,
            vbmeta=None,
            reboot="none",
            **kwargs,
        )
        with mock.patch(
            "twrpinstaller.installer.connect_fastboot",
            return_value=(fake, "08878372AM002085"),
        ):
            return Installer(Tools(), options, log=lambda _: None).run()

    def test_oversized_image_aborts_before_touching_device(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            image = make_image(Path(tmp), 67108864)
            # getvar молчит — сработает KG5-fallback по product=kg5_h6125.
            fake = FakePartitionFastboot(None)
            with self.assertRaises(DeviceError) as ctx:
                self._run(fake, image, do_backup=True, require_backup=True)
            self.assertIn("size too large", str(ctx.exception))
            # Ни бэкап, ни прошивка (включая vbmeta) даже не начинались.
            self.assertEqual(fake.fetch_calls, [])
            self.assertEqual(fake.flash_calls, [])

    def test_fitting_image_installs_to_inactive_slot(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            image = make_image(Path(tmp), 2 * MiB)
            fake = FakePartitionFastboot(KG5_BOOT_PARTITION_SIZE)
            result = self._run(fake, image)
            self.assertEqual(result.target_slot, "b")
            self.assertEqual(fake.flash_calls, [("boot_b", image)])
            self.assertEqual(fake.active_slot, "b")


if __name__ == "__main__":
    unittest.main()
