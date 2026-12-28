"""Тесты разбора вывода fastboot и мелких утилит."""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from twrpinstaller.device import (
    DeviceError,
    inactive_slot,
    parse_avb_footer_warning,
    parse_getvar,
    parse_int_size,
    parse_slot,
    validate_boot_image,
)
from twrpinstaller.utils import format_bytes, tail_lines


class ParseGetvarTest(unittest.TestCase):
    def test_bootloader_prefix(self) -> None:
        text = "(bootloader) current-slot: a\n(bootloader) unlocked: yes\nFinished. Total time: 0.01s"
        values = parse_getvar(text)
        self.assertEqual(values["current-slot"], "a")
        self.assertEqual(values["unlocked"], "yes")
        self.assertNotIn("Finished. Total time", values)

    def test_plain_output(self) -> None:
        text = "product: kg5\nslot-count: 2\n"
        values = parse_getvar(text)
        self.assertEqual(values, {"product": "kg5", "slot-count": "2"})

    def test_skips_failed_and_garbage(self) -> None:
        text = (
            "getvar:foo FAILED (remote: 'unknown variable')\n"
            "some line without colon\n"
            "\n"
            "has-slot:boot: yes\n"
        )
        values = parse_getvar(text)
        self.assertNotIn("foo", values)
        self.assertEqual(values.get("has-slot:boot"), "yes")

    def test_empty(self) -> None:
        self.assertEqual(parse_getvar(""), {})


class PartitionSizeTest(unittest.TestCase):
    def test_decimal_and_hex(self) -> None:
        self.assertEqual(parse_int_size("33554432"), 33554432)
        self.assertEqual(parse_int_size("0x2000000"), 33554432)
        self.assertEqual(parse_int_size(" 0x02000000 "), 33554432)
        self.assertEqual(parse_int_size(33554432), 33554432)

    def test_junk_returns_none(self) -> None:
        self.assertIsNone(parse_int_size(None))
        self.assertIsNone(parse_int_size(""))
        self.assertIsNone(parse_int_size("unknown"))
        self.assertIsNone(parse_int_size(0))

    def test_avb_footer_warning_from_log(self) -> None:
        # Реальная строка из fastboot при прошивке слишком большого образа.
        text = (
            "Warning: skip copying boot_b image avb footer "
            "(boot_b partition size: 33554432, boot_b image size: 67108864).\n"
            "Writing 'boot_b' FAILED (remote: 'size too large')"
        )
        warning = parse_avb_footer_warning(text)
        self.assertEqual(warning["partition_size"], 33554432)
        self.assertEqual(warning["image_size"], 67108864)

    def test_avb_footer_warning_absent(self) -> None:
        self.assertEqual(parse_avb_footer_warning("all good"), {})


class SlotTest(unittest.TestCase):
    def test_parse_slot(self) -> None:
        self.assertEqual(parse_slot("a"), "a")
        self.assertEqual(parse_slot("B"), "b")
        self.assertEqual(parse_slot("_a"), "a")
        self.assertEqual(parse_slot("0"), "a")
        self.assertEqual(parse_slot("1"), "b")
        self.assertEqual(parse_slot("slot_b"), "b")
        self.assertIsNone(parse_slot(""))
        self.assertIsNone(parse_slot("c"))
        self.assertIsNone(parse_slot(None))

    def test_inactive_slot(self) -> None:
        self.assertEqual(inactive_slot("a"), "b")
        self.assertEqual(inactive_slot("b"), "a")
        self.assertEqual(inactive_slot(None), "b")


class BootImageTest(unittest.TestCase):
    def test_valid_image(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            image = Path(tmp) / "boot.img"
            image.write_bytes(b"ANDROID!" + b"\x00" * (2 * 1024 * 1024))
            validate_boot_image(image)  # не должно бросить

    def test_wrong_magic(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            image = Path(tmp) / "boot.img"
            image.write_bytes(b"NOTABOOT" + b"\x00" * (2 * 1024 * 1024))
            with self.assertRaises(DeviceError):
                validate_boot_image(image)

    def test_missing_file(self) -> None:
        with self.assertRaises(DeviceError):
            validate_boot_image(Path("/nonexistent/boot.img"))


class FormatTest(unittest.TestCase):
    def test_format_bytes(self) -> None:
        self.assertEqual(format_bytes(512), "512 Б")
        self.assertEqual(format_bytes(1024), "1.0 КиБ")
        self.assertEqual(format_bytes(64 * 1024 * 1024), "64.0 МиБ")
        self.assertEqual(format_bytes(None), "—")

    def test_tail_lines(self) -> None:
        text = "one\n\n two \nthree\n"
        self.assertEqual(tail_lines(text, 2), "two\nthree")
        self.assertEqual(tail_lines("", 5), "")


if __name__ == "__main__":
    unittest.main()
