# 主内内核：Git 磁盘格式说明

这是 Butler 的**主内**（`butler/core/git_inner/`）内核——用 REA 方式逆向 Git 磁盘格式后
自己写出来的实现，不依赖 libgit2 / dulwich / pygit2，也不 shell 出去调 git。

- 入口：`api.py` 的 `Repo`（快照 / 状态 / diff / log / show / restore / rollback）
- 磁盘格式：`_core.py`（对象库、索引 v2、引用、提交图、pack/delta、三方合并）
- 用真实 git 当裁判的验证：`python3 scripts/verify_git_inner.py`（58 项）
- 嵌入层测试：`pytest tests/test_git_inner.py`（18 项）
- 想跑一遍看效果：`python3 scripts/demo_git_inner.py`

下面这份是磁盘格式与命令行为的对齐说明，改内核前请先读它。

---

## 方法：把「字节」而不是「文档」当契约

不看文档抄实现，而是观察 Git 写在你磁盘上的字节，按观察到的格式重写一份，
再让真 Git 当裁判逐字节验收。

交付物三个文件，纯标准库，不依赖 git 二进制（运行时一次都不调 `git`）：

| 文件 | 作用 |
|---|---|
| `minigit.py` | Git 核心实现（对象库 / 索引 / 引用 / 提交图 / 差异 / 三方合并）|
| `verify.py` | REA 验证套件：56 项断言，全部以真实 `git` 输出为期望值 |
| `README.md` | 本文件：逆向出的格式、命令矩阵、对齐细节、局限 |

```bash
python3 verify.py          # 全量验证，期望「56 通过 / 0 失败」
python3 verify.py --keep   # 保留临时仓库，方便手工用 git 复查
python3 minigit.py help    # 命令一览
```

验证跑完后，仓库可以直接交给真 git 继续用：

```bash
mkdir demo && cd demo
python3 minigit.py init -b main .
echo hello > a.txt && python3 minigit.py add -A && python3 minigit.py commit -m "first"
git fsck --strict && git log --oneline && git status --porcelain   # git 认为一切正常
git gc --aggressive                                                # 打包后 minigit 照样能读
```

---

## 1. REA 方法：把「格式」而不是「文档」当契约

逆向一个 VCS 的可验证等价物，观测面只有三个，且都能被第三方（真 git）直接检验：

1. **磁盘字节**：对象文件、`.git/index`、`refs/*`、`packed-refs`、`.pack`/`.idx`。
2. **命令行为**：`status --porcelain`、`diff`、`log --oneline`、`show` 的 stdout 与退出码。
3. **交叉验收**：minigit 写 → git 读（`fsck --strict`、`ls-files -s`、`log`）；git 写（含 `gc` 打包）→ minigit 读。

凡是能被上面三条判定的，就复刻；不能被判定的（例如内部缓存结构），就不猜。

---

## 2. 逆向出来的格式

### 2.1 松散对象

```
文件路径：.git/objects/<sha[0:2]>/<sha[2:]>      内容：zlib( "<type> <len>\0" + payload )
id       = SHA1( "<type> <len>\0" + payload )     ← 头部参与哈希，len 是 payload 字节数（十进制 ASCII）
type     = blob | tree | commit | tag
```

### 2.2 tree 对象

```
"<mode> <name>\0" + 20 字节二进制 sha，串联、无分隔、无结尾符
mode: 100644 普通文件 / 100755 可执行 / 120000 符号链接 / 40000 目录（注意是 40000，五位）
排序: 目录按 name + "/" 参与比较，所以 "a.txt" 在 "a/" 之前、"a0" 之后
```

目录按 `name + "/"` 排序这一点必须照抄，否则 `write-tree` 的 sha 与 git 不同（会连带所有 commit id 全错）。

### 2.3 索引 `.git/index`（DIRC v2）

```
头 12 字节: "DIRC" + version(4, BE) + entry_count(4, BE)
每项:
  ctime_sec, ctime_nsec, mtime_sec, mtime_nsec   4×4 BE
  dev, ino, mode, uid, gid, size                 6×4 BE
  sha                                            20 字节裸二进制
  flags                                          2 BE: 低 12 位 = path 长度, 13-14 位 = stage, 15 位 = assume-valid
  path                                           UTF-8 + NUL
  padding                                        补到 8 字节边界：pad = (8 - (62 + len(path) + 1) % 8) % 8
尾: SHA1(前面所有字节)
```

- 固定段 62 字节 = 10×4 + 20 + 2。
- 排序键是 `(path 字节序, stage)`；**stage** 就是合并冲突的三阶段：1=base、2=ours、3=theirs。
- 同一 path 可以有 1/2/3 三条记录同时存在，这就是 `git status` 报 `UU` 的全部秘密，没有额外状态文件。

### 2.4 引用

```
.git/HEAD               "ref: refs/heads/main\n" 或裸 sha（分离 HEAD）
.git/refs/heads/<name>  裸 40 位十六进制 + "\n"
.git/refs/tags/<name>   同上（轻量标签）
.git/packed-refs        "<sha> <refname>" 每行一条，以 "^<sha>" 表示该 tag 指向的 tag 对象
读取优先级：松散 ref 覆盖 packed-refs
```

### 2.5 commit 对象

```
tree <sha>
parent <sha>        （0..n 行，合并提交 n=2）
author <名字> <邮箱> <unix 秒> <±HHMM>
committer <同上>

<消息体>
```

### 2.6 pack 与增量（只读，够用即可）

```
.git/objects/pack/pack-*.idx  v2:
  "\377tOc" + version(2)
  256 项 fanout（累计计数，用于二分定位）
  N×20 字节 sha（升序）
  N×4 字节 crc
  N×4 字节偏移（最高位为 1 时，低 31 位是「大偏移表」下标）
  大偏移表：8 字节 BE 偏移
  尾部：对应 pack 的 sha + 自身 sha

.git/objects/pack/pack-*.pack 对象头:
  首字节: bit7 继续位 + bit4-6 类型(1=commit 2=tree 3=blob 4=tag 6=ofs_delta 7=ref_delta) + 低 4 位长度低位
  后续字节: bit7 继续位 + 7 位长度（小端序变长）
  OFS_DELTA: 变长负偏移（每字节 7 位，且后续结果要 +1 递推）
  REF_DELTA: 20 字节 base sha
  delta 指令流: 高位置 1 = copy（低位掩码选择 offset/size 字节），置 0 = insert 长度 + 字面量
```

`git gc --aggressive` 会把整个仓库压成 OFS_DELTA 链，minigit 读它得先按 base 递归还原再校验长度。

---

## 3. 命令覆盖

| 类别 | 命令 |
|---|---|
| 仓库 | `init [-b]`、`clone <本地路径>`（含拷贝打包对象） |
| 对象层 | `hash-object [-w]`、`cat-file -t/-s/-p`、`ls-tree [-r] [-l]`、`write-tree`、`commit-tree`、`update-ref` |
| 工作区 | `add [-A] <path…>`、`status [--porcelain]`、`rm [--cached]`、`checkout`/`switch [-b]`、`reset --soft/--mixed/--hard` |
| 提交图 | `commit -m/--allow-empty/--amend`、`log [--oneline] [-n] [--graph]`、`show`、`rev-parse`（含 `~n`/`^n`/短 sha） |
| 差异 | `diff`、`diff --cached`、冲突期 `diff --cc` |
| 分支与合并 | `branch [-d]`、`merge`（快进 / 三方 / 冲突）、冲突解决后 `add`+`commit` 收尾 |
| 其它 | `tag`、`config [--global]` |

未实现（有意留白，见第 6 节）：`rebase`、`stash`、`fetch/push`、`gc/repack`（写包）、rename/copy 检测、
`cherry-pick`、`reflog`、hooks、submodule、LFS。

---

## 4. 本轮踩出来的对齐细节（都是「不测就必然写错」的地方）

1. **`index` 行的模式位只在两侧都存在且模式相同时才打印**。
   新增文件是 `index 0000000..fa49b07`（不带 100644），删除文件是 `index f719efd..0000000`（也不带）。
2. **`diff` 判「变没变」只认内容 id，不认 stat**。
   用 stat（size/mtime）判断会把「刚 add 过、stat 变了但字节相同」的文件算成改动，输出只有头、
   没有 hunk 的空 diff 段——真 git 不会这么写。修正后 `diff` 与 git 逐字节相同。
3. **`--cc` 是稠密组合差异**：只有「同时偏离两个父版本」的行才成为核心段落，只偏离一侧的段落
   整段省略（那部分留给逐父 diff 展览）。上下文按「纯上下文行」数 3 行扩张。
   照这个规则实现后，单段冲突、多段冲突的 `diff --cc` 都与 git 逐字节一致。
4. **`merge` 的祖先判定方向容易写反**：`base == other` 才是 "Already up to date"，
   `base == ours` 才是快进——写反会表现为「明明能快进却说已最新」。
5. **冲突文件不要往对象库里塞「带冲突标记」的 blob**：标记只属于工作区；一旦入对象库，
   解决冲突后那个 blob 就成了 `git fsck` 眼里的 dangling object。
6. **冲突期间索引要留 1/2/3 三个阶段**，并在 `commit` 时拒绝（退出码 1，与 git 相同）。
   `add` 一个路径必须把该 path 的所有阶段一并清掉，否则冲突永远解决不完。
7. **`log` 要用「committer 时间降序 + 计数去重」的堆遍历**，简单的 DFS 在有合并历史时顺序会和
   `git log --oneline` 不一致。
8. **`show` 对合并提交默认不输出补丁**；日期格式里「日」不补零，且要按提交自带的时区偏移换算。
9. **tree 排序**（第 2.2 节）与**索引 8 字节对齐**（第 2.3 节）是两处最容易「看起来能跑、
   id 却全错」的陷阱。

---

## 5. 验证套件（`verify.py`）在验什么

| 组 | 断言数 | 内容 |
|---|---|---|
| 1 对象层 | 6 | `hash-object`/`write-tree`/`commit-tree` 与 git 同 id；git 能 `cat-file`；`fsck --strict` 认可 |
| 2 工作区 | 9 | `status --porcelain`、`diff --cached`、`diff`、`show`、`log --oneline`、chmod 引起的模式变化 |
| 3 分支/合并 | 15 | 快进、三方合并、冲突标记、`UU`、1/2/3 阶段、拒绝提交、解决后双亲与 fsck、分离 HEAD、`reset --hard` |
| 4 打包对象 | 8 | `git gc` 之后 minigit 仍能读 log/cat-file/ls-tree，并能在打包仓库上继续提交且 git 认可 |
| 5 clone | 5 | 克隆打包仓库后 git `fsck` 通过、工作区干净、log 一致 |
| 6 引用/标签/配置 | 5 | 标签、分支、`rev-parse HEAD~1`、`config --global`、`update-ref` |
| 7 忽略规则 | 2 | `.gitignore` 下 `status` 一致、`add -A` 不吞被忽略文件 |
| 8 冲突期组合差异 | 2 | 单段 / 多段冲突的 `diff --cc` 与 git 逐字节一致 |

判定方式统一是「同一输入 → 两份输出相等」：要么两边 stdout 直接比对，要么让 git 去读 minigit 写的仓库。

---

## 6. 已知局限

- **只写松散对象，不写 pack**：能读 `.idx`/`.pack`（含 delta 链），但 `gc`/`repack` 没实现，
  仓库长期使用会一直散着。
- **无网络层**：`clone`/合并 base 全在本地文件系统内完成，`fetch`/`push`/smart HTTP 未做。
- **无 rename/copy 检测**：重命名会显示成「删一个 + 加一个」，与 git 默认的相似度检测不同。
- **无 `rebase`/`stash`/`cherry-pick`/`reflog`**，也没有 hooks、submodule、`.gitattributes` 过滤器。
- **合并策略**：行级 diff3（按 `SequenceMatcher` 对齐），不是 git 的 recursive/ort；冲突标记的
  上下文行数与 git 一致，但极端「双方交错改动同一段」的情形可能与 git 切分不同。
- **二进制冲突**不做内容合并，只保留 ours 并报冲突。

---

## 7. 装进 Butler

`butler-git/` 是这套内核的可嵌入版本：不依赖系统 git、进程内调用、带本地 IPC 与 agent 用的 SKILL.md。

```bash
cd butler-git && python3 test_butler_git.py     # 16 项 Butler 侧行为
python3 demo.py                                 # 走一遍快照 / 看变更 / 单文件撤销 / 整体回滚
```

细节见 `butler-git/README.md`。内核仍是这里这一个源文件，改完跑 `python3 butler-git/sync_core.py` 同步过去。
