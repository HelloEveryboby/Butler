#!/usr/bin/env python3
# ruff: noqa: UP031, SIM115
"""
minigit —— 用 REA（Reverse Engineering & Analysis）方式复刻 Git 核心
==================================================================

不依赖 libgit2 / dulwich / pygit2，也不 shell 出去调用 git。
所有磁盘格式都是按真实 Git 仓库逆向出来的：

  1) 对象库 .git/objects：<type> <len>\\0 + zlib(payload)，文件名 = SHA-1
  2) 松散对象 + 打包对象（.pack/.idx v2，含 OFS_DELTA / REF_DELTA 增量链）
  3) 索引 .git/index：DIRC v2 二进制布局（含 8 字节对齐填充规则与尾部校验和）
  4) 引用：.git/HEAD 的 symref、refs/heads/*、refs/tags/*、packed-refs
  5) 提交对象：tree / parent* / author / committer + 消息
  6) 索引 ↔ 工作区 ↔ 提交 三方差异与合并

能力范围（见 README）：init / hash-object / cat-file / ls-tree / write-tree /
commit-tree / update-ref / rev-parse / add / status / commit / log / show /
diff / branch / checkout(switch) / merge / reset / rm / tag / clone / config

用法：
    python3 minigit.py -C <repo> <command> [args]
    python3 minigit.py help
"""

import contextlib
import difflib
import hashlib
import mmap
import os
import re
import shutil
import stat
import struct
import sys
import time
import zlib

VERSION = "minigit 0.1 (REA)"
EMPTY_TREE = "4b825dc642cb6eb9a060e54bf8d69288fbee4904"

# ----------------------------------------------------------------------------
# 小工具
# ----------------------------------------------------------------------------


def die(msg, code=128):
    sys.stderr.write(f"fatal: {msg}\n")
    sys.exit(code)


def warn(msg):
    sys.stderr.write(f"{msg}\n")


def sha1(data):
    return hashlib.sha1(data).hexdigest()


def b2s(b):
    return b.decode("utf-8", "surrogateescape")


def s2b(s):
    return s.encode("utf-8", "surrogateescape")


def now_ts():
    return int(time.time())


def tz_offset(ts=None):
    """返回 +HHMM 形式的本地时区偏移（与 git 的 %z 一致）。"""
    ts = time.time() if ts is None else ts
    off = -time.altzone if time.localtime(ts).tm_isdst else -time.timezone
    sign = "+" if off >= 0 else "-"
    off = abs(off)
    return "%s%02d%02d" % (sign, off // 3600, (off % 3600) // 60)


# ----------------------------------------------------------------------------
# 对象库：松散对象 + 打包对象
# ----------------------------------------------------------------------------

TYPE_NAMES = {1: "commit", 2: "tree", 3: "blob", 4: "tag"}
TYPE_CODES = {"commit": 1, "tree": 2, "blob": 3, "tag": 4}


class PackFile:
    """读取 .git/objects/pack/*.pack（idx v2 索引 + 增量链还原）。"""

    def __init__(self, pack_path):
        self.pack_path = pack_path
        idx_path = pack_path[:-5] + ".idx" if pack_path.endswith(".pack") else pack_path + ".idx"
        raw = open(idx_path, "rb").read()
        if raw[:4] != b"\xfftOc":
            raise ValueError(f"unsupported pack index version ({idx_path})")
        ver = struct.unpack(">I", raw[4:8])[0]
        if ver != 2:
            raise ValueError("unsupported pack index v%d (%s)" % (ver, idx_path))
        fan = struct.unpack(">256I", raw[8 : 8 + 1024])
        self.count = n = fan[255]
        names_off = 8 + 1024
        self.names = raw[names_off : names_off + 20 * n]
        off_off = names_off + 20 * n + 4 * n
        large_off = off_off + 4 * n
        offsets = []
        for i in range(n):
            o = struct.unpack(">I", raw[off_off + 4 * i : off_off + 4 * i + 4])[0]
            if o & 0x80000000:
                j = o & 0x7FFFFFFF
                o = struct.unpack(">Q", raw[large_off + 8 * j : large_off + 8 * j + 8])[0]
            offsets.append(o)
        self.offsets = offsets
        self.fh = open(pack_path, "rb")
        self.data = mmap.mmap(self.fh.fileno(), 0, access=mmap.ACCESS_READ)
        self.cache = {}

    def has(self, hexsha):
        return self._index_of(hexsha) is not None

    def _index_of(self, hexsha):
        key = bytes.fromhex(hexsha)
        lo, hi = 0, self.count - 1
        while lo <= hi:
            mid = (lo + hi) // 2
            cur = self.names[mid * 20 : (mid + 1) * 20]
            if cur == key:
                return mid
            if cur < key:
                lo = mid + 1
            else:
                hi = mid - 1
        return None

    def _varint(self, pos):
        c = self.data[pos]
        pos += 1
        val = c & 0x7F
        shift = 7
        while c & 0x80:
            c = self.data[pos]
            pos += 1
            val |= (c & 0x7F) << shift
            shift += 7
        return val, pos

    def read(self, hexsha):
        idx = self._index_of(hexsha)
        if idx is None:
            return None
        return self._read_at(self.offsets[idx], 0)

    def _read_at(self, offset, depth):
        if depth > 64:
            raise ValueError("delta chain too deep")
        cached = self.cache.get(offset)
        if cached:
            return cached
        d = self.data
        c = d[offset]
        typ = (c >> 4) & 0x07
        size = c & 0x0F
        shift = 4
        pos = offset + 1
        while c & 0x80:
            c = d[pos]
            pos += 1
            size |= (c & 0x7F) << shift
            shift += 7
        if typ == 6:  # OFS_DELTA：负偏移量 + 增量
            c = d[pos]
            pos += 1
            neg = c & 0x7F
            while c & 0x80:
                c = d[pos]
                pos += 1
                neg = ((neg + 1) << 7) | (c & 0x7F)
            base_off = offset - neg
            base_type, base_data = self._read_at(base_off, depth + 1)
            payload = self._inflate(pos)
            result = apply_delta(base_data, payload)
            obj = (base_type, result)
        elif typ == 7:  # REF_DELTA：20 字节基础 sha + 增量
            base_sha = d[pos : pos + 20].hex()
            pos += 20
            base_type, base_data = self.read(base_sha) or (None, None)
            if base_type is None:
                raise ValueError(f"missing delta base {base_sha}")
            payload = self._inflate(pos)
            obj = (base_type, apply_delta(base_data, payload))
        else:
            payload = self._inflate(pos)
            obj = (TYPE_NAMES.get(typ, "blob"), payload)
        self.cache[offset] = obj
        return obj

    def _inflate(self, pos):
        dec = zlib.decompressobj()
        return dec.decompress(self.data[pos:])


def apply_delta(base, delta):
    """git 的 delta 指令流：0x80 段 = copy(base)，其余 = insert 字面量。"""
    pos = 0
    src_size, pos = _delta_varint(delta, pos)
    dst_size, pos = _delta_varint(delta, pos)
    if src_size != len(base):
        raise ValueError("delta base size mismatch")
    out = bytearray()
    while pos < len(delta):
        cmd = delta[pos]
        pos += 1
        if cmd & 0x80:
            off = 0
            size = 0
            for i in range(4):
                if cmd & (1 << i):
                    off |= delta[pos] << (8 * i)
                    pos += 1
            for i in range(3):
                if cmd & (1 << (4 + i)):
                    size |= delta[pos] << (8 * i)
                    pos += 1
            if size == 0:
                size = 0x10000
            out += base[off : off + size]
        elif cmd:
            out += delta[pos : pos + cmd]
            pos += cmd
        else:
            raise ValueError("unexpected delta opcode 0")
    if len(out) != dst_size:
        raise ValueError("delta result size mismatch")
    return bytes(out)


def _delta_varint(buf, pos):
    val = 0
    shift = 0
    while True:
        c = buf[pos]
        pos += 1
        val |= (c & 0x7F) << shift
        shift += 7
        if not c & 0x80:
            return val, pos


class ObjectDB:
    def __init__(self, gitdir):
        self.gitdir = gitdir
        self.objdir = os.path.join(gitdir, "objects")
        self._packs = None

    # ---- 写 ----
    def write(self, typ, data):
        header = s2b("%s %d" % (typ, len(data))) + b"\x00"
        full = header + data
        digest = sha1(full)  # git 的对象 id = SHA1(header + payload)
        path = self.path_for(digest)
        if not os.path.exists(path):
            os.makedirs(os.path.dirname(path), exist_ok=True)
            tmp = path + ".tmp"
            with open(tmp, "wb") as fh:
                fh.write(zlib.compress(full))
            os.replace(tmp, path)
            os.chmod(path, 0o444)
        return digest

    def path_for(self, hexsha):
        return os.path.join(self.objdir, hexsha[:2], hexsha[2:])

    # ---- 读 ----
    @property
    def packs(self):
        if self._packs is None:
            self._packs = []
            pdir = os.path.join(self.objdir, "pack")
            if os.path.isdir(pdir):
                for name in sorted(os.listdir(pdir)):
                    if name.endswith(".pack"):
                        with contextlib.suppress(Exception):
                            self._packs.append(PackFile(os.path.join(pdir, name)))
        return self._packs

    def exists(self, hexsha):
        if os.path.exists(self.path_for(hexsha)):
            return True
        return any(p.has(hexsha) for p in self.packs)

    def read(self, hexsha):
        if len(hexsha) < 4:
            die(f"not a valid object name {hexsha}")
        if len(hexsha) < 40:  # 短 sha：在松散对象里做前缀匹配
            hexsha = self._expand(hexsha)
        path = self.path_for(hexsha)
        if os.path.exists(path):
            with open(path, "rb") as fh:
                raw = zlib.decompress(fh.read())
            nul = raw.index(b"\x00")
            header = raw[:nul].split(b" ")
            return b2s(header[0]), raw[nul + 1 :]
        for p in self.packs:
            got = p.read(hexsha)
            if got:
                return got
        die(f"bad object {hexsha} (missing)")

    def _expand(self, prefix):
        d = os.path.join(self.objdir, prefix[:2])
        cands = []
        if os.path.isdir(d):
            for name in os.listdir(d):
                if name.startswith(prefix[2:]):
                    cands.append(prefix[:2] + name)
        for p in self.packs:
            for i in range(p.count):
                h = p.names[i * 20 : (i + 1) * 20].hex()
                if h.startswith(prefix):
                    cands.append(h)
        cands = sorted(set(cands))
        if not cands:
            die(f"bad object {prefix}")
        if len(cands) > 1:
            die(f"short SHA1 {prefix} is ambiguous")
        return cands[0]

    # ---- 结构化 ----
    def read_type(self, hexsha):
        return self.read(hexsha)[0]

    def read_commit(self, hexsha):
        typ, data = self.read(hexsha)
        if typ != "commit":
            die(f"{hexsha} is not a commit")
        return parse_commit(data)

    def read_tree(self, hexsha):
        typ, data = self.read(hexsha)
        if typ != "tree":
            die(f"{hexsha} is not a tree")
        return parse_tree(data)

    def flatten_tree(self, tree_sha, prefix=""):
        """tree → {path: (mode, sha)}，展开所有子目录。"""
        out = {}
        for mode, name, sha in self.read_tree(tree_sha):
            path = prefix + name
            if mode.startswith("4"):  # 目录
                out.update(self.flatten_tree(sha, path + "/"))
            else:
                out[path] = (mode, sha)
        return out

    def tree_of_commit(self, commit_sha):
        return self.flatten_tree(self.read_commit(commit_sha)["tree"])


def parse_tree(data):
    """tree 对象：<mode> SP <name> NUL <20 字节二进制 sha> 依次排列。"""
    entries = []
    pos = 0
    while pos < len(data):
        sp = data.index(b" ", pos)
        mode = b2s(data[pos:sp])
        nul = data.index(b"\x00", sp)
        name = b2s(data[sp + 1 : nul])
        sha = data[nul + 1 : nul + 21].hex()
        entries.append((mode, name, sha))
        pos = nul + 21
    return entries


def parse_commit(data):
    text = b2s(data)
    head, _, message = text.partition("\n\n")
    info = {"parents": [], "message": message}
    for line in head.split("\n"):
        if not line:
            continue
        if line.startswith(" "):  # 续行（gpgsig 等）
            continue
        key, _, value = line.partition(" ")
        if key == "parent":
            info["parents"].append(value)
        elif key in ("tree", "author", "committer"):
            info[key] = value
    return info


class Person:
    def __init__(self, name, email, ts, tz):
        self.name, self.email, self.ts, self.tz = name, email, ts, tz

    @staticmethod
    def parse(line):
        m = re.match(r"^(.*?) <(.*?)> (\d+) ([+-]\d{4})$", line)
        if not m:
            return Person(line, "", 0, "+0000")
        return Person(m.group(1), m.group(2), int(m.group(3)), m.group(4))

    def __str__(self):
        return "%s <%s> %d %s" % (self.name, self.email, self.ts, self.tz)


# ----------------------------------------------------------------------------
# 索引 .git/index（DIRC v2）
# ----------------------------------------------------------------------------

# 索引项固定部分：10 个 uint32 + 20 字节 sha + 2 字节 flags = 62 字节
INDEX_ENTRY_FIXED = 62

INDEX_MODES = {
    "100644": 0o100644,
    "100755": 0o100755,
    "120000": 0o120000,
    "40000": 0o040000,
    "160000": 0o160000,
}


def index_mode_str(mode):
    if mode == 0o100644:
        return "100644"
    if mode == 0o100755:
        return "100755"
    if mode == 0o120000:
        return "120000"
    if mode == 0o040000:
        return "40000"
    if mode == 0o160000:
        return "160000"
    if mode & 0o100000:
        return "100755" if mode & 0o111 else "100644"
    return f"{mode:o}"


class Index:
    def __init__(self, path, root=None):
        self.path = path
        self.root = root
        self.entries = []  # dict: path, mode, sha, ctime, mtime, size ...

    def load(self):
        self.entries = []
        if not os.path.exists(self.path):
            return self
        with open(self.path, "rb") as fh:
            raw = fh.read()
        if len(raw) < 12 or raw[:4] != b"DIRC":
            die(f"index file corrupt: {self.path}")
        version, count = struct.unpack(">II", raw[4:12])
        if version not in (2, 3):
            die("index version %d not supported (v2/v3 only)" % version)
        pos = 12
        for _ in range(count):
            start = pos
            fields = struct.unpack(">IIIIIIIIII", raw[pos : pos + 40])
            pos += 40
            digest = raw[pos : pos + 20].hex()
            pos += 20
            flags = struct.unpack(">H", raw[pos : pos + 2])[0]
            pos += 2
            nul = raw.index(b"\x00", pos)
            path = b2s(raw[pos:nul])
            pos = nul + 1
            length = pos - start
            pad = (8 - (length % 8)) % 8
            pos += pad
            self.entries.append(
                {
                    "path": path,
                    "mode": fields[6],
                    "sha": digest,
                    "ctime": fields[0],
                    "ctime_ns": fields[1],
                    "mtime": fields[2],
                    "mtime_ns": fields[3],
                    "dev": fields[4],
                    "ino": fields[5],
                    "uid": fields[7],
                    "gid": fields[8],
                    "size": fields[9],
                    "stage": (flags >> 12) & 3,
                }
            )
        self.entries.sort(key=lambda e: (s2b(e["path"]), e["stage"]))
        return self

    def save(self):
        entries = sorted(self.entries, key=lambda e: (s2b(e["path"]), e["stage"]))
        body = b"DIRC" + struct.pack(">II", 2, len(entries))
        for e in entries:
            path_b = s2b(e["path"])
            flags = min(len(path_b), 0xFFF) | ((e.get("stage", 0) & 3) << 12)
            entry = (
                struct.pack(
                    ">IIIIIIIIII",
                    e.get("ctime", 0) & 0xFFFFFFFF,
                    e.get("ctime_ns", 0) & 0xFFFFFFFF,
                    e.get("mtime", 0) & 0xFFFFFFFF,
                    e.get("mtime_ns", 0) & 0xFFFFFFFF,
                    e.get("dev", 0) & 0xFFFFFFFF,
                    e.get("ino", 0) & 0xFFFFFFFF,
                    e["mode"] & 0xFFFFFFFF,
                    e.get("uid", 0) & 0xFFFFFFFF,
                    e.get("gid", 0) & 0xFFFFFFFF,
                    e.get("size", 0) & 0xFFFFFFFF,
                )
                + bytes.fromhex(e["sha"])
                + struct.pack(">H", flags)
                + path_b
            )
            entry += b"\x00"
            entry += b"\x00" * ((8 - len(entry) % 8) % 8)
            body += entry
        body += bytes.fromhex(sha1(body))  # 尾部校验和
        tmp = self.path + ".lock"
        with open(tmp, "wb") as fh:
            fh.write(body)
        os.replace(tmp, self.path)

    # ---- 便捷 ----
    def by_path(self):
        return {e["path"]: e for e in self.entries if e.get("stage", 0) == 0}

    def add_path(self, path, mode, digest, size=0, stage=0, stat=True):
        """写入一个索引项。stage=0 表示正常项，1/2/3 表示合并冲突的三个阶段。"""
        self.remove_path(path)
        entry = {
            "path": path,
            "mode": mode,
            "sha": digest,
            "size": size,
            "ctime": 0,
            "ctime_ns": 0,
            "mtime": 0,
            "mtime_ns": 0,
            "dev": 0,
            "ino": 0,
            "uid": 0,
            "gid": 0,
            "stage": stage,
        }
        if not stat:
            self.entries.append(entry)
            return
        st = self._stat(path)
        if st:
            entry.update(
                {
                    "ctime": int(st.st_ctime),
                    "ctime_ns": int(st.st_ctime_ns % 1e9),
                    "mtime": int(st.st_mtime),
                    "mtime_ns": int(st.st_mtime_ns % 1e9),
                    "dev": st.st_dev,
                    "ino": st.st_ino,
                    "uid": st.st_uid,
                    "gid": st.st_gid,
                    "size": st.st_size,
                }
            )
        self.entries.append(entry)

    def _stat(self, path):
        full = path if self.root is None else os.path.join(self.root, path)
        try:
            return os.lstat(full)
        except OSError:
            return None

    def remove_path(self, path):
        self.entries = [e for e in self.entries if e["path"] != path]

    def put_stage(self, path, mode, digest, stage):
        """只替换同一 (path, stage) 的项，不碰同 path 的其他阶段 —— 合并冲突要用。"""
        self.entries = [
            e for e in self.entries if not (e["path"] == path and e.get("stage", 0) == stage)
        ]
        self.entries.append(
            {
                "path": path,
                "mode": mode,
                "sha": digest,
                "size": 0,
                "ctime": 0,
                "ctime_ns": 0,
                "mtime": 0,
                "mtime_ns": 0,
                "dev": 0,
                "ino": 0,
                "uid": 0,
                "gid": 0,
                "stage": stage,
            }
        )


# ----------------------------------------------------------------------------
# 仓库
# ----------------------------------------------------------------------------


class Repo:
    def __init__(self, path):
        self.worktree, self.gitdir = self._discover(path)
        self.odb = ObjectDB(self.gitdir)
        self.index = Index(os.path.join(self.gitdir, "index"), root=self.worktree).load()
        self._config = None

    @staticmethod
    def _discover(start):
        cur = os.path.abspath(start)
        while True:
            dotgit = os.path.join(cur, ".git")
            if os.path.isdir(dotgit):
                return cur, dotgit
            if os.path.isdir(os.path.join(cur, "objects")) and os.path.exists(
                os.path.join(cur, "HEAD")
            ):
                return cur, cur  # bare
            parent = os.path.dirname(cur)
            if parent == cur:
                die("not a git repository (or any of the parent directories): .git")
            cur = parent

    # ---------- 配置 ----------
    @property
    def config(self):
        if self._config is None:
            data = {}
            for path in (
                os.path.expanduser("~/.gitconfig"),
                os.path.join(self.gitdir, "config"),
            ):
                if os.path.exists(path):
                    data.update(parse_config(path))
            self._config = data
        return self._config

    def identity(self, role="author"):
        env_name = os.environ.get(f"GIT_{role.upper()}_NAME")
        env_mail = os.environ.get(f"GIT_{role.upper()}_EMAIL")
        name = env_name or self.config.get("user.name") or "minigit"
        email = env_mail or self.config.get("user.email") or "minigit@localhost"
        return name, email

    # ---------- 引用 ----------
    def read_ref_raw(self, name):
        p = os.path.join(self.gitdir, name)
        if os.path.isfile(p):
            with open(p, encoding="utf-8", errors="surrogateescape") as fh:
                return fh.read().strip()
        return None

    def packed_refs(self):
        out = {}
        p = os.path.join(self.gitdir, "packed-refs")
        if os.path.isfile(p):
            for line in open(p, encoding="utf-8", errors="surrogateescape"):
                line = line.strip()
                if not line or line.startswith(("#", "^")):
                    continue
                parts = line.split(" ", 1)
                if len(parts) == 2:
                    out[parts[1]] = parts[0]
        return out

    def resolve_ref(self, name, depth=0):
        if depth > 10:
            return None
        raw = self.read_ref_raw(name)
        if raw is None:
            packed = self.packed_refs()
            if name.startswith("refs/"):
                return packed.get(name)
            if name == "HEAD":
                return None
            return packed.get(name)
        if raw.startswith("ref: "):
            return self.resolve_ref(raw[5:], depth + 1)
        if re.match(r"^[0-9a-f]{40}$", raw):
            return raw
        return None

    def head_branch(self):
        raw = self.read_ref_raw("HEAD")
        if raw and raw.startswith("ref: "):
            return raw[5:]
        return None

    def head_sha(self):
        return self.resolve_ref("HEAD")

    def write_ref(self, name, digest):
        p = os.path.join(self.gitdir, name)
        os.makedirs(os.path.dirname(p), exist_ok=True)
        with open(p, "w", encoding="utf-8") as fh:
            fh.write(digest + "\n")

    def set_head(self, target, detach=False):
        p = os.path.join(self.gitdir, "HEAD")
        with open(p, "w", encoding="utf-8") as fh:
            fh.write((target if detach else "ref: " + target) + "\n")

    def refs_list(self, prefix="refs/heads"):
        out = set()
        base = os.path.join(self.gitdir, prefix)
        for root, _dirs, files in os.walk(base):
            for f in files:
                full = os.path.join(root, f)
                out.add(os.path.relpath(full, self.gitdir).replace(os.sep, "/"))
        for name in self.packed_refs():
            if name.startswith(prefix + "/"):
                out.add(name)
        return sorted(out)

    # ---------- rev 解析 ----------
    def resolve_rev(self, rev):
        if rev in (None, "", "HEAD"):
            s = self.head_sha()
            if not s:
                die("HEAD does not point to a commit")
            return s
        m = re.match(r"^(.*?)((?:[~^]\d*)*)$", rev)
        base, suffix = m.group(1), m.group(2)
        sha = self._resolve_base(base or "HEAD")
        for tok in re.findall(r"[~^]\d*", suffix):
            if tok[0] == "~":
                n = int(tok[1:] or 1)
                for _ in range(n):
                    c = self.odb.read_commit(sha)
                    if not c["parents"]:
                        die(f"no parent for {rev}")
                    sha = c["parents"][0]
            else:
                n = int(tok[1:] or 1)
                c = self.odb.read_commit(sha)
                if n == 0:
                    continue
                if len(c["parents"]) < n:
                    die("no such parent %d for %s" % (n, rev))
                sha = c["parents"][n - 1]
        return sha

    def _resolve_base(self, base):
        for cand in (
            base,
            "refs/heads/" + base,
            "refs/tags/" + base,
            "refs/remotes/" + base,
        ):
            got = self.resolve_ref(cand) if True else None
            if got:
                return got
        if re.match(r"^[0-9a-f]{4,40}$", base):
            return self.odb._expand(base) if len(base) < 40 else base
        die(f"ambiguous argument '{base}': unknown revision")


def parse_config(path):
    """只解析 Git 配置里够用的部分：[section] key = value。"""
    data = {}
    section = ""
    for line in open(path, encoding="utf-8", errors="replace"):
        line = line.strip()
        if not line or line[0] in "#;":
            continue
        if line.startswith("[") and line.endswith("]"):
            section = line[1:-1].strip().strip('"')
            continue
        if "=" in line:
            k, v = line.split("=", 1)
            v = v.strip().strip('"')
            data[(f"{section}.{k.strip()}").lower()] = v
    return data


# ----------------------------------------------------------------------------
# 工作区 / 索引 同步
# ----------------------------------------------------------------------------


def file_mode(path):
    st = os.lstat(path)
    if stat.S_ISLNK(st.st_mode):
        return 0o120000
    if st.st_mode & 0o111:
        return 0o100755
    return 0o100644


def hash_file(path):
    st = os.lstat(path)
    if stat.S_ISLNK(st.st_mode):
        data = s2b(os.readlink(path))
    else:
        with open(path, "rb") as fh:
            data = fh.read()
    return data, st


def gitignore_untracked(repo):
    """极简 ignore 处理：只认 .gitignore 里的普通路径/目录/*.ext 规则。"""
    patterns = []
    for root, _dirs, files in os.walk(repo.worktree):
        if ".git" in root.split(os.sep):
            continue
        if ".gitignore" in files:
            for line in open(os.path.join(root, ".gitignore"), encoding="utf-8", errors="replace"):
                line = line.strip()
                if line and not line.startswith("#") and not line.startswith("!"):
                    patterns.append((root, line))
    return patterns


def ignored(path, repo):
    rel = os.path.relpath(path, repo.worktree).replace(os.sep, "/")
    for root, pat in gitignore_untracked(repo):
        base = os.path.relpath(root, repo.worktree).replace(os.sep, "/")
        base = "" if base == "." else base + "/"
        if not rel.startswith(base):
            continue
        sub = rel[len(base) :]
        p = pat.rstrip("/")
        if p.startswith("*."):
            if sub.endswith(p[1:]) or sub.split("/")[-1].endswith(p[1:]):
                return True
        elif "/" not in p:
            if sub == p or sub.startswith(p + "/"):
                return True
        elif sub == p or sub.startswith(p + "/"):
            return True
    return False


def walk_worktree(repo):
    out = []
    for root, dirs, files in os.walk(repo.worktree):
        dirs[:] = [
            d for d in dirs if d != ".git" and not os.path.exists(os.path.join(root, d, ".git"))
        ]
        for f in files:
            if f == ".git":
                continue
            p = os.path.join(root, f)
            out.append(os.path.relpath(p, repo.worktree).replace(os.sep, "/"))
    return sorted(out)


# ----------------------------------------------------------------------------
# tree 写出
# ----------------------------------------------------------------------------


def build_tree(odb, entries):
    """entries: {path: (mode_str, sha)} → 递归写出 tree 对象，返回根 tree sha。"""
    root = {}
    for path, (mode, sha) in entries.items():
        parts = path.split("/")
        node = root
        for part in parts[:-1]:
            node = node.setdefault(part + "/", {})
        node[parts[-1]] = (mode, sha)

    def write_node(node):
        items = []
        for name, val in node.items():
            if name.endswith("/") and isinstance(val, dict):
                items.append(("40000", name[:-1], write_node(val), True))
            else:
                mode, sha = val
                items.append((mode, name, sha, False))
        # git 的排序：目录按 "名字/" 参与比较
        items.sort(key=lambda it: s2b(it[1] + ("/" if it[3] else "")))
        data = b""
        for mode, name, sha, _is_dir in items:
            data += s2b(mode) + b" " + s2b(name) + b"\x00" + bytes.fromhex(sha)
        return odb.write("tree", data)

    return write_node(root)


def index_entries_as_tree(index):
    return {
        e["path"]: (index_mode_str(e["mode"]), e["sha"])
        for e in index.entries
        if e.get("stage", 0) == 0
    }


# ----------------------------------------------------------------------------
# 差异
# ----------------------------------------------------------------------------


def blob_text(odb, sha):
    _typ, data = odb.read(sha)
    return data


def is_binary(data):
    return b"\x00" in data[:8000]


def _payload_bytes(payload, odb):
    """payload 两种形态：("odb", sha) 或 ("raw", bytes)。"""
    if payload is None:
        return None, None
    kind, val = payload
    if kind == "raw":
        return val, sha1(s2b("blob %d" % len(val)) + b"\x00" + val)
    data = odb.read(val)[1]
    return data, val


def unified_diff(path, old, new, old_mode, new_mode, odb):
    a_name = "a/" + path
    b_name = "b/" + path
    head = [f"diff --git {a_name} {b_name}"]
    if old_mode is None:
        head.append(f"new file mode {new_mode}")
    elif new_mode is None:
        head.append(f"deleted file mode {old_mode}")
    elif old_mode != new_mode:
        head.append(f"old mode {old_mode}")
        head.append(f"new mode {new_mode}")
    old_bytes, old_sha = _payload_bytes(old, odb)
    new_bytes, new_sha = _payload_bytes(new, odb)
    if old_bytes is None:
        old_bytes = b""
    if new_bytes is None:
        new_bytes = b""
    if is_binary(old_bytes) or is_binary(new_bytes):
        head.append(f"Binary files {a_name} and {b_name} differ")
        return "\n".join(head) + "\n"
    idx_line = "index {}..{}".format((old_sha or "0" * 40)[:7], (new_sha or "0" * 40)[:7])
    # git 只在两侧都存在且模式没变时，才在 index 行尾追加模式；新增/删除/改模式都不带
    if old_mode is not None and new_mode is not None and old_mode == new_mode:
        idx_line += " " + new_mode
    head.append(idx_line)
    head.append("--- %s" % (a_name if old is not None else "/dev/null"))
    head.append("+++ %s" % (b_name if new is not None else "/dev/null"))
    old_lines = old_bytes.decode("utf-8", "surrogateescape").splitlines(keepends=True)
    new_lines = new_bytes.decode("utf-8", "surrogateescape").splitlines(keepends=True)
    body = list(difflib.unified_diff(old_lines, new_lines, n=3, lineterm="\n"))
    if body:
        start = 0
        for i, line in enumerate(body):
            if line.startswith("@@"):
                start = i
                break
        body = body[start:]
    text = "\n".join(head) + "\n" + "".join(body)
    if not text.endswith("\n"):
        text += "\n"
    return text


def _payload_sha(payload, odb):
    """把任意载荷（odb 引用 / 工作区原始字节）归一成 blob id，用于「内容是否相同」的判定。"""
    if payload is None:
        return None
    kind, val = payload
    if kind == "odb":
        return val
    return sha1(b"blob %d\x00" % len(val) + val)


def _align(parent, result):
    """把 result 的每一行对齐到 parent：返回 (result 行 -> parent 行号 的对应表, 删除事件)。"""
    sm = difflib.SequenceMatcher(None, parent, result, autojunk=False)
    res_map = [None] * len(result)
    dels = []
    for tag, i1, i2, j1, j2 in sm.get_opcodes():
        if tag == "equal":
            for k in range(j2 - j1):
                res_map[j1 + k] = i1 + k
        elif tag in ("replace", "delete") and i2 > i1:
            dels.append((j1, [(i1 + k, parent[i1 + k]) for k in range(i2 - i1)]))
    return res_map, dels


def _hunk_range(numbers):
    """某侧参与本段的行号序列 -> (起始行, 行数)，0 行时按 unified diff 规则起始取上一行。"""
    if not numbers:
        return 0, 0
    return numbers[0] + 1, len(numbers)


def combined_diff(path, ours_bytes, theirs_bytes, result_bytes, ours_sha, theirs_sha):
    """冲突期间的组合差异（git diff 的 diff --cc）：两个父版本 + 双列前缀 + @@@ 段头。

    列序是 (ours, theirs)：' ' 该行在此父版本里存在，'+' 只存在于结果里，
    '-' 只存在于此父版本里（相对结果被删掉）。
    """

    def dec(b):
        return b.decode("utf-8", "surrogateescape").splitlines(True)

    parents = [dec(ours_bytes), dec(theirs_bytes)]
    result = dec(result_bytes)

    maps, del_events = [], []
    for plines in parents:
        m, d = _align(plines, result)
        maps.append(m)
        del_events.append(d)

    pending = {}  # 锚点（结果行号）-> 待插入的删除行
    merged = {}  # (锚点, 文本) -> 已建的删除行，用来把两侧的同名删除合成一行

    for pi, events in enumerate(del_events):
        for pos, items in events:
            for pidx, text in items:
                key = (pos, text)
                if key in merged:
                    row = merged[key]
                    row["cols"][pi] = "-"
                    row["pidx"][pi] = pidx
                    continue
                cols = [" ", " "]
                cols[pi] = "-"
                pidx_list = [None, None]
                pidx_list[pi] = pidx
                row = {"pos": None, "cols": cols, "pidx": pidx_list, "text": text}
                merged[key] = row
                pending.setdefault(pos, []).append(row)

    rows = []
    for pos in range(len(result) + 1):
        rows.extend(pending.get(pos, []))
        if pos < len(result):
            cols = [" ", " "]
            pidx_list = [None, None]
            for pi in range(2):
                if maps[pi][pos] is None:
                    cols[pi] = "+"
                else:
                    pidx_list[pi] = maps[pi][pos]
            rows.append({"pos": pos, "cols": cols, "pidx": pidx_list, "text": result[pos]})

    # --cc 是「稠密」组合差异：只有同时偏离两个父版本的行才算核心，
    # 只偏离一侧的段落留给逐父 diff 展示，这里连上下文一起省掉
    dense = [sum(1 for c in r["cols"] if c != " ") >= 2 for r in rows]
    if not any(dense):
        return ""
    keep = [False] * len(rows)
    for i, c in enumerate(dense):
        if not c:
            continue
        keep[i] = True
        n = 0
        j = i - 1
        while j >= 0 and n < 3:
            keep[j] = True
            if rows[j]["cols"] == [" ", " "]:
                n += 1
            j -= 1
        n = 0
        j = i + 1
        while j < len(rows) and n < 3:
            keep[j] = True
            if rows[j]["cols"] == [" ", " "]:
                n += 1
            j += 1

    out = [
        f"diff --cc {path}\n",
        f"index {ours_sha[:7]},{theirs_sha[:7]}..0000000\n",
        f"--- a/{path}\n",
        f"+++ b/{path}\n",
    ]
    i = 0
    while i < len(rows):
        if not keep[i]:
            i += 1
            continue
        j = i
        while j < len(rows) and keep[j]:
            j += 1
        block = rows[i:j]
        res_lines = [r["pos"] for r in block if r["pos"] is not None]
        p1 = [r["pidx"][0] for r in block if r["pidx"][0] is not None]
        p2 = [r["pidx"][1] for r in block if r["pidx"][1] is not None]
        r1, c1 = _hunk_range(p1)
        r2, c2 = _hunk_range(p2)
        r3, c3 = _hunk_range(res_lines)
        out.append("@@@ -%d,%d -%d,%d +%d,%d @@@\n" % (r1, c1, r2, c2, r3, c3))
        for r in block:
            out.append(r["cols"][0] + r["cols"][1] + r["text"])
        i = j
    return "".join(out)


def diff_maps(odb, left, right):
    """left/right: {path: (mode, payload)}；payload 见 _payload_bytes。

    判「变没变」只认内容 id（与 git 刷新索引后的口径一致）：stat 变化但字节相同的文件
    不计为差异，否则会输出只有头、没有 hunk 的空 diff 段。
    """
    out = []
    for path in sorted(set(left) | set(right)):
        lm = left.get(path)
        rm = right.get(path)
        if lm and rm and lm[0] == rm[0] and _payload_sha(lm[1], odb) == _payload_sha(rm[1], odb):
            continue
        out.append(
            unified_diff(
                path,
                lm[1] if lm else None,
                rm[1] if rm else None,
                lm[0] if lm else None,
                rm[0] if rm else None,
                odb,
            )
        )
    return "".join(out)


def worktree_map(repo, only=None):
    """工作区里「已被跟踪」或「全部文件」的快照：{path: (mode, sha)}，sha 为实时计算。"""
    out = {}
    for path in walk_worktree(repo):
        if only is not None and path not in only:
            continue
        full = os.path.join(repo.worktree, path)
        data, _st = hash_file(full)
        out[path] = (
            index_mode_str(file_mode(full)),
            sha1(s2b("blob %d" % len(data)) + b"\x00" + data),
        )
    return out


# ----------------------------------------------------------------------------
# 三方合并（行级，diff3 语义）
# ----------------------------------------------------------------------------


def _changes(base, other):
    sm = difflib.SequenceMatcher(None, base, other, autojunk=False)
    out = []
    for tag, i1, i2, j1, j2 in sm.get_opcodes():
        if tag != "equal":
            out.append((i1, i2, other[j1:j2]))
    return out


def _apply(base, start, end, changes):
    out = []
    pos = start
    for s, e, repl in sorted(changes):
        if s > pos:
            out.extend(base[pos:s])
        out.extend(repl)
        pos = max(pos, e)
    if pos < end:
        out.extend(base[pos:end])
    return out


def merge3(base_lines, ours_lines, theirs_lines, ours_label="HEAD", theirs_label="MERGE_HEAD"):
    """返回 (merged_lines, conflict_count)。"""
    ca = _changes(base_lines, ours_lines)
    cb = _changes(base_lines, theirs_lines)
    out = []
    conflicts = 0
    ia = ib = 0
    pos = 0
    n = len(base_lines)
    while ia < len(ca) or ib < len(cb):
        if ib >= len(cb) or (ia < len(ca) and ca[ia][0] <= cb[ib][0]):
            start, end = ca[ia][0], ca[ia][1]
        else:
            start, end = cb[ib][0], cb[ib][1]
        if start > pos:
            out.extend(base_lines[pos:start])
        pos = max(pos, start)

        group_a, group_b = [], []
        cur_end = end
        while True:
            grew = False
            while ia < len(ca) and ca[ia][0] <= cur_end:
                s, e, repl = ca[ia]
                group_a.append((s, e, repl))
                cur_end = max(cur_end, e)
                ia += 1
                grew = True
            while ib < len(cb) and cb[ib][0] <= cur_end:
                s, e, repl = cb[ib]
                group_b.append((s, e, repl))
                cur_end = max(cur_end, e)
                ib += 1
                grew = True
            if not grew:
                break

        a_text = (
            _apply(base_lines, start, cur_end, group_a) if group_a else base_lines[start:cur_end]
        )
        b_text = (
            _apply(base_lines, start, cur_end, group_b) if group_b else base_lines[start:cur_end]
        )

        if not group_b or a_text == b_text:
            out.extend(a_text)
        elif not group_a:
            out.extend(b_text)
        else:
            conflicts += 1
            out.append(f"<<<<<<< {ours_label}\n")
            out.extend(a_text)
            if a_text and not a_text[-1].endswith("\n"):
                out.append("\n")
            out.append("=======\n")
            out.extend(b_text)
            if b_text and not b_text[-1].endswith("\n"):
                out.append("\n")
            out.append(f">>>>>>> {theirs_label}\n")
        pos = cur_end
    if pos < n:
        out.extend(base_lines[pos:])
    return out, conflicts


# ----------------------------------------------------------------------------
# 命令实现
# ----------------------------------------------------------------------------


def cmd_init(args):
    path = "."
    branch = "main"
    i = 0
    while i < len(args):
        a = args[i]
        if a in ("-b", "--initial-branch"):
            branch = args[i + 1]
            i += 2
        elif a.startswith("-b"):
            branch = a[2:]
            i += 1
        elif a == "--bare":
            i += 1
        else:
            path = a
            i += 1
    gitdir = os.path.join(path, ".git")
    if os.path.exists(os.path.join(gitdir, "HEAD")):
        warn(f"Reinitialized existing Git repository in {os.path.abspath(gitdir)}")
    os.makedirs(os.path.join(gitdir, "objects"), exist_ok=True)
    os.makedirs(os.path.join(gitdir, "refs", "heads"), exist_ok=True)
    os.makedirs(os.path.join(gitdir, "refs", "tags"), exist_ok=True)
    with open(os.path.join(gitdir, "HEAD"), "w") as fh:
        fh.write(f"ref: refs/heads/{branch}\n")
    with open(os.path.join(gitdir, "config"), "w") as fh:
        fh.write(
            "[core]\n\trepositoryformatversion = 0\n\tfilemode = true\n"
            "\tbare = false\n\tlogallrefupdates = true\n"
        )
    with open(os.path.join(gitdir, "description"), "w") as fh:
        fh.write("minigit repository\n")
    print(f"Initialized empty Git repository in {os.path.abspath(gitdir)}/")
    return 0


def cmd_hash_object(args, repo=None):
    write = False
    typ = "blob"
    use_stdin = False
    files = []
    for a in args:
        if a == "-w":
            write = True
        elif a in ("-t",) and typ:
            typ = None
        elif typ is None:
            typ = a
        elif a == "--stdin":
            use_stdin = True
        else:
            files.append(a)
    typ = typ or "blob"
    if use_stdin or not files:
        data = sys.stdin.buffer.read()
        payload = s2b("%s %d" % (typ, len(data))) + b"\x00" + data
        digest = sha1(payload)
        if write:
            if not repo:
                die("not a git repository")
            digest = repo.odb.write(typ, data)
        print(digest)
        return 0
    for f in files:
        data = open(f, "rb").read()
        payload = s2b("%s %d" % (typ, len(data))) + b"\x00" + data
        digest = sha1(payload)
        if write:
            if not repo:
                die("not a git repository")
            digest = repo.odb.write(typ, data)
        print(digest)
    return 0


def cmd_cat_file(args, repo):
    if not args:
        die("usage: cat-file (-t|-s|-p) <object>")
    opt = args[0]
    rev = args[1] if len(args) > 1 else None
    if not rev:
        die("usage: cat-file (-t|-s|-p) <object>")
    sha = repo.resolve_rev(rev)
    typ, data = repo.odb.read(sha)
    if opt == "-t":
        print(typ)
    elif opt == "-s":
        print(len(data))
    elif opt == "-p":
        if typ == "tree":
            for mode, name, child in parse_tree(data):
                print(
                    "%06s %s %s\t%s"
                    % (mode, "tree" if mode.startswith("4") else "blob", child, name)
                )
        else:
            sys.stdout.flush()
            sys.stdout.buffer.write(data)
    else:
        die(f"unknown cat-file option {opt}")
    return 0


def cmd_ls_tree(args, repo):
    recursive = "-r" in args
    long_fmt = "-l" in args
    revs = [a for a in args if not a.startswith("-")]
    rev = revs[0] if revs else "HEAD"
    sha = repo.resolve_rev(rev)
    typ = repo.odb.read_type(sha)
    if typ == "commit":
        sha = repo.odb.read_commit(sha)["tree"]
    entries = (
        repo.odb.flatten_tree(sha)
        if recursive
        else {
            (name if not mode.startswith("4") else name + "/"): (mode, child)
            for mode, name, child in repo.odb.read_tree(sha)
        }
    )
    for path in sorted(entries):
        mode, child = entries[path]
        kind = "tree" if mode.startswith("4") else "blob"
        if long_fmt:
            size = len(repo.odb.read(child)[1]) if kind == "blob" else 0
            print("%06s %s %s %7d\t%s" % (mode, kind, child, size, path))
        else:
            print("%06s %s %s\t%s" % (mode, kind, child, path))
    return 0


def cmd_write_tree(args, repo):
    sha = build_tree(repo.odb, index_entries_as_tree(repo.index))
    print(sha)
    return 0


def _new_commit(repo, tree, parents, message, author=None, committer=None):
    name, email = repo.identity("author")
    author = author or Person(name, email, now_ts(), tz_offset())
    cname, cemail = repo.identity("committer")
    committer = committer or Person(cname, cemail, author.ts, author.tz)
    lines = [f"tree {tree}"]
    for p in parents:
        lines.append(f"parent {p}")
    lines.append(f"author {author}")
    lines.append(f"committer {committer}")
    body = ("\n".join(lines) + "\n\n" + message.rstrip("\n") + "\n").encode(
        "utf-8", "surrogateescape"
    )
    return repo.odb.write("commit", body)


def cmd_commit_tree(args, repo):
    tree = None
    parents = []
    message = ""
    i = 0
    while i < len(args):
        a = args[i]
        if a == "-p":
            parents.append(repo.resolve_rev(args[i + 1]))
            i += 2
        elif a == "-m":
            message = args[i + 1]
            i += 2
        elif a.startswith("-m"):
            message = a[2:]
            i += 1
        elif tree is None:
            tree = repo.resolve_rev(a)
            if repo.odb.read_type(tree) == "commit":
                tree = repo.odb.read_commit(tree)["tree"]
            i += 1
        else:
            i += 1
    if tree is None:
        die("usage: commit-tree <tree> [-p <parent>] -m <message>")
    print(_new_commit(repo, tree, parents, message))
    return 0


def cmd_update_ref(args, repo):
    if len(args) < 2:
        die("usage: update-ref <ref> <newvalue> [<oldvalue>]")
    ref, new = args[0], repo.resolve_rev(args[1])
    if len(args) > 2:
        old = repo.resolve_ref(ref)
        expect = repo.resolve_rev(args[2]) if args[2] != "0" * 40 else None
        if old != expect:
            die(f"cannot lock ref '{ref}': is at {old} but expected {expect}")
    repo.write_ref(ref, new)
    return 0


def _stage_file(repo, rel):
    full = os.path.join(repo.worktree, rel)
    if not os.path.lexists(full):
        repo.index.remove_path(rel)
        return
    data, _st = hash_file(full)
    digest = repo.odb.write("blob", data)
    repo.index.add_path(rel, file_mode(full), digest)


def cmd_add(args, repo):
    all_flag = "-A" in args or "--all" in args
    targets = [a for a in args if not a.startswith("-")]
    if all_flag or not targets:
        for rel in walk_worktree(repo):
            if not ignored(os.path.join(repo.worktree, rel), repo):
                _stage_file(repo, rel)
        # 已删除的跟踪文件
        for e in list(repo.index.entries):
            if not os.path.lexists(os.path.join(repo.worktree, e["path"])):
                repo.index.remove_path(e["path"])
    else:
        add_all_deleted = "-A" in args
        for t in targets:
            full = os.path.abspath(t)
            if os.path.isdir(full):
                for root, dirs, files in os.walk(full):
                    dirs[:] = [d for d in dirs if d != ".git"]
                    for f in files:
                        p = os.path.join(root, f)
                        rel = os.path.relpath(p, repo.worktree).replace(os.sep, "/")
                        if not ignored(p, repo):
                            _stage_file(repo, rel)
            elif os.path.lexists(full):
                rel = os.path.relpath(full, repo.worktree).replace(os.sep, "/")
                if rel.startswith(".."):
                    die(f"{t} is outside repository")
                _stage_file(repo, rel)
            else:
                rel = os.path.relpath(full, repo.worktree).replace(os.sep, "/")
                if add_all_deleted or rel in repo.index.by_path():
                    repo.index.remove_path(rel)
                else:
                    die(f"pathspec '{t}' did not match any files")
    repo.index.save()
    return 0


def _head_map(repo):
    sha = repo.head_sha()
    if not sha:
        return {}
    return repo.odb.tree_of_commit(sha)


def _worktree_sha(repo, rel):
    full = os.path.join(repo.worktree, rel)
    if not os.path.lexists(full):
        return None, None
    data, _st = hash_file(full)
    return index_mode_str(file_mode(full)), sha1(s2b("blob %d" % len(data)) + b"\x00" + data)


def unmerged_codes(index):
    """把索引里的非 0 阶段项汇总成 git 的未解决冲突码（UU / AA / UD / DU / AU / UA）。"""
    stages = {}
    for e in index.entries:
        st = e.get("stage", 0)
        if st:
            stages.setdefault(e["path"], set()).add(st)
    out = []
    for path in sorted(stages):
        have = stages[path]
        if have == {1, 2, 3}:
            code = "UU"  # 双方都改
        elif have == {2, 3}:
            code = "AA"  # 双方都新增
        elif have == {1, 2}:
            code = "UD"  # 我们改、他们删
        elif have == {1, 3}:
            code = "DU"  # 我们删、他们改
        else:
            code = "UU"
        out.append((path, code))
    return out


def cmd_status(args, repo):
    porcelain = "--porcelain" in args or "-s" in args
    short = "--short" in args
    head = _head_map(repo)
    idx = repo.index.by_path()
    unmerged = unmerged_codes(repo.index)
    unmerged_paths = {p for p, _c in unmerged}
    staged, unstaged = [], []
    for path in sorted(set(head) | set(idx)):
        if path in unmerged_paths:
            continue
        h = head.get(path)
        e = idx.get(path)
        if h and not e:
            staged.append(("D", path))
        elif e and not h:
            staged.append(("A", path))
        elif h and e and (h[1] != e["sha"] or h[0] != index_mode_str(e["mode"])):
            staged.append(("M", path))
    for path, e in sorted(idx.items()):
        if path in unmerged_paths:
            continue
        mode, digest = _worktree_sha(repo, path)
        if digest is None:
            unstaged.append(("D", path))
        elif digest != e["sha"] or mode != index_mode_str(e["mode"]):
            unstaged.append(("M", path))
    untracked = []
    for rel in walk_worktree(repo):
        if rel in idx or rel in head:
            continue
        if ignored(os.path.join(repo.worktree, rel), repo):
            continue
        untracked.append(rel)

    if porcelain or short:
        for path, code in unmerged:
            print(f"{code} {path}")
        for code, path in staged:
            print(f"{code}  {path}")
        for code, path in unstaged:
            print(f" {code} {path}")
        for path in untracked:
            print(f"?? {path}")
        return 0

    branch = repo.head_branch()
    if branch:
        print("On branch {}".format(branch.replace("refs/heads/", "")))
    else:
        print("HEAD detached at {}".format((repo.head_sha() or "")[:7]))
    if not repo.head_sha():
        print("\nNo commits yet")
    if unmerged:
        print("\nUnmerged paths:")
        print('  (use "git add <file>..." to mark resolution)')
        for path, code in unmerged:
            label = {
                "UU": "both modified",
                "AA": "both added",
                "UD": "deleted by them",
                "DU": "deleted by us",
            }.get(code, "both modified")
            print(f"\t{label}:\t{path}")
    if staged:
        print("\nChanges to be committed:")
        for code, path in staged:
            print(
                "\t{}:   {}".format({"A": "new file", "M": "modified", "D": "deleted"}[code], path)
            )
    if unstaged:
        print("\nChanges not staged for commit:")
        for code, path in unstaged:
            print("\t{}:   {}".format({"M": "modified", "D": "deleted"}[code], path))
    if untracked:
        print("\nUntracked files:")
        for path in untracked:
            print(f"\t{path}")
    if not (staged or unstaged or untracked or unmerged):
        print("nothing to commit, working tree clean")
    return 0


def cmd_commit(args, repo):
    message = None
    allow_empty = "--allow-empty" in args
    amend = "--amend" in args
    i = 0
    while i < len(args):
        a = args[i]
        if a in ("-m", "--message"):
            message = args[i + 1]
            i += 2
        elif a.startswith("-m"):
            message = a[2:]
            i += 1
        elif a in ("-a", "-am"):
            cmd_add(["-A"], repo)
            i += 1
        else:
            i += 1
    if message is None:
        die('no commit message provided (use -m "...")')
    pend = unmerged_codes(repo.index)
    if pend:
        die(
            "committing is not possible because you have unmerged files.\n"
            "fix them up in the work tree, and then use 'minigit add <file>'\n"
            "as appropriate to mark resolution and make a commit.\n\t{}".format(
                "\n\t".join(p for p, _c in pend)
            ),
            code=1,
        )

    tree = build_tree(repo.odb, index_entries_as_tree(repo.index))
    head = repo.head_sha()
    parents = [head] if head and not amend else []
    merge_head = os.path.join(repo.gitdir, "MERGE_HEAD")
    if os.path.exists(merge_head) and not amend:
        parents.append(open(merge_head).read().strip())
    if head and not amend and repo.odb.read_commit(head)["tree"] == tree and not allow_empty:
        print("nothing to commit, working tree clean")
        return 1
    if not head and not allow_empty and not index_entries_as_tree(repo.index):
        die('nothing to commit (create/copy files and use "git add" to track)')

    sha = _new_commit(repo, tree, parents, message)
    branch = repo.head_branch()
    if branch:
        repo.write_ref(branch, sha)
    else:
        repo.set_head(sha, detach=True)
    for extra in ("MERGE_HEAD", "MERGE_MSG"):
        p = os.path.join(repo.gitdir, extra)
        if os.path.exists(p):
            os.remove(p)
    subject = message.strip().splitlines()[0]
    root = not parents
    print(
        "[{}{} {}] {}".format(
            branch.replace("refs/heads/", "") if branch else "detached",
            " (root-commit)" if root else "",
            sha[:7],
            subject,
        )
    )
    return 0


def cmd_log(args, repo):
    oneline = "--oneline" in args
    graph = "--graph" in args
    limit = None
    revs = []
    i = 0
    while i < len(args):
        a = args[i]
        if a == "-n":
            limit = int(args[i + 1])
            i += 2
        elif re.match(r"^-n?\d+$", a):
            limit = int(a.replace("-n", "").lstrip("-"))
            i += 1
        elif a.startswith("-"):
            i += 1
        else:
            revs.append(a)
            i += 1
    start = repo.resolve_rev(revs[0] if revs else "HEAD")
    import heapq

    counter = 0
    seen = set()
    heap = []

    def push(sha):
        nonlocal counter
        if not sha or sha in seen:
            return
        seen.add(sha)
        info = repo.odb.read_commit(sha)
        who = Person.parse(info.get("committer", info.get("author", " < > 0 +0000")))
        counter += 1
        heapq.heappush(heap, (-who.ts, counter, sha))

    push(start)
    lanes = []
    printed = set()
    count = 0
    while heap:
        _ts, _order, sha = heapq.heappop(heap)
        info = repo.odb.read_commit(sha)
        prefix = ""
        if graph:
            if sha not in lanes:
                lanes.append(sha)
            idx = lanes.index(sha)
            cells = []
            for j in range(len(lanes)):
                if j == idx:
                    cells.append("*")
                elif lanes[j] or j < idx:
                    cells.append("|")
                else:
                    cells.append(" ")
            prefix = " ".join(cells) + " "
            parents = info["parents"]
            if parents:
                first = parents[0]
                if (first in printed and first not in lanes) or (
                    first in lanes and lanes.index(first) != idx
                ):
                    lanes[idx] = None  # 泳道汇入已画过的提交（git 里的 |/ 折叠）
                else:
                    lanes[idx] = first
                for extra in parents[1:]:
                    if extra in lanes or extra in printed:
                        continue
                    idx += 1
                    lanes.insert(idx, extra)
            else:
                lanes[idx] = None
            while lanes and lanes[-1] is None:
                lanes.pop()
        if oneline:
            subject = info["message"].strip().splitlines()[0] if info["message"].strip() else ""
            print("{}{} {}".format(prefix if graph else "", sha[:7], subject))
        else:
            print(f"commit {sha}")
            if len(info["parents"]) > 1:
                print("Merge: {}".format(" ".join(p[:7] for p in info["parents"])))
            a = Person.parse(info.get("author", " < > 0 +0000"))
            print(f"Author: {a.name} <{a.email}>")
            print(f"Date:   {git_date(a.ts, a.tz)}")
            print()
            for line in info["message"].rstrip("\n").split("\n"):
                print("    " + line)
            print()
        printed.add(sha)
        count += 1
        if limit and count >= limit:
            break
        for parent in info["parents"]:
            push(parent)
    return 0


def git_date(ts, tz):
    """git 的默认日期格式：Thu Jan 1 12:00:00 2026 +0800（日不补零）。"""
    sign = -1 if tz.startswith("-") else 1
    offset = sign * (int(tz[1:3]) * 3600 + int(tz[3:5]) * 60)
    lt = time.gmtime(ts + offset)
    return "%s %s %d %02d:%02d:%02d %d %s" % (
        time.strftime("%a", lt),
        time.strftime("%b", lt),
        lt.tm_mday,
        lt.tm_hour,
        lt.tm_min,
        lt.tm_sec,
        lt.tm_year,
        tz,
    )


def _commit_header(info, sha=None):
    a = Person.parse(info.get("author", " < > 0 +0000"))
    out = []
    if sha:
        out.append(f"commit {sha}")
        if len(info["parents"]) > 1:
            out.append("Merge: {}".format(" ".join(p[:7] for p in info["parents"])))
    out += [f"Author: {a.name} <{a.email}>", f"Date:   {git_date(a.ts, a.tz)}", ""]
    out += ["    " + ln for ln in info["message"].rstrip("\n").split("\n")]
    return "\n".join(out) + "\n"


def cmd_show(args, repo):
    revs = [a for a in args if not a.startswith("-")]
    sha = repo.resolve_rev(revs[0] if revs else "HEAD")
    info = repo.odb.read_commit(sha)
    sys.stdout.write(_commit_header(info, sha=sha) + "\n")
    if len(info["parents"]) > 1 and "-m" not in [a for a in args if a.startswith("-")]:
        return 0
    if info["parents"]:
        parent_tree = repo.odb.read_commit(info["parents"][0])["tree"]
        left = {p: (m, ("odb", h)) for p, (m, h) in repo.odb.flatten_tree(parent_tree).items()}
    else:  # 根提交：与空树比，空树不必真的存在于对象库里
        left = {}
    right = {p: (m, ("odb", h)) for p, (m, h) in repo.odb.flatten_tree(info["tree"]).items()}
    sys.stdout.write(diff_maps(repo.odb, left, right))
    return 0


def _diff_with_revs(repo, revs, paths, cached):
    """`diff <rev>` / `diff <rev1> <rev2>`：tree 对 tree，或 tree 对工作区。"""

    def tree_map(sha):
        return {
            p: (m, ("odb", h))
            for p, (m, h) in repo.odb.flatten_tree(repo.odb.read_commit(sha)["tree"]).items()
        }

    left = tree_map(revs[0])
    if len(revs) > 1:
        right = tree_map(revs[1])
    else:
        right = {}
        for path in list(left):
            full = os.path.join(repo.worktree, path)
            if os.path.lexists(full):
                data, _st = hash_file(full)
                right[path] = (index_mode_str(file_mode(full)), ("raw", data))
        for path in walk_worktree(repo):
            if path in left:
                continue
            if not any(path == x or path.startswith(x.rstrip("/") + "/") for x in paths) and paths:
                continue
            data, _st = hash_file(os.path.join(repo.worktree, path))
            right[path] = (
                index_mode_str(file_mode(os.path.join(repo.worktree, path))),
                ("raw", data),
            )
    if paths:

        def keep(p):
            return any(p == x or p.startswith(x.rstrip("/") + "/") for x in paths)

        left = {p: v for p, v in left.items() if keep(p)}
        right = {p: v for p, v in right.items() if keep(p)}
    sys.stdout.write(diff_maps(repo.odb, left, right))
    return 0


def cmd_diff(args, repo):
    cached = "--cached" in args or "--staged" in args
    raw = [a for a in args if not a.startswith("-")]
    # git 的规矩：能解析成版本的非选项参数当 commit 用，否则当路径过滤器
    revs, paths = [], []
    for a in raw:
        if not os.path.exists(os.path.join(repo.worktree, a)):
            try:
                sha = repo.resolve_rev(a)
            except SystemExit:
                sha = None
            if sha:
                revs.append(sha)
                continue
        paths.append(a)
    if revs:
        return _diff_with_revs(repo, revs, paths, cached)
    if cached:
        left = {p: (m, ("odb", h)) for p, (m, h) in _head_map(repo).items()}
        right = {
            e["path"]: (index_mode_str(e["mode"]), ("odb", e["sha"])) for e in repo.index.entries
        }
    else:
        # 未解决冲突的路径单独走「组合差异」，其余走常规 index↔工作区 差异
        stages = {}
        for e in repo.index.entries:
            if e.get("stage", 0):
                stages.setdefault(e["path"], {})[e["stage"]] = e["sha"]
        left = {
            e["path"]: (index_mode_str(e["mode"]), ("odb", e["sha"]))
            for e in repo.index.entries
            if not e.get("stage", 0)
        }
        right = {}
        for path in left:
            full = os.path.join(repo.worktree, path)
            if not os.path.lexists(full):
                continue
            data, _st = hash_file(full)
            right[path] = (index_mode_str(file_mode(full)), ("raw", data))
        for path in sorted(stages):
            if paths and not any(path == x or path.startswith(x.rstrip("/") + "/") for x in paths):
                continue
            full = os.path.join(repo.worktree, path)
            result = open(full, "rb").read() if os.path.lexists(full) else b""
            st = stages[path]
            sys.stdout.write(
                combined_diff(
                    path,
                    repo.odb.read(st[2])[1],
                    repo.odb.read(st[3])[1],
                    result,
                    st[2],
                    st[3],
                )
            )
    if paths:
        left = {
            p: v
            for p, v in left.items()
            if any(p == x or p.startswith(x.rstrip("/") + "/") for x in paths)
        }
        right = {
            p: v
            for p, v in right.items()
            if any(p == x or p.startswith(x.rstrip("/") + "/") for x in paths)
        }
    sys.stdout.write(diff_maps(repo.odb, left, right))
    return 0


def cmd_branch(args, repo):
    delete = "-d" in args or "-D" in args
    names = [a for a in args if not a.startswith("-")]
    current = repo.head_branch()
    if delete:
        if not names:
            die("branch name required")
        for name in names:
            ref = "refs/heads/" + name
            if not repo.resolve_ref(ref):
                die(f"branch '{name}' not found")
            if current == ref:
                die(f"cannot delete the branch '{name}' which is checked out")
            os.remove(os.path.join(repo.gitdir, ref)) if os.path.exists(
                os.path.join(repo.gitdir, ref)
            ) else None
            print(f"Deleted branch {name}")
        return 0
    if not names:
        for ref in repo.refs_list():
            name = ref.replace("refs/heads/", "")
            print(f"* {name}" if ref == current else f"  {name}")
        return 0
    name = names[0]
    start = names[1] if len(names) > 1 else "HEAD"
    sha = repo.resolve_rev(start)
    repo.write_ref("refs/heads/" + name, sha)
    return 0


def _checkout_tree(repo, tree_map, force=False):
    """把 tree 映射落到工作区与索引。"""
    idx = repo.index.by_path()
    if not force:
        for path, e in idx.items():
            mode, digest = _worktree_sha(repo, path)
            if digest != e["sha"] and path in tree_map and tree_map[path][1] != e["sha"]:
                die(
                    f"Your local changes to the following files would be overwritten by checkout:\n\t{path}"
                )
    # 删除 tree 里没有的文件
    for path in idx:
        if path not in tree_map:
            full = os.path.join(repo.worktree, path)
            if os.path.lexists(full):
                os.remove(full)
    repo.index.entries = []
    for path, (mode, digest) in sorted(tree_map.items()):
        full = os.path.join(repo.worktree, path)
        os.makedirs(os.path.dirname(full) or repo.worktree, exist_ok=True)
        _typ, data = repo.odb.read(digest)
        if mode == "120000":
            if os.path.lexists(full):
                os.remove(full)
            os.symlink(b2s(data), full)
        else:
            with open(full, "wb") as fh:
                fh.write(data)
            os.chmod(full, 0o755 if mode == "100755" else 0o644)
        repo.index.add_path(path, INDEX_MODES.get(mode, 0o100644), digest)
    repo.index.save()


def cmd_checkout(args, repo):
    create = False
    branch_name = None
    targets = []
    i = 0
    while i < len(args):
        a = args[i]
        if a in ("-b", "-B"):
            create = True
            branch_name = args[i + 1]
            i += 2
        elif a in ("-f", "--force"):
            i += 1
        else:
            targets.append(a)
            i += 1
    target = targets[0] if targets else None
    if create:
        sha = repo.resolve_rev(target or "HEAD")
        repo.write_ref("refs/heads/" + branch_name, sha)
        repo.set_head("refs/heads/" + branch_name)
        _checkout_tree(repo, repo.odb.tree_of_commit(sha), force=True)
        print(f"Switched to a new branch '{branch_name}'")
        return 0
    if target is None:
        die("checkout: branch or commit required")
    ref = "refs/heads/" + target
    if repo.resolve_ref(ref):
        sha = repo.resolve_ref(ref)
        repo.set_head(ref)
        _checkout_tree(repo, repo.odb.tree_of_commit(sha))
        print(f"Switched to branch '{target}'")
        return 0
    sha = repo.resolve_rev(target)
    repo.set_head(sha, detach=True)
    _checkout_tree(repo, repo.odb.tree_of_commit(sha))
    print(f"HEAD is now at {sha[:7]}")
    return 0


def cmd_merge(args, repo):
    names = [a for a in args if not a.startswith("-")]
    if not names:
        die("merge: branch required")
    other_name = names[0]
    other = repo.resolve_rev(other_name)
    ours = repo.head_sha()
    if not ours:
        die("cannot merge into an empty HEAD")
    if other == ours:
        print("Already up to date.")
        return 0
    base = merge_base(repo, ours, other)
    if base == other:  # other 已是 ours 的祖先，无事可做
        print("Already up to date.")
        return 0
    tree_other = repo.odb.tree_of_commit(other)
    if base == ours:  # fast-forward
        branch = repo.head_branch()
        _checkout_tree(repo, tree_other)
        if branch:
            repo.write_ref(branch, other)
        else:
            repo.set_head(other, detach=True)
        print("Fast-forward")
        return 0

    tree_base = repo.odb.tree_of_commit(base)
    tree_ours = repo.odb.tree_of_commit(ours)
    merged = {}
    conflicts = []
    conflicts_data = {}
    for path in sorted(set(tree_base) | set(tree_ours) | set(tree_other)):
        b = tree_base.get(path)
        o = tree_ours.get(path)
        t = tree_other.get(path)
        if o == t:
            if o:
                merged[path] = o
            continue
        if b == o:
            if t:
                merged[path] = t
            continue
        if b == t:
            if o:
                merged[path] = o
            continue
        # 双方都改了
        if not o or not t:
            conflicts.append(
                (
                    path,
                    "delete/modify",
                    (o or t)[0],
                    b[1] if b else None,
                    o[1] if o else None,
                    t[1] if t else None,
                )
            )
            merged[path] = o or t
            continue
        base_data = repo.odb.read(b[1])[1] if b else b""
        ours_data = repo.odb.read(o[1])[1]
        theirs_data = repo.odb.read(t[1])[1]
        if is_binary(base_data) or is_binary(ours_data) or is_binary(theirs_data):
            conflicts.append((path, "binary", o[0], b[1] if b else None, o[1], t[1]))
            merged[path] = o
            continue
        text, ccount = merge3(
            base_data.decode("utf-8", "surrogateescape").splitlines(True),
            ours_data.decode("utf-8", "surrogateescape").splitlines(True),
            theirs_data.decode("utf-8", "surrogateescape").splitlines(True),
            ours_label="HEAD",
            theirs_label=other_name,
        )
        if ccount:
            # 冲突文件只落到工作区，不往对象库里塞「带冲突标记」的 blob：
            # 真 git 也不这么做，否则解决冲突后那个 blob 会变成 fsck 眼里的 dangling object
            conflicts.append(
                (path, "%d conflict(s)" % ccount, o[0], b[1] if b else None, o[1], t[1])
            )
            conflicts_data[path] = "".join(text).encode("utf-8", "surrogateescape")
        else:
            merged[path] = (
                o[0],
                repo.odb.write("blob", "".join(text).encode("utf-8", "surrogateescape")),
            )

    _checkout_tree(repo, merged, force=True)
    if conflicts:
        for path, data in conflicts_data.items():
            full = os.path.join(repo.worktree, path)
            os.makedirs(os.path.dirname(full) or repo.worktree, exist_ok=True)
            with open(full, "wb") as fh:
                fh.write(data)
        with open(os.path.join(repo.gitdir, "MERGE_HEAD"), "w") as fh:
            fh.write(other + "\n")
        with open(os.path.join(repo.gitdir, "MERGE_MSG"), "w") as fh:
            fh.write(f"Merge branch '{other_name}'\n\n# Conflicts:\n")
            for path, why, *_rest in conflicts:
                fh.write(f"#\t{path} ({why})\n")
        # 索引里保留 1/2/3 三个阶段（base / ours / theirs），与 git 的 unmerged 表示一致；
        # git status 会在这些图上报 UU，ls-files -s 能看到三条同 path 不同 stage 的记录
        for path, _why, mode, base_sha, ours_sha, theirs_sha in conflicts:
            repo.index.remove_path(path)
            mode_int = INDEX_MODES.get(mode, 0o100644)
            if base_sha:
                repo.index.put_stage(path, mode_int, base_sha, 1)
            if ours_sha:
                repo.index.put_stage(path, mode_int, ours_sha, 2)
            if theirs_sha:
                repo.index.put_stage(path, mode_int, theirs_sha, 3)
        repo.index.save()
        for path, why, *_rest in conflicts:
            warn(f"CONFLICT ({why}): Merge conflict in {path}")
        warn("Automatic merge failed; fix conflicts and then commit the result.")
        return 1
    tree = build_tree(repo.odb, merged)
    sha = _new_commit(repo, tree, [ours, other], f"Merge branch '{other_name}'")
    branch = repo.head_branch()
    if branch:
        repo.write_ref(branch, sha)
    else:
        repo.set_head(sha, detach=True)
    print("Merge made by the 'recursive' strategy.")
    return 0


def merge_base(repo, a, b):
    """找共同祖先：从 b 做 BFS 记录全部祖先，再从 a 做 BFS，取距离和最小者。"""
    anc_b = {}
    q = [(b, 0)]
    while q:
        sha, d = q.pop(0)
        if sha in anc_b:
            continue
        anc_b[sha] = d
        for p in repo.odb.read_commit(sha)["parents"]:
            q.append((p, d + 1))
    q = [(a, 0)]
    seen = {}
    best = None
    while q:
        sha, d = q.pop(0)
        if sha in seen:
            continue
        seen[sha] = d
        if sha in anc_b:
            score = (d, anc_b[sha])
            if best is None or score < best[0]:
                best = (score, sha)
        for p in repo.odb.read_commit(sha)["parents"]:
            q.append((p, d + 1))
    return best[1] if best else None


def cmd_reset(args, repo):
    mode = "--mixed"
    targets = []
    for a in args:
        if a in ("--soft", "--mixed", "--hard"):
            mode = a
        elif not a.startswith("-"):
            targets.append(a)
    if not targets:
        die("reset: commit required")
    sha = repo.resolve_rev(targets[0])
    info = repo.odb.read_commit(sha)
    branch = repo.head_branch()
    if branch:
        repo.write_ref(branch, sha)
    else:
        repo.set_head(sha, detach=True)
    if mode == "--soft":
        print(f"HEAD is now at {sha[:7]}")
        return 0
    tree = repo.odb.flatten_tree(info["tree"])
    repo.index.entries = []
    for path, (fmode, digest) in sorted(tree.items()):
        repo.index.add_path(path, INDEX_MODES.get(fmode, 0o100644), digest)
    repo.index.save()
    if mode == "--hard":
        _checkout_tree(repo, tree, force=True)
    print(f"HEAD is now at {sha[:7]}")
    return 0


def cmd_rm(args, repo):
    cached = "--cached" in args
    targets = [a for a in args if not a.startswith("-")]
    if not targets:
        die("rm: paths required")
    for t in targets:
        rel = os.path.relpath(os.path.abspath(t), repo.worktree).replace(os.sep, "/")
        if rel not in repo.index.by_path():
            die(f"pathspec '{t}' did not match any files")
        repo.index.remove_path(rel)
        if not cached:
            full = os.path.join(repo.worktree, rel)
            if os.path.lexists(full):
                os.remove(full)
        print(f"rm '{rel}'")
    repo.index.save()
    return 0


def cmd_tag(args, repo):
    names = [a for a in args if not a.startswith("-")]
    if not names:
        for ref in repo.refs_list("refs/tags"):
            print(ref.replace("refs/tags/", ""))
        return 0
    name = names[0]
    sha = repo.resolve_rev(names[1] if len(names) > 1 else "HEAD")
    repo.write_ref("refs/tags/" + name, sha)
    return 0


def cmd_clone(args, repo=None):
    names = [a for a in args if not a.startswith("-")]
    if not names:
        die("clone: repository required")
    src = os.path.abspath(names[0])
    dst = names[1] if len(names) > 1 else os.path.basename(src.rstrip("/")).replace(".git", "")
    if not os.path.isdir(os.path.join(src, ".git")) and not os.path.isdir(
        os.path.join(src, "objects")
    ):
        die(f"repository '{src}' does not exist")
    src_repo = Repo(src)
    os.makedirs(dst, exist_ok=True)
    cmd_init(
        [
            dst,
            "-b",
            (src_repo.head_branch() or "refs/heads/main").replace("refs/heads/", ""),
        ]
    )
    repo = Repo(dst)
    # 对象：松散 + pack 全量拷贝（保证打包过的源仓库也能克隆）
    for sub in ("objects",):
        s = os.path.join(src_repo.gitdir, sub)
        d = os.path.join(repo.gitdir, sub)
        for root, _dirs, files in os.walk(s):
            rel = os.path.relpath(root, s)
            os.makedirs(os.path.join(d, rel), exist_ok=True) if rel != "." else None
            for f in files:
                shutil.copy2(os.path.join(root, f), os.path.join(d, rel, f))
    # 引用
    for ref in src_repo.refs_list("refs/heads"):
        sha = src_repo.resolve_ref(ref)
        repo.write_ref(ref, sha)
    for ref in src_repo.refs_list("refs/tags"):
        sha = src_repo.resolve_ref(ref)
        repo.write_ref(ref, sha)
    head = src_repo.head_sha()
    if head:
        repo.write_ref(repo.head_branch(), head)
        _checkout_tree(repo, src_repo.odb.tree_of_commit(head), force=True)
    print(f"Cloning into '{dst}'...\ndone.")
    return 0


def cmd_rev_parse(args, repo):
    for a in args:
        if a.startswith("-"):
            continue
        print(repo.resolve_rev(a))
    return 0


def cmd_config(args, repo=None):
    global_scope = "--global" in args
    items = [a for a in args if not a.startswith("-")]
    if not items:
        die("config: key required")
    key = items[0]
    path = (
        os.path.expanduser("~/.gitconfig") if global_scope else os.path.join(repo.gitdir, "config")
    )
    if len(items) == 1:
        val = parse_config(path).get(key.lower())
        if val is None:
            return 1
        print(val)
        return 0
    value = items[1]
    section, _, name = key.rpartition(".")
    lines = []
    if os.path.exists(path):
        lines = open(path, encoding="utf-8").read().splitlines()
    out = []
    in_section = False
    replaced = False
    for line in lines:
        s = line.strip()
        if s.startswith("[") and s.endswith("]"):
            in_section = s[1:-1].strip() == section
            out.append(line)
            continue
        if in_section and "=" in s and s.split("=")[0].strip().lower() == name.lower():
            out.append(f"\t{name} = {value}")
            replaced = True
        else:
            out.append(line)
    if not replaced:
        if not any(ln.strip() == f"[{section}]" for ln in out):
            out.append(f"[{section}]")
        out.append(f"\t{name} = {value}")
    with open(path, "w", encoding="utf-8") as fh:
        fh.write("\n".join(out) + "\n")
    return 0


HELP = """minigit —— 逆向复刻的 Git 核心

仓储：
  init [-b <branch>] [dir]        建立 .git（objects / refs / HEAD / config）
  clone <src> [dst]               本地克隆（对象、引用、检出全套）

对象层（plumbing）：
  hash-object [-w] [-t <type>] [--stdin] <file...>
  cat-file (-t|-s|-p) <rev>
  ls-tree [-r] [-l] <rev>
  write-tree
  commit-tree <tree> [-p <parent>]... -m <msg>
  update-ref <ref> <new> [<old>]
  rev-parse <rev>...

日常（porcelain）：
  add <path>... | -A
  status [--porcelain]
  commit -m <msg> [--allow-empty] [--amend]
  log [--oneline] [-n <n>] [<rev>]
  show [<rev>]
  diff [--cached] [<path>...]
  branch [-d] [<name> [<start>]]
  checkout [-b <new>] <branch|rev>
  merge <branch>
  reset [--soft|--mixed|--hard] <rev>
  rm [--cached] <path>...
  tag [<name> [<rev>]]
  config [--global] <key> [<value>]

通用：
  -C <dir>                        先切换到指定仓库目录
"""


def main(argv):
    args = list(argv[1:])
    if args and args[0] == "-C":
        os.chdir(args[1])
        args = args[2:]
    if not args or args[0] in ("help", "-h", "--help"):
        print(HELP)
        return 0
    if args[0] in ("version", "--version"):
        print(VERSION)
        return 0
    cmd, rest = args[0], args[1:]

    if cmd == "init":
        return cmd_init(rest)
    if cmd == "clone":
        return cmd_clone(rest)

    repo = Repo(os.getcwd())
    table = {
        "hash-object": cmd_hash_object,
        "cat-file": cmd_cat_file,
        "ls-tree": cmd_ls_tree,
        "write-tree": cmd_write_tree,
        "commit-tree": cmd_commit_tree,
        "update-ref": cmd_update_ref,
        "add": cmd_add,
        "status": cmd_status,
        "commit": cmd_commit,
        "log": cmd_log,
        "show": cmd_show,
        "diff": cmd_diff,
        "branch": cmd_branch,
        "checkout": cmd_checkout,
        "switch": cmd_checkout,
        "merge": cmd_merge,
        "reset": cmd_reset,
        "rm": cmd_rm,
        "tag": cmd_tag,
        "rev-parse": cmd_rev_parse,
        "config": cmd_config,
    }
    fn = table.get(cmd)
    if fn is None:
        die(f"'{cmd}' is not a minigit command. See 'minigit help'.")
    return fn(rest, repo)


if __name__ == "__main__":
    sys.exit(main(sys.argv))
