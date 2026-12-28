"""Тесты прошивки GSI: проверка образа, сбор APK, dry-run сценарии."""

import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from twrpinstaller import gsi
from twrpinstaller.device import DeviceError
from twrpinstaller.gsi import (
    EXT4_MAGIC,
    EXT4_MAGIC_OFFSET,
    MIN_GSI_SIZE,
    SPARSE_MAGIC,
    GsiInstaller,
    GsiOptions,
    GsiResult,
    apk_system_dir_name,
    collect_apk_files,
    validate_gsi_image,
)


def make_image(directory: Path, name: str = "system.img", kind: str = "sparse", size=None) -> Path:
    path = directory / name
    total = size if size is not None else MIN_GSI_SIZE + 4096
    with path.open("wb") as handle:
        if kind == "sparse":
            handle.write(SPARSE_MAGIC + b"\x00" * 12)
        elif kind == "boot":
            handle.write(b"ANDROID!" + b"\x00" * 8)
        elif kind == "ext4":
            handle.seek(EXT4_MAGIC_OFFSET)
            handle.write(EXT4_MAGIC)
        elif kind == "junk":
            handle.write(b"not an image at all......")
        handle.truncate(total)
    return path


def make_apk(directory: Path, name: str) -> Path:
    path = directory / name
    path.write_bytes(b"PK\x03\x04 fake apk")
    return path


class FakeFastboot:
    def __init__(self, current_slot="b"):
        self.calls = []
        self._current_slot = current_slot
        self.dry_run = False
        self.serial = None

    def flash(self, partition, image, extra=None):
        self.calls.append(("flash", partition, Path(image), tuple(extra or ())))

    def run(self, args, timeout=None):
        self.calls.append(("run", tuple(args)))
        return SimpleNamespace(ok=True, output="")

    def reboot(self, target=None):
        self.calls.append(("reboot", target))

    def set_active(self, slot):
        self.calls.append(("set_active", slot))

    def info(self, serial=None):
        return SimpleNamespace(current_slot=self._current_slot)


def fake_tools():
    return SimpleNamespace(
        fastboot=Path("fastboot"),
        adb=Path("adb"),
        describe=lambda: "fake-tools",
    )


class ValidateGsiImageTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()

    def test_missing_file_rejected(self):
        with self.assertRaises(DeviceError):
            validate_gsi_image(self.dir / "nope.img")

    def test_sparse_accepted(self):
        image = make_image(self.dir, kind="sparse")
        self.assertEqual(validate_gsi_image(image), image)

    def test_ext4_accepted(self):
        image = make_image(self.dir, kind="ext4")
        self.assertEqual(validate_gsi_image(image), image)

    def test_boot_image_rejected(self):
        image = make_image(self.dir, kind="boot")
        with self.assertRaisesRegex(DeviceError, "boot image"):
            validate_gsi_image(image)

    def test_small_file_rejected(self):
        image = make_image(self.dir, kind="sparse", size=1024 * 1024)
        with self.assertRaisesRegex(DeviceError, "слишком мал"):
            validate_gsi_image(image)

    def test_unknown_magic_rejected(self):
        image = make_image(self.dir, kind="junk")
        with self.assertRaisesRegex(DeviceError, "system image"):
            validate_gsi_image(image)


class CollectApkTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()

    def test_single_file(self):
        apk = make_apk(self.dir, "One.apk")
        self.assertEqual(collect_apk_files([apk]), [apk])

    def test_folder_sorted_deduped(self):
        make_apk(self.dir, "b.apk")
        make_apk(self.dir, "A.APK")
        (self.dir / "notes.txt").write_text("x")
        first = collect_apk_files([self.dir])
        self.assertEqual([p.name for p in first], ["A.APK", "b.apk"])
        again = collect_apk_files([self.dir, self.dir / "b.apk"])
        self.assertEqual(len(again), 2)

    def test_missing_rejected(self):
        with self.assertRaises(DeviceError):
            collect_apk_files([self.dir / "gone.apk"])

    def test_non_apk_rejected(self):
        bad = self.dir / "app.zip"
        bad.write_bytes(b"PK")
        with self.assertRaises(DeviceError):
            collect_apk_files([bad])

    def test_empty_folder_rejected(self):
        empty = self.dir / "empty"
        empty.mkdir()
        with self.assertRaises(DeviceError):
            collect_apk_files([empty])

    def test_dir_name_sanitized(self):
        self.assertEqual(apk_system_dir_name("com.example app!.apk"), "com.example_app")
        self.assertEqual(apk_system_dir_name("!!!.apk"), "app")
        self.assertEqual(apk_system_dir_name("a" * 100 + ".apk"), "a" * 64)


class GsiResultSummaryTests(unittest.TestCase):
    def test_summary_mentions_slot_and_failures(self):
        result = GsiResult(
            slot="b",
            image=Path("system.img"),
            apps_mode="regular",
            apps_installed=["ok.apk"],
            apps_failed={"bad.apk": "INSTALL_FAILED"},
            vbmeta_flashed=True,
            wiped=True,
        )
        text = result.summary()
        self.assertIn("system_b", text)
        self.assertIn("vbmeta", text)
        self.assertIn("userdata", text)
        self.assertIn("ok.apk", text)
        self.assertIn("bad.apk", text)


class GsiDryRunTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self.tmp.name)
        self.image = make_image(self.dir, kind="sparse")
        self.vbmeta = self.dir / "vbmeta-disabled.img"
        self.vbmeta.write_bytes(b"\x00" * 4096)
        self.apk1 = make_apk(self.dir, "First.apk")
        self.apk2 = make_apk(self.dir, "Second.apk")
        self.fastboot = FakeFastboot(current_slot="b")
        patcher = mock.patch.object(
            gsi, "connect_fastboot", return_value=(self.fastboot, "SERIAL1")
        )
        patcher.start()
        self.addCleanup(patcher.stop)
        self.logs = []

    def tearDown(self):
        self.tmp.cleanup()

    def run_installer(self, **overrides):
        options = GsiOptions(image=self.image, dry_run=True, **overrides)
        installer = GsiInstaller(fake_tools(), options, log=self.logs.append)
        return installer.run()

    def flashes(self):
        return [(c[1], c[3]) for c in self.fastboot.calls if c[0] == "flash"]

    def test_flash_system_then_vbmeta_then_wipe(self):
        result = self.run_installer(vbmeta=self.vbmeta, wipe_data=True)
        self.assertEqual(result.slot, "b")
        self.assertTrue(result.vbmeta_flashed)
        self.assertTrue(result.wiped)
        flashes = self.flashes()
        self.assertEqual(flashes[0][0], "system")
        self.assertEqual(flashes[1][0], "vbmeta_b")
        self.assertIn("--disable-verity", flashes[1][1])
        self.assertIn("--disable-verification", flashes[1][1])
        self.assertIn(("run", ("-w",)), self.fastboot.calls)
        self.assertIn(("reboot", None), self.fastboot.calls)

    def test_explicit_slot_passed_to_flash(self):
        result = self.run_installer(slot="a")
        self.assertEqual(result.slot, "a")
        self.assertIn(("--slot=a",), [extra for _, extra in self.flashes()])

    def test_no_vbmeta_no_wipe_by_default(self):
        result = self.run_installer()
        self.assertFalse(result.vbmeta_flashed)
        self.assertFalse(result.wiped)
        self.assertEqual(len(self.flashes()), 1)
        self.assertNotIn(("run", ("-w",)), self.fastboot.calls)

    def test_regular_mode_records_apps(self):
        result = self.run_installer(
            apps=(self.apk1, self.apk2), apps_mode="regular"
        )
        self.assertEqual(result.apps_installed, ["First.apk", "Second.apk"])
        self.assertEqual(result.apps_failed, {})

    def test_system_mode_records_apps_and_reboots_itself(self):
        result = self.run_installer(
            apps=(self.apk1,), apps_mode="system"
        )
        self.assertEqual(result.apps_installed, ["First.apk"])
        # system-режим в dry-run сам «перезагружается» (return True) —
        # финального reboot от run() быть не должно
        self.assertNotIn(("reboot", None), self.fastboot.calls)

    def test_bad_image_rejected_before_connect(self):
        bad = make_image(self.dir, "bad.img", kind="boot")
        options = GsiOptions(image=bad, dry_run=True)
        installer = GsiInstaller(fake_tools(), options, log=self.logs.append)
        with self.assertRaises(DeviceError):
            installer.run()
        self.assertEqual(self.fastboot.calls, [])


class CliParserTests(unittest.TestCase):
    def test_gsi_subcommand(self):
        from twrpinstaller.cli import build_parser

        args = build_parser().parse_args(
            [
                "gsi",
                "--image", "system.img",
                "--vbmeta", "vbmeta-disabled.img",
                "--slot", "a",
                "--app", "one.apk",
                "--app", "folder",
                "--apps-mode", "regular",
                "--wipe-data",
                "-y",
            ]
        )
        self.assertEqual(args.command, "gsi")
        self.assertEqual(args.image, "system.img")
        self.assertEqual(args.slot, "a")
        self.assertEqual(args.apps, ["one.apk", "folder"])
        self.assertEqual(args.apps_mode, "regular")
        self.assertTrue(args.wipe_data)

    def test_gsi_defaults(self):
        from twrpinstaller.cli import build_parser

        args = build_parser().parse_args(["gsi", "--image", "system.img"])
        self.assertEqual(args.slot, "auto")
        self.assertEqual(args.apps_mode, "system")
        self.assertEqual(args.apps, [])
        self.assertFalse(args.wipe_data)


class GsiSlotResolutionTests(unittest.TestCase):
    """Слот GSI: авто = стоковый из бэкапа, явная активация, стоковый boot."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self.tmp.name)
        self.image = make_image(self.dir, kind="sparse")
        self.apk1 = make_apk(self.dir, "First.apk")
        self.fastboot = FakeFastboot(current_slot="b")
        patcher = mock.patch.object(
            gsi, "connect_fastboot", return_value=(self.fastboot, "SERIAL1")
        )
        patcher.start()
        self.addCleanup(patcher.stop)
        self.logs = []

    def tearDown(self):
        self.tmp.cleanup()

    def make_backup_info(self, stock="a"):
        bdir = self.dir / "backup"
        bdir.mkdir(exist_ok=True)
        partitions = {}
        for name in ("boot_a", "boot_b"):
            (bdir / f"{name}.img").write_bytes(b"\x00" * 4096)
            partitions[name] = {"file": f"{name}.img", "size": 4096, "sha256": "x"}
        return {
            "directory": bdir,
            "stock_slot": stock,
            "twrp_slot": "b" if stock == "a" else "a",
            "partitions": partitions,
        }

    def run_with_backup(self, info, **overrides):
        options = GsiOptions(image=self.image, dry_run=True, **overrides)
        with mock.patch.object(gsi, "backup_slot_info", return_value=info):
            installer = GsiInstaller(fake_tools(), options, log=self.logs.append)
            return installer.run()

    def flashes(self):
        return [(c[1], c[3]) for c in self.fastboot.calls if c[0] == "flash"]

    def test_auto_prefers_stock_slot_from_backup(self):
        result = self.run_with_backup(self.make_backup_info(stock="a"))
        self.assertEqual(result.slot, "a")
        self.assertIn(("--slot=a",), [extra for _, extra in self.flashes()])
        self.assertIn(("set_active", "a"), self.fastboot.calls)
        self.assertFalse(result.boot_restored)

    def test_explicit_twrp_slot_restores_stock_boot(self):
        result = self.run_with_backup(self.make_backup_info(stock="a"), slot="b")
        self.assertEqual(result.slot, "b")
        self.assertTrue(result.boot_restored)
        names = [name for name, _ in self.flashes()]
        self.assertEqual(names, ["system", "boot_b"])
        self.assertIn("Стоковый boot возвращён в слот b", result.summary())

    def test_no_backup_falls_back_to_current_slot(self):
        result = self.run_with_backup(None)
        self.assertEqual(result.slot, "b")
        self.assertFalse(result.boot_restored)
        self.assertNotIn("boot_b", [name for name, _ in self.flashes()])

    def test_regular_mode_activates_slot_before_reboot(self):
        from twrpinstaller.utils import CommandResult

        options = GsiOptions(
            image=self.image, apps=(self.apk1,), apps_mode="regular", wait_timeout=5
        )
        with mock.patch.object(gsi, "backup_slot_info", return_value=None), \
            mock.patch.object(gsi, "wait_for_adb_device", return_value="SER"):
            installer = GsiInstaller(fake_tools(), options, log=self.logs.append)
            installer._gsi_slot = "b"
            result = GsiResult(slot="b", image=self.image, apps_mode="regular")
            with mock.patch.object(
                installer, "_adb_shell", lambda command, timeout=180.0: "1"
            ), mock.patch.object(
                installer,
                "_adb_install",
                lambda apk: CommandResult(["adb", "install"], 0, "Success", ""),
            ):
                done = installer._install_apps_regular(self.fastboot, result)
        self.assertTrue(done)
        self.assertEqual(result.apps_installed, ["First.apk"])
        self.assertIn(("set_active", "b"), self.fastboot.calls)

    def test_regular_mode_rejects_boot_into_twrp(self):
        options = GsiOptions(
            image=self.image, apps=(self.apk1,), apps_mode="regular", wait_timeout=5
        )
        with mock.patch.object(gsi, "backup_slot_info", return_value=None), \
            mock.patch.object(gsi, "wait_for_adb_device", return_value="SER"):
            installer = GsiInstaller(fake_tools(), options, log=self.logs.append)
            result = GsiResult(slot="b", image=self.image, apps_mode="regular")
            with mock.patch.object(
                installer, "_adb_shell", lambda command, timeout=180.0: ""
            ):
                with self.assertRaisesRegex(DeviceError, "не загрузилось в Android"):
                    installer._install_apps_regular(self.fastboot, result)


if __name__ == "__main__":
    unittest.main()
