# 软件清理：能替代 Geek Uninstaller 吗

结论：**能,但不是靠「敢删」,是靠「先记录、再删、可还原」。**

Windows 上的 Geek Uninstaller 之所以被信任,是因为它在你按下删除之前,把所有可疑目录和注册表项摆出来给你勾。
Butler 的软件清理按同样的思路重做了两件事:匹配不再靠子串猜、删除一律先进隔离区。

| 能力 | Geek Uninstaller | Butler（现在） |
| :--- | :--- | :--- |
| 列出已安装软件 | 注册表 Uninstall 分支 | Linux: `.desktop` / dpkg / snap / flatpak；Windows: 注册表 + MSI 缓存；macOS: `/Applications` |
| 官方卸载程序 | 直接调起 | 能读能显示,默认**不替你按**（会弹窗、要你点）,需要时 `--run-uninstaller` |
| 残留目录扫描 | 按名字模糊匹配 | 严格词序列匹配,短名只认完全相等 |
| 删除前勾选 | 有 | 有（面板逐项勾选,CLI 打印清单后确认） |
| 删错了能还原 | 回收站（部分场景） | 隔离区整批还原,注册表项导出 `.reg` |
| 注册表清理 | 有 | 有,且**导出成功才删**,分支白名单 |
| 系统目录保护 | 靠经验 | 路径守卫:白名单根 + 深度 + 系统目录名 + 软链逃逸 |
| 需要管理员权限时 | 自己弹 UAC | 明确告诉你「需要提权」,不硬闯 |

## 一、为什么原来的实现不能直接用

仓库里原有一版 `geek_uninstaller`（约 1500 行）,功能面很全,但有三处会真删错:

1. `utils.name_matches` 用双向子串包含。卸载「Code」会命中任何含 `code` 的目录,卸载「Go」会把 `google` 带走。
2. `clean_leftovers` 扫完直接 `shutil.rmtree`,没有白名单、没有备份、没有勾选。
3. 注册表只扫不删（`continue` 跳过）,等于少了半个功能。

## 二、现在的结构

```
butler/core/system/geek_uninstaller/
├── core/
│   ├── matching.py     名字匹配（3 分制，短名只认相等）
│   ├── guard.py        路径守卫（白名单根 / 深度 / 系统目录 / 软链）
│   ├── quarantine.py   隔离区（move / restore / purge）
│   ├── registry.py     注册表（扫描 / 导出 / 删除，非 Windows 走空实现）
│   ├── uninstaller.py  plan() 与 apply() 两阶段
│   ├── cleaner.py      垃圾清理（独立于卸载）
│   └── monitor.py      安装/卸载监控
├── main.py             12 个动作的统一入口
└── cli.py              butler app 子命令
```

### 1. 匹配：宁可漏报，不可错删

`core/matching.py` 只认三种情况:

| 得分 | 条件 | 例子 |
| :--- | :--- | :--- |
| 3 | 归一化后完全相同 | `Steam` = `Steam` |
| 2 | 候选是目标的**尾部词**且够长（≥4 字符） | `Code` ← `Visual Studio Code` |
| 2 | 词序列一致，只是分隔符/大小写不同 | `Notepad++` ≈ `notepad` |

噪声词（`app` / `client` / `x64` / `pro` …）先剔除再比。**没有子串包含**:
`chrom` 不会命中 `chromium`,`ar` 不会命中 `firefox`,`Go` 不会命中 `google`。

### 2. 守卫：什么都能删，就是不能删系统

`core/guard.py` 对每个候选路径做六道判定,任何一道不过就标成「不可选」并给出原因:

- 必须是绝对路径,且不是 `/`、`~`、`..`、家目录、盘符根；
- 必须落在平台白名单根之内（Linux: `~/.config` `~/.cache` `~/.local/share` `~/.local/state` `~/.local/bin` `/opt` `/usr/local/share` `/usr/share/applications`）；
- 相对白名单根的层级 1–6 层（太浅是根目录,太深多半是误判）；
- 路径里不能出现 `windows` `system32` `programdata` `etc` `usr` `opt` 这类系统目录名；
- 软链解析后不能跑到根之外；
- 公共目录（`/usr/bin`、`/usr/local/bin`、`/opt` 这类）不会被当成某个软件的安装目录。

### 3. 两阶段：先出计划，再按勾选执行

```python
plan = Uninstaller().plan(sw)          # 不删任何东西，只列候选
Uninstaller().apply(sw, files=[...], registry_items=[...])   # 只删计划里且勾选的
```

`apply` 会再校验一遍:「不在计划内」和「守卫说不行」都直接拒绝,即使调用方硬塞 `/etc/passwd` 也删不掉。
执行的顺序是:

1. 需要提权但当前不是管理员 → 直接返回提示,不动手；
2. 建隔离批次 `uninstall-YYYYmmdd-HHMMSS-xxxx`；
3. 可选跑官方卸载器（`run_uninstaller=True`）；
4. 注册表项先 `reg export` 到批次目录,导出成功才 `reg delete`；
5. 文件逐个 `shutil.move` 进隔离区（同一块盘上不占双份,跨盘也能搬）。

### 4. 隔离区：删错了能回来

```
data/quarantine/uninstall-20261222-153000-ab12/
├── manifest.json                 # 原始路径 → 存放路径、大小、类型
├── payload/home/you/.config/app/ # 原样搬进来的文件
└── registry/App.reg              # 注册表备份
```

- `butler app restore <id>`：原位没有被占用就搬回去,已被占用则跳过并说明,不覆盖；
- `butler app quarantine`：看还有哪些批次、多大；
- `butler app purge <id>`：彻底删除,不可恢复。

注册表项**不会**自动还原——`.reg` 需要你自己双击导入,因为注册表合并比文件搬回去危险得多。

## 三、怎么用

### 命令行

```bash
butler app list                       # 列出已安装软件
butler app list --search chrome       # 按名字过滤
butler app plan "Visual Studio Code"  # 只出计划：残留目录 + 注册表项
butler app remove "Visual Studio Code"          # 打印计划 → 交互确认 → 隔离
butler app remove "Visual Studio Code" --dry-run # 只预演
butler app quarantine                 # 看隔离区
butler app restore uninstall-20261222-153000-ab12
butler app purge uninstall-20261222-153000-ab12
butler app paths                      # 打印允许删除的白名单根
```

名字打不全没关系,会提示候选:

```
$ butler app plan chromium
未找到匹配的软件：chromium
你是不是想找：Chromium Browser
换名字再试，例如：butler app plan "Chromium Browser"
```

### 面板

「软件」屏（`butler open` → 软件）：

1. 上方搜索框按名字过滤,每条显示版本、大小、来源、安装位置；
2. 点「看残留」弹出计划:目录逐项勾选、注册表项逐项勾选,不可选的会写明原因；
3. 点「移到隔离区」执行,完成后列表和隔离区同时刷新；
4. 隔离区卡片上有「还原」和「彻底删掉」。

## 四、和三档目标的对应

| 档位 | 内容 | 状态 |
| :--- | :--- | :--- |
| A 演示可用 | 能列出软件、能扫残留、界面能点 | 已完成 |
| B 真替代 | 严格匹配 + 路径守卫 + 隔离区 + 注册表导出后删除 + 提权判断 + 勾选确认 | 已完成 |
| C 产品化 | 测试、文档、面板屏、CLI、全量回归 | 已完成（`tests/unit/test_geek_uninstaller.py` 23 项） |

## 五、仍然不做的部分（有意为之）

- **不自动调起官方卸载器**：那一步会弹窗、要用户点「下一步」,自动跑会让「一键清理」变成黑箱。要跑就显式 `--run-uninstaller`。
- **不删注册表到厂商一层**：`Software\Vendor` 这种层级会被判「过浅」,避免删掉同厂其它软件。
- **不自动导入 `.reg`**：还原注册表必须人工确认。
- **不动包管理器管的软件**：dpkg / snap / flatpak 装的软件,清残留可以,卸载请用 `apt` / `snap` / `flatpak`,否则包数据库和磁盘会不一致。
- **不做「一键推荐清理」**：删什么是用户的决定,工具只负责把风险摆清楚。

## 六、验证

```bash
python3 -m pytest tests/unit/test_geek_uninstaller.py -q   # 23 passed, 1 skipped
python3 -m pytest tests/unit -q                            # 860 passed, 3 skipped
python3 -m ruff check butler tests scripts                 # clean
```

测试覆盖:短名不误判、子串不算匹配、守卫拒绝 `/etc` 与家目录与软链逃逸、
隔离区搬走与还原、原位冲突不覆盖、`apply` 拒绝计划外路径、`_msi_to_uninstall` 只换参数位、
注册表「先导出再删除」的顺序。
