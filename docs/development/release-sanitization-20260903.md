# 未发布历史脱敏与发布记录

日期：2026-09-03。范围仅为开发机本地 Git 与现有 GitLab 项目，不恢复硬件测试。

## 1. 授权与发现

用户要求归档全部开发细节并推送 GitLab。发布前扫描发现 `work/pi3-kvm/tests/test_hermes_assets.py` 的一条 `assertNotIn` 断言直接包含真实 SSH 密码，因此先暂停推送。用户随后明确授权“去掉密码再推”。

本次删除的是这条含密码的测试断言及其历史版本，不是关闭运行时鉴权，也没有修改设备密码。其余技能边界、命令白名单与运行时实现不变。只修 HEAD 会继续泄露旧版本，故清理全部未发布的相关历史。

## 2. 备份、隔离与精确变更

| 项目 | 已核验值 |
| --- | --- |
| 原远端 main 指向的提交（对象不改写） | `5c72047ab978d50f12015bdc286eeb90c20080a2` |
| 清理前本地 HEAD | `6ba8a1786e4548a41744fd942d9fc8a5cdbad963` |
| 清理后归档 HEAD | `7eb0622eb3c1dfe4baa118a2e8c26eba75fc1780` |
| 未发布范围 | 131 个提交，不压缩/删除提交 |
| 改变编号的提交 | 65 个；均由删除断言及父提交编号变化引起 |
| 改变的测试文件版本 | 7 个 blob 版本；每个版本仅删除同一行 |
| 完整映射 | [132 条映射 CSV](commit-map-20260903.csv)，含原始初始提交及本次归档提交（含表头共133行） |
| 用户未提交内容 | 112 个文件，共 65,314,783 字节；备份与原件 SHA256 一致 |

本机可恢复备份位于 `H:\py\fix_master\.git\private-backups\release-20260903`：

- `before-sanitize.bundle`：清理前全部 refs 的 Git bundle，已通过 `git bundle verify`。
- `worktree/` 与 `worktree-state.json`：原有未提交文件及大小/SHA256；替换 main 前后均核对一致。
- `sanitized.git/`：隔离 bare 仓库；清理后对象完整性检查通过。
- `rewrite-report.json`：逐提交映射和处理计数；一次性清理/扫描脚本同目录保留，仅供本地审计。

这些是**含旧敏感信息的本地备份**，不属于可发布资料，不能上传或分享。Git reflog 和 Codex 内部 refs 未擅自清理；本次不宣称本地旧对象已彻底擦除。

## 3. 执行方式与不变条件

实际执行过的关键操作（执行记录，不是要求新环境重放）：

1. `git fetch origin main`：确认 GitLab 仍停在原始初始提交。
2. `git bundle create <backup>/before-sanitize.bundle --all` 和 `git bundle verify`：保存可恢复历史。
3. `git clone --bare --no-hardlinks H:\py\fix_master <backup>/sanitized.git`：隔离处理，不在有用户修改的工作树直接过滤。
4. 一次性 Git 对象转换：只处理 `origin/main..main`，删除目标断言；逐提交验证树的变化路径只有该测试文件，文件差异仅为删除这一行，所有提交其他头字段及消息原样保留。
5. 验证原始 base 仍是新 HEAD 祖先、未发布提交数仍为131，并运行 `git fsck --no-reflogs --no-dangling`。
6. 从隔离仓库取回新对象，使用 `git read-tree -u -m <old> <new>` 更新唯一变化文件，再用 `git update-ref ... <new> <old>` 比较并替换 main。没有使用 `reset --hard`、清理未跟踪文件或强推。
7. 更新开发文档中的64个受影响提交链接；表内保留原始编号便于对照，GitLab 链接使用清理后的提交号。文件/镜像 SHA256 摘要没有改写。

只允许向现有 `origin` 推送 `main:main`，不推送 `--all` / `--mirror`、备份 refs 或 Codex 内部 refs；远端已有初始提交不变，因此可普通快进发布。

## 4. 敏感规则扫描

隔离清理后扫描了新 HEAD 的全部可达对象：132个 commit、752个 tree、597个 blob；对 commit/blob 内容共 11,469,799 字节检查已知 SSH/GitLab 密码、API Key 形状、私钥头、含密码的 HTTP URL，规则命中为0。

这说明上述已知值与规则在待发布历史中未发现命中，不是对任意未知秘密的形式化证明。不把本地旧 bundle、reflog 和内部 refs 当成待发布 main 的组成部分。

## 5. 脱敏后的本地验证

不是沿用首次归档测试结果，本轮在清理后的工作树重新运行：

| 环境 | 测试 | 本轮结果 |
| --- | --- | --- |
| WSL Ubuntu | Zero unittest | 325项全部通过，无跳过，7.167秒 |
| WSL Ubuntu | Pi 3 unittest | 212项，1项缺少jsonschema跳过，其余通过，2.314秒 |
| Windows Python 3.13 | Zero unittest | 325项，18项平台/依赖跳过，其余通过，37.622秒 |
| Windows Python 3.13 | Pi 3 unittest | 212项全部通过，1.199秒 |
| WSL / Windows | 两套Python编译 | 通过 |
| WSL | 已跟踪 `.sh` 的 `bash -n` | 通过 |
| WSL | `work/zero-kbd/SHA256SUMS` | 44/44通过 |
| 开发文档 | 相对文件链接 | 检查范围内的全部目标均存在，含根README、开发文档和本次归档计划 |

测试命令同[构建部署手册](build-deploy-test.md)；Windows两套测试分别设置各自 `src` 的 `PYTHONPATH`。WSL运行真实小型ISO/WIM/FAT32 fixture 集成，不重做8.54GB源ISO和8GiB镜像，也不接触Zero。日志中的预期负例（拒绝额外参数、计划不存在、离线模拟）不是套件失败；跳过不算通过。

独立只读复核逐提交比较原/新对象，确认元数据、消息和顺序一致；另对已知维护密码的编码形式、常见现代API token形状和更多带口令URL形式作补充检查，未发现命中。复核不修改设备、不批准恢复硬件测试。

## 6. 验证边界

本轮仅做本地文件、历史、测试与发布检查；没有 SSH、截图诊断、按键、重启、切换 Profile 或更改任何设备服务。用户等待备用硬盘的暂停要求保持有效。此前 Windows 安装器已启动但媒体驱动提示仍待诊断，不因这次发布变成“安装成功”。

## 7. GitLab 发布验收

2026-09-03 已完成首次普通快进推送：`5c72047 → f6987bb76faec2d5b504b3dc94a93606d24acc47`。使用 `git -c push.followTags=false -c push.recurseSubmodules=no push origin main:main`，没有强推；`git ls-remote --heads origin refs/heads/main` 返回值与当时本地 HEAD 完全一致。

随后从 GitLab 新建独立 bare 克隆，不借用本地旧对象；再次扫描其全部可达历史：133个 commit、757个 tree、603个 blob，扫描内容11,553,163字节，敏感规则命中0，`git fsck` 通过。这一步验证的是实际已上传的仓库，不只验证本地准备版本。

独立发布复核：Critical 0、Important 0；文档映射条数/链接计数口径的Minor已修正。112个原有未提交文件再次逐一核对SHA256不变；未提交文字、未审核临时PNG/RAW、ISO/IMG、私有配置和旧历史备份均未加入本次推送。此验收记录作为后续纯文档提交继续普通快进发布；最新提交以GitLab `main` 为准。
