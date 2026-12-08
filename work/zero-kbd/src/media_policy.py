#!/usr/bin/env python3
from __future__ import annotations

from pathlib import Path
import os
import stat
import struct
import sys


CDROM_MIN_BYTES = 300 * 2048
CDROM_MAX_BYTES = (256 * 60 * 75 - 1) * 2048


class MediaPolicyError(ValueError):
    pass


def validate_windows_disk(image: Path) -> None:
    details = image.lstat()
    if not stat.S_ISREG(details.st_mode):
        raise MediaPolicyError("configured disk is not a regular file")
    with image.open("rb", buffering=0) as stream:
        size = os.fstat(stream.fileno()).st_size
        if size < 1049088 or size % 512:
            raise MediaPolicyError("invalid disk size or sector alignment")
        mbr = stream.read(512)
        if mbr[510:512] != b"\x55\xaa":
            raise MediaPolicyError("invalid MBR signature")
        entry = mbr[446:462]
        start, sectors = struct.unpack_from("<II", entry, 8)
        if (
            entry[0] not in (0, 0x80)
            or entry[4] != 0xEF
            or any(mbr[462:510])
            or start != 2048
            or sectors == 0
            or (start + sectors) * 512 != size
        ):
            raise MediaPolicyError("invalid MBR partition layout")
        stream.seek(start * 512)
        boot = stream.read(512)

    def u16(offset: int) -> int:
        return struct.unpack_from("<H", boot, offset)[0]

    def u32(offset: int) -> int:
        return struct.unpack_from("<I", boot, offset)[0]

    spc, reserved, fats = boot[13], u16(14), boot[16]
    fat_size = u32(36)
    if (
        boot[510:512] != b"\x55\xaa"
        or boot[0] not in (0xEB, 0xE9)
        or u16(11) != 512
        or spc not in (1, 2, 4, 8, 16, 32, 64, 128)
        or reserved < 8
        or fats != 2
        or u16(17) != 0
        or u16(19) != 0
        or u16(22) != 0
        or u32(28) != start
        or u32(32) != sectors
        or fat_size == 0
        or u16(42) != 0
        or not 0 < u16(48) < reserved
        or not 0 < u16(50) < reserved
    ):
        raise MediaPolicyError("invalid FAT32 boot sector")
    clusters = (sectors - reserved - fats * fat_size) // spc
    if (
        not 65525 <= clusters < 0x0FFFFFF5
        or fat_size * 512 // 4 < clusters + 2
        or not 2 <= u32(44) < clusters + 2
    ):
        raise MediaPolicyError("invalid FAT32 geometry")


def validate_media(profile: str, image: str | Path, windows_media_type: str = "cdrom") -> int:
    if windows_media_type not in ("cdrom", "disk"):
        raise MediaPolicyError("invalid windows_media_type")
    if profile == "boot_windows" and windows_media_type == "disk":
        validate_windows_disk(Path(image))
        return 0
    if profile in {"boot_windows", "net_driver"}:
        cdrom = 1
    elif profile == "boot_ubuntu":
        cdrom = 0
    else:
        raise MediaPolicyError("profile does not use mass storage")

    image_path = Path(image)
    if not image_path.is_file():
        raise MediaPolicyError("configured image is not a regular file")
    image_bytes = image_path.stat().st_size
    if cdrom and not CDROM_MIN_BYTES <= image_bytes <= CDROM_MAX_BYTES:
        raise MediaPolicyError(
            "configured CD-ROM image size is outside kernel CD-ROM size bounds"
        )
    return cdrom


def main(argv: list[str] | None = None) -> int:
    arguments = sys.argv[1:] if argv is None else argv
    if len(arguments) not in (2, 3):
        print("usage: media_policy.py PROFILE IMAGE [WINDOWS_MEDIA_TYPE]", file=sys.stderr)
        return 2
    try:
        windows_media_type = arguments[2] if len(arguments) == 3 else "cdrom"
        cdrom = validate_media(arguments[0], arguments[1], windows_media_type)
    except (MediaPolicyError, OSError) as error:
        print(error, file=sys.stderr)
        return 1
    print(cdrom)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
