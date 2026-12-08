#!/usr/bin/env python3
from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import shutil
import stat
import struct
import subprocess
import sys
import xml.etree.ElementTree as ET
from pathlib import Path, PurePosixPath

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from media_policy import validate_windows_disk  # noqa: E402

MIB = 1024**2
MAX_IMAGE = 8704 * MIB
MAX_FILE = 2**32 - 1


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(MIB), b""):
            digest.update(chunk)
    return digest.hexdigest()


def new_path(path: Path) -> Path:
    path = Path(path).absolute()
    if path.exists() or path.is_symlink():
        raise ValueError(f"output already exists: {path}")
    if path != path.resolve() or not path.parent.is_dir():
        raise ValueError("output parent must exist without symlinks or traversal")
    return path


def archive_paths(text: str) -> set[str]:
    _header, marker, body = text.partition("----------\n")
    if not marker:
        raise ValueError("missing archive listing")
    paths = set()
    for block in body.strip().split("\n\n"):
        values = dict(line.split(" = ", 1) for line in block.splitlines() if " = " in line)
        name = values.get("Path", "")
        parts = PurePosixPath(name).parts
        if (
            not name or name.startswith("/") or "\\" in name or ":" in name
            or any(ord(char) < 32 for char in name)
            or any(part in ("", ".", "..") for part in name.split("/"))
            or "Symbolic Link" in values or "Hard Link" in values
            or "L" in values.get("Attributes", "")
            or values.get("Mode", "").startswith("l")
            or values.get("Folder") not in ("+", "-")
            or (values.get("Folder") == "-" and not values.get("Size", "").isdigit())
        ):
            raise ValueError(f"unsafe archive entry: {name!r}")
        folded = name.casefold()
        if folded in paths:
            raise ValueError(f"duplicate archive entry: {name}")
        if parts[-1].casefold() in ("autounattend.xml", "unattend.xml"):
            raise ValueError("unattended setup is outside this build scope")
        paths.add(folded)
    if not paths:
        raise ValueError("empty archive")
    return paths


def tree_records(root: Path) -> dict:
    records = {}
    for path in sorted(root.rglob("*")):
        mode = path.lstat().st_mode
        name = path.relative_to(root).as_posix()
        if stat.S_ISDIR(mode):
            records[name] = {"type": "directory"}
        elif stat.S_ISREG(mode):
            records[name] = {"type": "file", "size": path.stat().st_size, "sha256": sha256(path)}
        else:
            raise ValueError(f"non-regular archive entry: {name}")
    return records


def image_size(payload_bytes: int, entry_count: int) -> int:
    needed = payload_bytes + entry_count * 4096 + 64 * MIB + MIB
    result = max(512 * MIB, ((needed + 128 * MIB - 1) // (128 * MIB)) * 128 * MIB)
    if result > MAX_IMAGE:
        raise ValueError("payload exceeds the 8.5 GiB image budget")
    return result


def require_space(available: int, required: int) -> None:
    if available < required:
        raise ValueError(f"insufficient space: available={available}, required={required}")


def wim_images(raw_xml: bytes) -> list[tuple[str, str]]:
    root = ET.fromstring(raw_xml)
    images = [(image.attrib["INDEX"], ET.tostring(image, encoding="unicode")) for image in root.findall("IMAGE")]
    if not images:
        raise ValueError("WIM has no images")
    return images


def validate_wim_listing(raw_listing: bytes) -> None:
    paths = raw_listing.decode("utf-8").splitlines()
    if not paths or any(not path.startswith("/") or any(ord(char) < 32 for char in path) for path in paths):
        raise ValueError("invalid WIM file listing")
    for path in paths:
        if PurePosixPath(path).name.casefold() in ("autounattend.xml", "unattend.xml"):
            raise ValueError(f"unattended setup inside WIM is outside this build scope: {path}")


def build(iso: Path, expected: str, output: Path, work: Path) -> dict:
    iso = Path(iso).absolute()
    if iso.is_symlink() or not stat.S_ISREG(iso.lstat().st_mode):
        raise ValueError("ISO must be a regular file, not a link or device")
    if not re.fullmatch("[0-9a-f]{64}", expected):
        raise ValueError("expected SHA256 must contain 64 lowercase hex digits")
    output, work = new_path(output), new_path(work)
    if output == work or work in output.parents or output in work.parents:
        raise ValueError("output and private work directory must be separate")
    if output.parent.stat().st_dev != work.parent.stat().st_dev:
        raise ValueError("output and work directory must share a filesystem")
    for tool in ("7z", "wimlib-imagex", "mkfs.fat", "fsck.fat", "mcopy"):
        if shutil.which(tool) is None:
            raise ValueError(f"missing build dependency: {tool}")
    require_space(shutil.disk_usage(work.parent).free, iso.stat().st_size * 4 + MAX_IMAGE * 2 + 2 * 1024**3)
    if sha256(iso) != expected:
        raise ValueError("source ISO SHA256 mismatch")
    work.mkdir(mode=0o700)
    log = work / "commands.log"

    def run(*args) -> bytes:
        command = [str(arg) for arg in args]
        print(json.dumps({"command": command}, ensure_ascii=False), flush=True)
        result = subprocess.run(command, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
        with log.open("ab") as stream:
            stream.write(json.dumps(command).encode() + b"\n" + result.stdout + b"\n")
        if result.returncode:
            raise ValueError(f"command failed ({result.returncode}): {command[0]}; see {log}")
        return result.stdout

    run("7z", "i")
    run("wimlib-imagex", "--version")
    run("mcopy", "-V")
    listing = run("7z", "l", "-slt", "-sccUTF-8", iso).decode("utf-8")
    listed = archive_paths(listing.replace("\r\n", "\n"))
    tree = work / "tree"
    tree.mkdir()
    run("7z", "x", "-y", "-sccUTF-8", f"-o{tree}", iso)
    original = tree_records(tree)
    if {name.casefold() for name in original} != listed:
        raise ValueError("extracted tree does not match the archive listing")
    for name in ("efi/boot/bootx64.efi", "sources/boot.wim", "sources/install.wim"):
        if original.get(name, {}).get("type") != "file":
            raise ValueError(f"missing installation file: {name}")
    wim = tree / "sources/install.wim"
    before_images = wim_images(run("wimlib-imagex", "info", wim, "--xml"))
    boot_wim = tree / "sources/boot.wim"
    boot_images = wim_images(run("wimlib-imagex", "info", boot_wim, "--xml"))
    for archive, images in ((boot_wim, boot_images), (wim, before_images)):
        for index, _metadata in images:
            validate_wim_listing(run("wimlib-imagex", "dir", archive, index))
    run("wimlib-imagex", "verify", tree / "sources/boot.wim")
    run("wimlib-imagex", "verify", wim)
    swm = tree / "sources/install.swm"
    run("wimlib-imagex", "split", wim, swm, "3800", "--check")
    run("wimlib-imagex", "verify", swm, f"--ref={tree}/sources/install*.swm")
    after_images = wim_images(run("wimlib-imagex", "info", swm, "--xml"))
    if before_images != after_images:
        raise ValueError("split WIM image metadata changed")
    wim.rename(work / "original-install.wim")
    payload = tree_records(tree)
    for name, record in original.items():
        if name != "sources/install.wim" and payload.get(name) != record:
            raise ValueError(f"original installation file changed: {name}")
    files = [record for record in payload.values() if record["type"] == "file"]
    if any(record["size"] > MAX_FILE for record in files):
        raise ValueError("file exceeds FAT32 size limit")
    size = image_size(sum(record["size"] for record in files), len(payload))
    fat = work / "partition.fat"
    run("mkfs.fat", "-C", "-F", "32", "-S", "512", "-s", "8",
        "-h", "2048", "-g", "255/32", "-n", "WIN_SETUP", fat, str((size - MIB) // 1024))
    for child in sorted(tree.iterdir()):
        run("mcopy", "-i", fat, "-s", "-Q", child, "::/")
    run("fsck.fat", "-n", "-v", fat)
    check = work / "readback"
    check.mkdir()
    run("mcopy", "-i", fat, "-s", "-Q", "::*", check)
    if tree_records(check) != payload:
        raise ValueError("FAT32 readback differs from installation files")
    disk = work / "disk.img"
    mbr = bytearray(512)
    struct.pack_into("<B3sB3sII", mbr, 446, 0, b"\0" * 3, 0xEF, b"\xff" * 3, 2048, (size - MIB) // 512)
    mbr[510:512] = b"\x55\xaa"
    with disk.open("xb") as target, fat.open("rb") as source:
        target.write(mbr)
        target.seek(MIB)
        shutil.copyfileobj(source, target, MIB)
        target.flush()
        os.fsync(target.fileno())
    validate_windows_disk(disk)
    if disk.stat().st_size != size or sha256(iso) != expected:
        raise ValueError("image length or source ISO changed")
    report = {
        "source": str(iso), "source_sha256": expected,
        "image": str(output), "image_bytes": size, "image_sha256": sha256(disk),
        "partition_start_lba": 2048, "windows_media_type": "disk",
        "wim_images_before": before_images, "wim_images_after": after_images,
        "files": payload, "checks": "passed", "commands_log": str(log),
    }
    report_path = work / "build-report.json"
    with report_path.open("x", encoding="utf-8") as stream:
        json.dump(report, stream, ensure_ascii=False, indent=2)
        stream.write("\n")
    disk.chmod(0o444)
    os.link(disk, output)
    print(json.dumps({"report": str(report_path), "image_sha256": report["image_sha256"]}), flush=True)
    return report


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Build a read-only Windows UEFI disk image")
    parser.add_argument("--iso", required=True, type=Path)
    parser.add_argument("--sha256", required=True)
    parser.add_argument("--output", required=True, type=Path)
    parser.add_argument("--work-dir", required=True, type=Path)
    args = parser.parse_args(argv)
    try:
        build(args.iso, args.sha256, args.output, args.work_dir)
    except (OSError, ValueError, ET.ParseError) as error:
        print(str(error), file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
