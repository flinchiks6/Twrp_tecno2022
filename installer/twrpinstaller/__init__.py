"""TWRP Installer для TECNO KG5 (Tecno Spark Go 2022).

Кросс-платформенное приложение (Windows / Linux): находит устройство,
скачивает готовый образ TWRP, делает бэкап разделов, отключает проверку AVB
и прошивает recovery в неактивный слот A/B.
"""

from __future__ import annotations

__version__ = "1.1.1"

APP_NAME = "TWRP Installer"
DEVICE_NAME = "TECNO KG5 (Tecno Spark Go 2022)"

#: Продукты, для которых собран образ. Значение из ``fastboot getvar product``.
DEVICE_PRODUCTS = ("kg5", "kg5h")

#: Репозиторий по умолчанию, из Releases которого берутся образы.
DEFAULT_REPO = "calfetka6/Twrp_tecno2022"

#: Магия Android boot image (header v0..v2).
BOOT_IMAGE_MAGIC = b"ANDROID!"

#: Реальный размер раздела boot на TECNO KG5 (32 МиБ).
#:
#: В дереве устройства размер указан неверно (67108864), из-за чего
#: ``avbtool add_hash_footer`` дополняет собранный образ нулями ровно до
#: 64 МиБ — а fastboot на устройстве отклоняет его с ``size too large``,
#: потому что раздел boot_b у KG5 имеет размер 33554432 байт.
KG5_BOOT_PARTITION_SIZE = 33554432

#: Имена ассетов в релизах.
BOOT_ASSET_HINT = "boot.img"
VBMETA_ASSET_HINT = "vbmeta"

__all__ = [
    "__version__",
    "APP_NAME",
    "DEVICE_NAME",
    "DEVICE_PRODUCTS",
    "DEFAULT_REPO",
    "BOOT_IMAGE_MAGIC",
    "KG5_BOOT_PARTITION_SIZE",
]
