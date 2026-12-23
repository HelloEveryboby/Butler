# 自升级：能验证、能回滚、不丢用户数据

`butler upgrade` 的目标不是「一键换新」，而是**每一次升级都能说清楚改了什么、失败了能退回哪**。
实现：`butler/core/self_upgrade.py`（唯一入口）+ `butler/cli/upgrade_cmd.py`（命令）。
版本号唯一来源：仓库根 `VERSION`（`butler.__version__` 也从这里读）。

## 一、命令

```bash
butler upgrade status        # 当前版本 / 上次状态 / 有哪些备份 / 锁是否还在
butler upgrade check         # 问 GitHub 最新 Release（只读，不改任何文件）
butler upgrade apply --from-zip Butler-2.2.0.zip --manifest manifest.json
butler upgrade apply --from-zip ... --dry-run    # 只校验 + 预演，不写
butler upgrade apply --from-zip ... --allow-downgrade   # 默认拒绝降级
butler upgrade rollback [--id 20261223-085040-2.2.0]
butler upgrade backups
```

`status`、`open` 这类「只读命令」进来时都会先跑一次 `recover()`：
上一次升级如果停在「已备份/已写入」阶段，会自动还原，不让你在半截版本上继续用。

## 二、发布清单 `manifest.json`

```json
{
  "version": "2.2.0",
  "min_python": "3.10",
  "files": {
    "VERSION": "sha256…",
    "butler/core/self_upgrade.py": "sha256…"
  },
  "delete": ["butler/core/旧模块.py"],
  "changelog": "- 修了什么"
}
```

- **只认清单里的文件**：没列出的文件不会被写入；列出的文件缺一个就整体拒绝。
- **逐文件 SHA-256**：任何一个字节不符，一个文件都不写（实测：把 VERSION 改成 2.9.9 后重打包，提示「校验失败，1 个文件对不上（例如 VERSION），拒绝写入」）。
- **`delete` 里的旧文件**：先备份再删，且受保护路径（`data/` `logs/` `config/` `.env`）永远不会被删。
- **可选签名**：清单旁边放 `manifest.json.asc` 时用 `gpg --verify` 验；验不过或本机没有 gpg 都拒绝升级。
- **不带清单的 Release 直接拒绝**：`butler upgrade check` 会明确说「发布没有 manifest.json，无法校验」。

## 三、落地流程（apply）

1. **抢锁**：`data/upgrade/upgrade.lock`（`O_EXCL`），同一时间只允许一个升级；持锁进程已死或超过 6 小时会被接管。
2. **比版本**：目标 ≤ 当前且没加 `--allow-downgrade` → 直接拒绝。
3. **比 Python**：低于清单 `min_python` → 拒绝。
4. **解包到 staging**：只解清单文件，路径拒绝绝对路径与 `..`；逐个核对 SHA-256。
5. **备份**：把「将被覆盖 / 将被删除 / 将新增」的文件打成一个 zip（`data/upgrade/backups/`），只保留最近 3 份。
6. **原子写**：每个文件先写 `.upgrade-new` 再 `os.replace`，不会出现写了一半的文件。
7. **用户配置只更新默认值**：清单里的 `config/xxx` 落到 `config/defaults/xxx`，你改过的 `config/xxx` 不动。
8. **健康检查**：子进程 `python -c "import butler, butler.core.constants"`，能导入且能打印版本才算过；失败 → 自动还原备份 → 状态记为 `rolled_back`。
9. **记状态 + 日志**：`data/upgrade/state.json` 记录阶段，`logs/upgrade-<时间>.log` 记录每一步。

## 四、回滚与断电

- `butler upgrade rollback`：默认回到最近一次备份；会把「升级新增的文件」删掉、被覆盖的写回、被删的恢复。
- 断电 / 进程被杀：状态停在 `written` 时，下次任何 `butler upgrade` 命令都会先 `recover()` 自动还原。
- 备份保留 3 份，超出的自动清理（磁盘不会无限增长）。

## 五、实测（本机 Linux，临时副本 /tmp/butler-rh）

```text
$ butler upgrade apply --from-zip Butler-2.2.0.zip --manifest manifest.json
已升级 2.1.0 → 2.2.0；回滚：butler upgrade rollback 20261223-085040-2.2.0

$ cat VERSION
2.2.0
$ ls docs/UPGRADE_REHEARSAL.md      # 新文件已落地
docs/UPGRADE_REHEARSAL.md

$ butler upgrade rollback
已回滚到备份 20261223-085040-2.2.0（还原 1 个文件）
$ cat VERSION
2.1.0                                # 新文件也被删掉

$ butler upgrade apply --from-zip tampered.zip --manifest manifest.json
校验失败，1 个文件对不上（例如 VERSION），拒绝写入
```

单元测试：`tests/unit/test_self_upgrade.py`（23 项）覆盖版本比较、降级拒绝、路径越界、
哈希不符、锁竞争与僵死锁接管、备份只留 3 份、预演不写、受保护路径不被覆盖、
健康检查失败回滚、断电恢复、清单缺失/网络错误的检查结果。

## 六、仍然不做的

- **不做无人值守自动升级**：阶段三（安全落地）之前，任何自动升级都可能把用户卡在半路；现在是「你确认才升」。
- **不自动迁移数据**：数据格式变化的迁移脚本还没写；升级只动代码与 `config/defaults/`。
- **不静默降级**：降级必须显式 `--allow-downgrade`，且同样走备份 + 健康检查。
- **签名不是默认强制**：仓库目前没有签名发布流程，清单可选带 `.asc`；有签名就必验，没签名就只保证哈希一致。

## 七、待决定（需要拍板）

| 问题 | 现状 | 建议 |
| :--- | :--- | :--- |
| 最低 Python | `requires-python >= 3.10`，`doctor` 推荐 3.10/3.11 | 保持 3.10+，CI 用 3.11 |
| 是否强制签名 | 可选，有则必验 | 有了发布密钥后再强制 |
| 用户怎么装 | git clone 与 zip 包都支持 | 普通用户发 zip + manifest，开发者 `git pull` 手改 |

> 提醒：自动检查更新在阶段三之前不开启；`butler upgrade check` 只读，不会自己动手。
