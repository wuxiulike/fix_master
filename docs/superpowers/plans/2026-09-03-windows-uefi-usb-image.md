# Windows UEFI 只读 USB 安装盘实施计划

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 保留原 Windows ISO，生成并校验 FAT32/WIM 分卷的只读 USB 磁盘镜像，在当前 x64 UEFI 目标上只验收到安装首页。

**Architecture:** 开发机 WSL 离线构建普通文件镜像；Zero 继续使用既有后台 SHA256、固定 Profile 和 SAFE 回退。新增显式 `windows_media_type` 与有界磁盘结构检查，不扩大请求权限。

**Tech Stack:** Python 标准库、unittest、7z、wimlib-imagex、dosfstools、mtools、configfs、systemd、SSH。

---

设计依据：`H:\py\fix_master\docs\superpowers\specs\2026-09-03-windows-uefi-usb-image-design.md`，用户于 2026-09-03 明确确认书面设计。

执行记录（2026-09-03）：任务 1/2 已实现并完成独立复审，提交 `c9f6f7d`；读取缓冲细节已修正为实际 1024 B。任务 3 已实现并完成独立复审，提交 `e4a73ad`，补充检查 boot/install WIM 全部索引中的标准应答文件；三卷/缺卷回归通过。最终全量回归：Windows 325 项运行、18 跳过，其余通过；WSL 325 项全部通过。Python 编译、shell 语法、44 项发布摘要通过。任务 4 正式 8 GiB 镜像已构建并全量校验（新增 WIM 应答文件检查已补充执行并通过，独立整盘摘要一致）。任务 5 已完成上传、远端完整 SHA/结构检查、备份、发布、最小部署及设备侧单键盘/只读磁盘激活。用户批准目标重启并确认持续 USB 供电后，16:17 连续 Delete 进入 BIOS，已识别 USB/UEFI 项；16:18:47 通过一次性 UEFI 项启动，16:19 首个交互页为 Windows 11 安装程序的“缺少媒体驱动程序”提示，正常安装首页仍未通过。16:20 保持 WIN BOOT / generation 8，未继续安装、修复、分区或保存 BIOS 设置。详见 `H:\py\fix_master\docs\hardware\windows-uefi-usb-runbook.md`。

## 文件职责与执行约束

暂停记录：用户确认已看到 Windows 安装程序，要求等待其准备另一块硬盘后再继续。此后只整理本地文档和证据，不继续硬件操作、重启、Profile 切换或介质诊断；实际安装/分区须另行核对目标硬盘并获授权。

- 修改 `H:\py\fix_master\work\zero-kbd\src\media_policy.py`：保留 CD-ROM 策略，新增 Windows disk 类型与 MBR/FAT32 检查。
- 修改 `H:\py\fix_master\work\zero-kbd\src\profile_service.py`：只扩展配置字段校验，不改后台校验与 Profile 状态协议。
- 修改 `H:\py\fix_master\work\zero-kbd\src\zero-kvm-gadget`：读取受管配置中的介质类型并传给策略程序。
- 新建 `H:\py\fix_master\work\zero-kbd\tools\build_windows_usb.py`：仅在开发机构建、回读和记录镜像，不包含远端服务操作。
- 新建 `H:\py\fix_master\work\zero-kbd\tests\test_windows_disk.py` 与 `H:\py\fix_master\work\zero-kbd\tests\test_windows_builder.py`；扩展既有介质、配置和资产测试。
- 修改 `H:\py\fix_master\work\zero-kbd\config\zero-kvm.json.example`、`H:\py\fix_master\work\zero-kbd\SHA256SUMS` 与 `H:\py\fix_master\.gitignore`；不把多 GiB 构建产物提交到 Git。
- 新建 `H:\py\fix_master\docs\hardware\windows-uefi-usb-runbook.md`，更新 `H:\py\fix_master\docs\hardware\zero-single-endpoint-status.md`。

仅提交本计划涉及文件。保留既有脏文件 `H:\py\fix_master\docs\superpowers\plans\2026-08-29-ai-kvm-03-zero-usb-profiles.md`、`.superpowers` 与既有截图。不运行完整 Zero 安装器，不升级 Zero，不切换目标磁盘布局。

## 任务 1：介质模式与结构检查

- [ ] 在 `test_windows_disk.py` 添加稀疏磁盘 fixture 和以下首批测试。fixture 只写临时普通文件，不涉及设备：

```python
import struct
import tempfile
from pathlib import Path
from unittest import TestCase
from media_policy import MediaPolicyError, validate_media


def disk_fixture(path):
    total = 131072
    fat = 1024
    mbr = bytearray(512)
    struct.pack_into('<B3sB3sII', mbr, 446,
                     0, b'\0' * 3, 0xEF, b'\0' * 3, 2048, total)
    mbr[510:512] = b'\x55\xaa'
    boot = bytearray(512)
    boot[0:3] = b'\xeb\x58\x90'
    struct.pack_into('<H', boot, 11, 512)
    boot[13] = 1
    struct.pack_into('<H', boot, 14, 32)
    boot[16] = 2
    struct.pack_into('<I', boot, 28, 2048)
    struct.pack_into('<I', boot, 32, total)
    struct.pack_into('<I', boot, 36, fat)
    struct.pack_into('<I', boot, 44, 2)
    struct.pack_into('<H', boot, 48, 1)
    struct.pack_into('<H', boot, 50, 6)
    boot[82:90] = b'FAT32   '
    boot[510:512] = b'\x55\xaa'
    with path.open('xb') as stream:
        stream.write(mbr)
        stream.seek(1048576)
        stream.write(boot)
        stream.truncate((2048 + total) * 512)
    return path


class WindowsDiskTests(TestCase):
    def test_explicit_disk_accepts_fat32_layout(self):
        with tempfile.TemporaryDirectory() as temporary:
            image = disk_fixture(Path(temporary) / 'windows.img')
            self.assertEqual(validate_media('boot_windows', image, 'disk'), 0)

    def test_renaming_iso_does_not_make_a_disk(self):
        with tempfile.TemporaryDirectory() as temporary:
            image = Path(temporary) / 'windows.img'
            image.write_bytes(b'\0' * 1049088)
            with self.assertRaisesRegex(MediaPolicyError, 'MBR'):
                validate_media('boot_windows', image, 'disk')
```

- [ ] 运行 `C:\Python313\python.exe -m unittest discover -s tests -p test_windows_disk.py -v`（cwd `H:\py\fix_master\work\zero-kbd`，`PYTHONPATH=src`）。首轮应因缺少显式 disk 支持而失败，记录原始失败原因；不是修改 import 来假装业务失败。
- [ ] 在 `media_policy.py` 添加 `os`、`stat`、`struct` import 与以下检查函数；读取量固定为两个 512 字节扇区：

```python
def validate_windows_disk(image: Path) -> None:
    details = image.lstat()
    if not stat.S_ISREG(details.st_mode):
        raise MediaPolicyError('configured disk is not a regular file')
    with image.open('rb', buffering=0) as stream:
        size = os.fstat(stream.fileno()).st_size
        if size < 1049088 or size % 512:
            raise MediaPolicyError('invalid disk size or sector alignment')
        mbr = stream.read(512)
        if mbr[510:512] != b'\x55\xaa':
            raise MediaPolicyError('invalid MBR signature')
        entry = mbr[446:462]
        start, sectors = struct.unpack_from('<II', entry, 8)
        if (entry[0] not in (0, 0x80) or entry[4] != 0xEF
                or any(mbr[462:510]) or start != 2048
                or sectors == 0 or (start + sectors) * 512 != size):
            raise MediaPolicyError('invalid MBR partition layout')
        stream.seek(start * 512)
        boot = stream.read(512)
    u16 = lambda offset: struct.unpack_from('<H', boot, offset)[0]
    u32 = lambda offset: struct.unpack_from('<I', boot, offset)[0]
    spc, reserved, fats = boot[13], u16(14), boot[16]
    fat_size = u32(36)
    if (boot[510:512] != b'\x55\xaa' or boot[0] not in (0xEB, 0xE9)
            or u16(11) != 512 or spc not in (1, 2, 4, 8, 16, 32, 64, 128)
            or reserved < 8 or fats != 2 or u16(17) != 0
            or u16(19) != 0 or u16(22) != 0 or u32(28) != start
            or u32(32) != sectors or fat_size == 0 or u16(42) != 0
            or not 0 < u16(48) < reserved
            or not 0 < u16(50) < reserved):
        raise MediaPolicyError('invalid FAT32 boot sector')
    clusters = (sectors - reserved - fats * fat_size) // spc
    if (not 65525 <= clusters < 0x0FFFFFF5
            or fat_size * 512 // 4 < clusters + 2
            or not 2 <= u32(44) < clusters + 2):
        raise MediaPolicyError('invalid FAT32 geometry')
```

- [ ] `validate_media` 增加第三个参数 `windows_media_type: str = "cdrom"`；函数开始先执行以下代码，后续原策略保持不变：

```python
if windows_media_type not in ('cdrom', 'disk'):
    raise MediaPolicyError('invalid windows_media_type')
if profile == 'boot_windows' and windows_media_type == 'disk':
    validate_windows_disk(Path(image))
    return 0
```

- [ ] CLI 允许 2 或 3 个参数：第三个缺省 `cdrom`，传入 `validate_media`。保持原有返回值 0/1/2 与只输出模式值的约定。增加合法模式、非法模式、CLI 返回值、文件缺失、目录、符号链接、非对齐、第二分区、越界分区及 FAT 几何参数变异测试，每个新增检查先观察对应测试失败。
- [ ] 运行介质测试和新磁盘测试，预期全部通过；记录红/绿结果，不部署。

## 任务 2：配置与 gadget 接线

- [ ] 在配置测试中用现有 example 配置分别加入 `windows_media_type` 的 `disk`、`cdrom`、`null`、`true`、`[]`、`"raw"`；前两项应通过，后四项应拒绝。旧配置不带字段仍通过。测试代码：

```python
def test_windows_media_type_is_optional_and_strict(self):
    example = Path(__file__).resolve().parents[1] / 'config/zero-kvm.json.example'
    base = json.loads(example.read_text(encoding='utf-8'))
    base.pop('windows_media_type', None)
    with tempfile.TemporaryDirectory() as directory:
        path = Path(directory) / 'config.json'
        path.write_text(json.dumps(base), encoding='utf-8')
        self.assertEqual(load_config(path).get('windows_media_type', 'cdrom'), 'cdrom')
        for value in ('cdrom', 'disk', None, True, [], 'raw'):
            with self.subTest(value=value):
                path.write_text(json.dumps({**base, 'windows_media_type': value}), encoding='utf-8')
                if value in ('cdrom', 'disk'):
                    self.assertEqual(load_config(path)['windows_media_type'], value)
                else:
                    with self.assertRaisesRegex(ValueError, 'windows_media_type'):
                        load_config(path)
```

- [ ] 运行该测试，确认 `disk` 因现有严格字段集而失败。将 `load_config` 中字段检查替换为：

```python
optional = {'windows_media_type'}
if not required <= set(data) or set(data) - required - optional:
    raise ValueError(f'配置字段必须包含: {sorted(required)}；可选: {sorted(optional)}')
if data.get('windows_media_type', 'cdrom') not in ('cdrom', 'disk'):
    raise ValueError('windows_media_type 必须为 cdrom 或 disk')
```

- [ ] 在 gadget 添加固定受管配置读取函数，并将 `create_mass_storage` 的策略调用增加第三个参数：

```sh
configured_windows_media_type() {
    python3 -c 'import json; print(json.load(open("/etc/zero-kvm/config.json", encoding="utf-8")).get("windows_media_type", "cdrom"))'
}

# create_mass_storage 内 IMAGE 读取后：
WINDOWS_MEDIA_TYPE=$(configured_windows_media_type)
CDROM=$(python3 /usr/local/lib/zero-kbd/media_policy.py "$PROFILE" "$IMAGE" "$WINDOWS_MEDIA_TYPE") || return 1
```

- [ ] 在资产测试先加入缺省读取和参数传递断言，观察失败后接线；原 `ro=1`、固定配置路径、单键盘、SAFE 和非 Windows 模式断言继续通过。example 加 `"windows_media_type": "cdrom"`，同步其有效字段测试。
- [ ] 运行 Windows 全量 unittest、WSL 全量 unittest、compileall 与 `sh -n src/zero-kvm-gadget`。定点更新发布摘要，只暂存本任务文件，提交 `feat(zero-kvm): support explicit Windows disk media`。

## 任务 3：开发机镜像构建与校验

这一任务仅处理本地普通文件。生产入口为 `python3 tools/build_windows_usb.py --iso ABS_ISO --sha256 EXPECTED_DIGEST --output ABS_IMG --work-dir ABS_NEW_DIRECTORY`。

- [ ] 先在 `test_windows_builder.py` 覆盖输入路径检查、7z 路径解析和空间算法。以下测试分别要求拒绝越界、重复大小写路径和超过镜像预算的载荷，不能仅验证 mock 被调用：

```python
import importlib.util
import tempfile
from pathlib import Path
from unittest import TestCase

SCRIPT = Path(__file__).resolve().parents[1] / 'tools/build_windows_usb.py'


class WindowsBuilderTests(TestCase):
    def builder(self):
        self.assertTrue(SCRIPT.is_file(), 'Windows image builder not implemented')
        spec = importlib.util.spec_from_file_location('windows_builder', SCRIPT)
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        return module

    def test_archive_paths_are_confined_and_unique(self):
        builder = self.builder()
        valid = '----------\nPath = sources/install.wim\nSize = 10\nFolder = -\n'
        self.assertEqual(builder.archive_paths(valid), {'sources/install.wim'})
        for name in ('../outside', '/outside', 'C:/outside', 'a/../../outside'):
            with self.subTest(name=name), self.assertRaises(ValueError):
                builder.archive_paths(valid.replace('sources/install.wim', name))
        with self.assertRaises(ValueError):
            builder.archive_paths(valid + '\nPath = SOURCES/INSTALL.WIM\nSize = 10\nFolder = -\n')

    def test_image_size_has_a_hard_cap(self):
        builder = self.builder()
        self.assertEqual(builder.image_size(1, 1), 512 * 1024**2)
        with self.assertRaises(ValueError):
            builder.image_size(9 * 1024**3, 1)

    def test_existing_output_is_never_overwritten(self):
        builder = self.builder()
        with tempfile.TemporaryDirectory() as directory:
            output = Path(directory) / 'keep.img'
            output.write_bytes(b'keep')
            with self.assertRaises(ValueError):
                builder.new_path(output)
            self.assertEqual(output.read_bytes(), b'keep')
```

- [ ] 运行构建测试，首轮应断言构建器未实现。再添加 `tools/build_windows_usb.py` 的基础函数：

```python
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

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src'))
from media_policy import validate_windows_disk

MIB = 1024**2
MAX_IMAGE = 8704 * MIB
MAX_FILE = 2**32 - 1


def sha256(path):
    digest = hashlib.sha256()
    with path.open('rb') as stream:
        for chunk in iter(lambda: stream.read(MIB), b''):
            digest.update(chunk)
    return digest.hexdigest()


def new_path(path):
    path = Path(path).absolute()
    if path.exists() or path.is_symlink():
        raise ValueError(f'output already exists: {path}')
    if path != path.resolve() or not path.parent.is_dir():
        raise ValueError('output parent must exist without symlinks or traversal')
    return path


def archive_paths(text):
    header, marker, body = text.partition('----------\n')
    if not marker:
        raise ValueError('missing archive listing')
    paths = set()
    for block in body.strip().split('\n\n'):
        values = dict(line.split(' = ', 1) for line in block.splitlines() if ' = ' in line)
        name = values.get('Path', '')
        parts = PurePosixPath(name).parts
        if (not name or name.startswith('/') or '\\' in name or ':' in name
                or any(ord(char) < 32 for char in name)
                or any(part in ('', '.', '..') for part in name.split('/'))
                or 'Symbolic Link' in values or 'Hard Link' in values
                or 'L' in values.get('Attributes', '')
                or values.get('Mode', '').startswith('l')
                or values.get('Folder') not in ('+', '-')
                or (values.get('Folder') == '-' and not values.get('Size', '').isdigit())):
            raise ValueError(f'unsafe archive entry: {name!r}')
        folded = name.casefold()
        if folded in paths:
            raise ValueError(f'duplicate archive entry: {name}')
        if parts[-1].casefold() in ('autounattend.xml', 'unattend.xml'):
            raise ValueError('unattended setup is outside this build scope')
        paths.add(folded)
    if not paths:
        raise ValueError('empty archive')
    return paths


def tree_records(root):
    records = {}
    for path in sorted(root.rglob('*')):
        mode = path.lstat().st_mode
        name = path.relative_to(root).as_posix()
        if stat.S_ISDIR(mode):
            records[name] = {'type': 'directory'}
        elif stat.S_ISREG(mode):
            records[name] = {'type': 'file', 'size': path.stat().st_size, 'sha256': sha256(path)}
        else:
            raise ValueError(f'non-regular archive entry: {name}')
    return records


def image_size(payload_bytes, entry_count):
    needed = payload_bytes + entry_count * 4096 + 64 * MIB + MIB
    result = max(512 * MIB, ((needed + 128 * MIB - 1) // (128 * MIB)) * 128 * MIB)
    if result > MAX_IMAGE:
        raise ValueError('payload exceeds the 8.5 GiB image budget')
    return result


def require_space(available, required):
    if available < required:
        raise ValueError(f'insufficient space: available={available}, required={required}')


def wim_images(raw_xml):
    root = ET.fromstring(raw_xml)
    images = [(image.attrib['INDEX'], ET.tostring(image, encoding='unicode'))
              for image in root.findall('IMAGE')]
    if not images:
        raise ValueError('WIM has no images')
    return images
```

- [ ] 补齐新函数的失败测试：缺失列表、链接项、应答文件、文件超过 FAT32 上限、坏 XML、没有 IMAGE、空间不足及刚好足够；目录树中非普通文件也必须拒绝。只有对应测试失败后才添加所需检查。
- [ ] 添加真实工具集成测试（测试文件增加 `hashlib`、`shutil`、`subprocess`、`sys` import），先运行并观察缺少 CLI/build 入口的失败。工具未安装时仅标记 integration skip，不能据此宣称集成通过：

```python
def test_real_tools_roundtrip_keeps_source_and_image_indexes(self):
    for command in ('7z', 'wimlib-imagex', 'mkfs.fat', 'fsck.fat', 'mcopy', 'xorriso'):
        if shutil.which(command) is None:
            self.skipTest(f'integration dependency missing: {command}')
    builder = self.builder()
    with tempfile.TemporaryDirectory() as temporary:
        root = Path(temporary)
        tree = root / 'input'
        (tree / 'efi/boot').mkdir(parents=True)
        (tree / 'sources').mkdir()
        (tree / 'efi/boot/bootx64.efi').write_bytes(b'fixture, not a bootable OS')
        payload = root / 'wim-source'
        payload.mkdir()
        (payload / 'hello.txt').write_text('unchanged test data', encoding='utf-8')
        wim = tree / 'sources/install.wim'
        subprocess.run(['wimlib-imagex', 'capture', str(payload), str(wim), 'first'], check=True, capture_output=True)
        subprocess.run(['wimlib-imagex', 'append', str(payload), str(wim), 'second'], check=True, capture_output=True)
        shutil.copyfile(wim, tree / 'sources/boot.wim')
        iso = root / 'fixture.iso'
        subprocess.run(['xorriso', '-as', 'mkisofs', '-R', '-J', '-o', str(iso), str(tree)], check=True, capture_output=True)
        expected = builder.sha256(iso)
        result = subprocess.run([sys.executable, str(SCRIPT), '--iso', str(iso),
                                 '--sha256', expected, '--output', str(root / 'out.img'),
                                 '--work-dir', str(root / 'work')], capture_output=True, text=True)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        report = json.loads((root / 'work/build-report.json').read_text(encoding='utf-8'))
        self.assertEqual(builder.sha256(iso), expected)
        self.assertEqual(builder.sha256(root / 'out.img'), report['image_sha256'])
        self.assertEqual(report['wim_images_before'], report['wim_images_after'])
        self.assertEqual(len(report['wim_images_after']), 2)
        self.assertNotIn('sources/install.wim', report['files'])
        self.assertIn('sources/install.swm', report['files'])
        self.assertEqual(report['checks'], 'passed')
        (root / 'out.img').chmod(0o600)
```
- [ ] 在同一构建器追加以下流水线代码，所有格式化目标均为新建私有工作目录中的普通文件，不使用 loop 或物理设备：

```python
def build(iso, expected, output, work):
    iso = Path(iso).absolute()
    if iso.is_symlink() or not stat.S_ISREG(iso.lstat().st_mode):
        raise ValueError('ISO must be a regular file, not a link or device')
    if not re.fullmatch('[0-9a-f]{64}', expected):
        raise ValueError('expected SHA256 must contain 64 lowercase hex digits')
    output, work = new_path(output), new_path(work)
    if output == work or work in output.parents or output in work.parents:
        raise ValueError('output and private work directory must be separate')
    if output.parent.stat().st_dev != work.parent.stat().st_dev:
        raise ValueError('output and work directory must share a filesystem')
    required = ('7z', 'wimlib-imagex', 'mkfs.fat', 'fsck.fat', 'mcopy')
    for tool in required:
        if shutil.which(tool) is None:
            raise ValueError(f'missing build dependency: {tool}')
    require_space(shutil.disk_usage(work.parent).free,
                  iso.stat().st_size * 4 + MAX_IMAGE * 2 + 2 * 1024**3)
    if sha256(iso) != expected:
        raise ValueError('source ISO SHA256 mismatch')
    work.mkdir(mode=0o700)
    log = work / 'commands.log'

    def run(*args):
        command = [str(arg) for arg in args]
        print(json.dumps({'command': command}, ensure_ascii=False), flush=True)
        result = subprocess.run(command, stdin=subprocess.DEVNULL,
                                stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
        with log.open('ab') as stream:
            stream.write(json.dumps(command).encode() + b'\n' + result.stdout + b'\n')
        if result.returncode:
            raise ValueError(f'command failed ({result.returncode}): {command[0]}; see {log}')
        return result.stdout

    run('7z', 'i')
    run('wimlib-imagex', '--version')
    run('mcopy', '-V')
    listing = run('7z', 'l', '-slt', '-sccUTF-8', iso).decode('utf-8')
    listed = archive_paths(listing.replace('\r\n', '\n'))
    tree = work / 'tree'
    tree.mkdir()
    run('7z', 'x', '-y', '-sccUTF-8', f'-o{tree}', iso)
    original = tree_records(tree)
    if {name.casefold() for name in original} != listed:
        raise ValueError('extracted tree does not match the archive listing')
    for name in ('efi/boot/bootx64.efi', 'sources/boot.wim', 'sources/install.wim'):
        if original.get(name, {}).get('type') != 'file':
            raise ValueError(f'missing installation file: {name}')
    wim = tree / 'sources/install.wim'
    before_images = wim_images(run('wimlib-imagex', 'info', wim, '--xml'))
    run('wimlib-imagex', 'verify', tree / 'sources/boot.wim')
    run('wimlib-imagex', 'verify', wim)
    swm = tree / 'sources/install.swm'
    run('wimlib-imagex', 'split', wim, swm, '3800', '--check')
    run('wimlib-imagex', 'verify', swm, f'--ref={tree}/sources/install*.swm')
    after_images = wim_images(run('wimlib-imagex', 'info', swm, '--xml'))
    if before_images != after_images:
        raise ValueError('split WIM image metadata changed')
    wim.rename(work / 'original-install.wim')
    payload = tree_records(tree)
    for name, record in original.items():
        if name != 'sources/install.wim' and payload.get(name) != record:
            raise ValueError(f'original installation file changed: {name}')
    files = [record for record in payload.values() if record['type'] == 'file']
    if any(record['size'] > MAX_FILE for record in files):
        raise ValueError('file exceeds FAT32 size limit')
    size = image_size(sum(record['size'] for record in files), len(payload))
    fat = work / 'partition.fat'
    run('mkfs.fat', '-C', '-F', '32', '-S', '512', '-s', '8',
        '-h', '2048', '-g', '255/32', '-n', 'WIN_SETUP',
        fat, str((size - MIB) // 1024))
    for child in sorted(tree.iterdir()):
        run('mcopy', '-i', fat, '-s', '-Q', child, '::/')
    run('fsck.fat', '-n', '-v', fat)
    check = work / 'readback'
    check.mkdir()
    run('mcopy', '-i', fat, '-s', '-Q', '::*', check)
    if tree_records(check) != payload:
        raise ValueError('FAT32 readback differs from installation files')
    disk = work / 'disk.img'
    mbr = bytearray(512)
    struct.pack_into('<B3sB3sII', mbr, 446,
                     0, b'\0' * 3, 0xEF, b'\xff' * 3, 2048, (size - MIB) // 512)
    mbr[510:512] = b'\x55\xaa'
    with disk.open('xb') as target, fat.open('rb') as source:
        target.write(mbr)
        target.seek(MIB)
        shutil.copyfileobj(source, target, MIB)
        target.flush()
        os.fsync(target.fileno())
    validate_windows_disk(disk)
    if disk.stat().st_size != size or sha256(iso) != expected:
        raise ValueError('image length or source ISO changed')
    report = {'source': str(iso), 'source_sha256': expected,
              'image': str(output), 'image_bytes': size, 'image_sha256': sha256(disk),
              'partition_start_lba': 2048, 'windows_media_type': 'disk',
              'wim_images_before': before_images, 'wim_images_after': after_images,
              'files': payload, 'checks': 'passed', 'commands_log': str(log)}
    report_path = work / 'build-report.json'
    with report_path.open('x', encoding='utf-8') as stream:
        json.dump(report, stream, ensure_ascii=False, indent=2)
        stream.write('\n')
    disk.chmod(0o444)
    os.link(disk, output)
    print(json.dumps({'report': str(report_path), 'image_sha256': report['image_sha256']}), flush=True)
    return report


def main(argv=None):
    parser = argparse.ArgumentParser(description='Build a read-only Windows UEFI disk image')
    parser.add_argument('--iso', required=True, type=Path)
    parser.add_argument('--sha256', required=True)
    parser.add_argument('--output', required=True, type=Path)
    parser.add_argument('--work-dir', required=True, type=Path)
    args = parser.parse_args(argv)
    try:
        build(args.iso, args.sha256, args.output, args.work_dir)
    except (OSError, ValueError, ET.ParseError) as error:
        print(str(error), file=sys.stderr)
        return 1
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
```

- [ ] 集成测试断言失败时没有最终输出，例如错误源 SHA、应答文件、伪坏 WIM 和预占输出。补充真实文件系统的 symlink/FIFO 拒绝测试；Windows 不支持的测试要注明平台跳过，WSL 必须实测。
- [ ] 文件复制回读时如 7z/mtools 的真实输出与预期不同，按错误日志定位、先增加最小复现测试，再修正解析；不能放宽摘要、清单或路径安全检查让测试通过。
- [ ] WSL 安装依赖前告知用户，按以下顺序更新包索引、模拟安装和安装；模拟若包含移除系统包则停止。不运行全系统升级：

```powershell
wsl -d Ubuntu -u root --exec env http_proxy=http://192.168.1.11:7897 https_proxy=http://192.168.1.11:7897 apt-get update
wsl -d Ubuntu -u root --exec env http_proxy=http://192.168.1.11:7897 https_proxy=http://192.168.1.11:7897 apt-get -s install p7zip-full wimtools mtools xorriso
wsl -d Ubuntu -u root --exec env http_proxy=http://192.168.1.11:7897 https_proxy=http://192.168.1.11:7897 apt-get install -y --no-remove p7zip-full wimtools mtools xorriso
```
- [ ] `.gitignore` 新增 `/artifacts/windows-uefi/`，只忽略该工作产物目录。执行真实工具集成测试、全量测试、Python 编译；独立代码复审后提交构建器及测试。

## 任务 4：真实 ISO 构建与只读发布准备

- [ ] 用户已提供本地源 ISO `F:\迅雷下载\Win11_25H2_Chinese_Simplified_x64_v2.iso`。2026-09-03 13:16 从 Zero 原清单读得 SHA256 为 `7408581e67bc455ebaafb9230e531abf45b1c8864a22114a1b03893f897102e4`；本地完整摘要匹配后直接作为只读输入，不再从 Zero 下载。目标 Zero ED25519 指纹固定为 `SHA256:<YOUR_PI_HOST_KEY_FINGERPRINT>`。
- [ ] 在 WSL 使用以下命令执行，所有工具输出保留在 `commands.log`，最终产物只在完整校验通过后发布：

```powershell
wsl -d Ubuntu --exec python3 /mnt/h/py/fix_master/work/zero-kbd/tools/build_windows_usb.py --iso /mnt/f/迅雷下载/Win11_25H2_Chinese_Simplified_x64_v2.iso --sha256 7408581e67bc455ebaafb9230e531abf45b1c8864a22114a1b03893f897102e4 --output /mnt/h/py/fix_master/artifacts/windows-uefi/windows-uefi.img --work-dir /mnt/h/py/fix_master/artifacts/windows-uefi/build-20260903
```

这两个产物路径固定为：

```text
output=/mnt/h/py/fix_master/artifacts/windows-uefi/windows-uefi.img
work-dir=/mnt/h/py/fix_master/artifacts/windows-uefi/build-20260903
```

- [ ] 在任何实际构建前检查以上路径不存在；已存在时报告并选择新的本次专用文件名，不覆盖旧产物。成功标准是 report 的全部检查通过、完整镜像摘要匹配、原 ISO 摘要保持不变。
- [ ] 记录实际源/产物大小、WIM 分卷大小、镜像索引、文件数、分区布局、工具版本和校验输出到 runbook。真实大小未生成前不填写“通过”。
- [ ] 从 Zero 重新读取 `df -B1 /srv/zero-kvm/images`；用实际镜像逻辑长度加 `1073741824` 字节作最低 available 预算。不足即停止，不删除 ISO、不切 Profile、不改配置。

## 任务 5：最小部署、回退与实机验收

- [x] 独立复审本地实现；Critical/Important 问题修复并重测后才能部署。
- [x] 保存远端受管文件到本次唯一备份目录；备份清单记录实际路径和 SHA256。实际为 `/var/backups/zero-windows-uefi-20260903.hMklAw`，不复制整份旧 ISO。
- [x] 保持 SAFE，把镜像上传到 `/srv/zero-kvm/images/` 内新的专用暂存文件；完整摘要相同且余量至少 1 GiB 后，设置 root:root/0444，再同文件系统无覆盖地发布为新名称。15:06 发布成功，没有双份镜像空间占用。
- [x] 备份后仅部署本项变更的源码/config/gadget；原 `IOSchedulingClass=idle` 不变。SHA 清单增加新镜像项但保留原 ISO。配置将 `images.boot_windows` 指向新文件并设置 `windows_media_type=disk`，其他配置值不变。
- [x] 配置/清单发布前后保持 SAFE，恢复必要依赖服务并等待既有完整后台校验；15:16:13 通过 `digest_for` 门槛激活 `boot-windows`，实际长度为 `8589934592` 字节。
- [x] 设备侧检查通过：configfs `ro=1`、`cdrom=0`、键盘 HID 单接口、无鼠标/网络服务，USB configured/high-speed，键盘导航与 HDMI 有效。BIOS 存储识别/启动仍未通过，不能把设备侧结果记为主机启动成功。
- [ ] 告知用户即将开始目标启动验收；利用一次性 UEFI 启动菜单和逐步截图进入 Windows 首个交互页面。只测试导航键，不执行安装/修复/分区，不保存 BIOS 设置。
- 本项部分实测完成：16:19 已到 Windows 11 安装程序首个交互页，但为媒体驱动提示，未将其记为正常安装首页通过；后续只读介质识别诊断与结束测试尚待用户协调。
- [ ] 若目标重启使 Zero 断电回 SAFE 或 BIOS 不接受热重枚举，报告供电/枚举阻塞并协调连接，不擅自更改开机默认 SAFE。
- [ ] 用户协调下安全结束启动测试、恢复 SAFE；核验键盘与 HDMI，提交实测证据。回退先卸下存储，再恢复备份代码、配置与清单；原 ISO 和新镜像均保留。

## 计划自查与验收记录格式

- [ ] 覆盖：构建普通文件/路径边界 → 任务 3；WIM/FAT32 完整性 → 任务 3/4；空间/保留原 ISO → 任务 4/5；显式介质/旧配置兼容/SAFE → 任务 1/2/5；主机首屏边界 → 任务 5。
- [ ] 类型一致：`windows_media_type` 只允许 `cdrom`/`disk`；策略第三参缺省 `cdrom`；既有 `iso_sha256` 字段不改名。
- [ ] 摘要只记录实际生成值。部署备份目录、暂存文件名和镜像摘要是运行产生的数据，不是预先虚构的常量。
- [ ] 每个阶段记录“命令、返回码、测试通过/跳过数、失败原因、下一门槛”；本地测试和设备侧挂载不能替代目标机安装首页证据。
