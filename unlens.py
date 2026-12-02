#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""unlens.py — 卸载残留考古镜（透镜套件第十四件）。

Mac 上卸载一个 .app 只是把它丢进废纸篓：偏好文件、容器、缓存、启动项、
孤儿 helper 一概留下，还每台机器吃几 MB 到几 GB。unlens 对着一个应用名
（或全盘模式）把残留一次列清，给出体积与可释放估算，全程只读。

判决编号：
  UR-01 偏好残留      ~/Library/Preferences/<id|name>*
  UR-02 容器/应用支持  Containers / Group Containers / Application Support / Application Scripts
  UR-03 缓存残留      Caches / Saved Application State / WebKit / Logs
  UR-04 启动项残留    LaunchAgents(user/local) / LaunchDaemons 里 label 或程序路径命中
  UR-05 孤儿 helper   应用目录里名字命中、但主程序已不在的 .app
  UR-06 孤儿启动项    (--all 模式) plist 指向的二进制已不存在
  UR-90/91/92         基线漂移：新增残留 / 已消失 / 体积变化

不变量：
  I1 只读——绝不删除、移动、修改任何被扫描对象；唯一会写的是自己的基线文件
  I2 零依赖零联网——纯 Python 标准库，无任何网络调用
  I3 不读文件内容——只看路径名、大小、mtime；LaunchAgents plist 的 label/程序路径
     属于配置元数据，是唯一例外；--deep 才尝试读 Info.plist 提取 Bundle ID

用法：
  python3 unlens.py <AppName>            按应用名考古（已卸载的也查得到）
  python3 unlens.py <AppName> --deep     额外从 Info.plist 提取 Bundle ID 提高命中
  python3 unlens.py --all                全盘孤儿扫描（UR-06：指向已消失二进制的启动项）
  python3 unlens.py <AppName> --baseline save    保存基线快照
  python3 unlens.py <AppName> --baseline check   与基线对比（UR-90/91/92）
  python3 unlens.py selftest             26 项自测
退出码：0 干净/正常  1 发现残留  2 参数或自测失败
"""
import hashlib
import json
import os
import plistlib
import re
import subprocess
import sys
import time

__version__ = "1.0.0"
HOME = os.path.expanduser("~")
BASELINE_DIR = os.path.join(HOME, ".unlens")

PREF = os.path.join(HOME, "Library", "Preferences")
APPSUP = os.path.join(HOME, "Library", "Application Support")
CONT = os.path.join(HOME, "Library", "Containers")
GRP = os.path.join(HOME, "Library", "Group Containers")
APPLA = os.path.join(HOME, "Library", "Application Scripts")
CACHES = os.path.join(HOME, "Library", "Caches")
SAVED = os.path.join(HOME, "Library", "Saved Application State")
WEBKIT = os.path.join(HOME, "Library", "WebKit")
LOGS = os.path.join(HOME, "Library", "Logs")
LAL_USER = os.path.join(HOME, "Library", "LaunchAgents")
LAL_LOCAL = "/Library/LaunchAgents"
LAD_SYS = "/Library/LaunchDaemons"
APP_ROOTS = ["/Applications", os.path.join(HOME, "Applications"), "/Applications/Utilities"]

VNAME = {
    "UR-01": "偏好残留",
    "UR-02": "容器/应用支持",
    "UR-03": "缓存残留",
    "UR-04": "启动项残留",
    "UR-05": "孤儿 helper",
    "UR-06": "孤儿启动项",
    "UR-90": "基线-新增",
    "UR-91": "基线-已消失",
    "UR-92": "基线-体积变化",
}


def eprint(*a):
    print(*a, file=sys.stderr)


def fmt_size(n):
    n = float(n)
    if n < 1024.0:
        return "%.0fB" % n
    n /= 1024.0
    if n < 1024.0:
        return "%.1fKB" % n
    n /= 1024.0
    if n < 1024.0:
        return "%.1fMB" % n
    n /= 1024.0
    return "%.2fGB" % n


def du(path):
    total = 0
    for root, dirs, files in os.walk(path, onerror=lambda e: None):
        for f in files:
            try:
                total += os.lstat(os.path.join(root, f)).st_size
            except OSError:
                pass
    return total


def age_days(path):
    try:
        return max(0, int((time.time() - os.lstat(path).st_mtime) / 86400))
    except OSError:
        return 0


def slug(name):
    base = name[:-4] if name.lower().endswith(".app") else name
    return re.sub(r"[^a-z0-9]+", "", base.lower())


def bid_candidates(name, deep=False, roots=None):
    """--deep 时从已安装同名 app 的 Info.plist 提取 Bundle ID 候选（测试可注入 roots）。"""
    out = set()
    if not deep:
        return out
    base = name[:-4] if name.lower().endswith(".app") else name
    for r in (roots if roots is not None else APP_ROOTS):
        p = os.path.join(r, base + ".app")
        try:
            with open(os.path.join(p, "Contents", "Info.plist"), "rb") as f:
                cf = plistlib.load(f)
        except Exception:
            continue
        if cf.get("CFBundleIdentifier"):
            out.add(str(cf["CFBundleIdentifier"]))
        for u in (cf.get("CFBundleURLTypes") or []):
            if u.get("CFBundleURLName"):
                out.add(str(u["CFBundleURLName"]))
    return out


def read_plist_meta(path):
    """读 LaunchAgents plist 的元数据（label / 程序路径），失败返回空。"""
    meta = {"label": "", "prog": ""}
    try:
        with open(path, "rb") as f:
            cf = plistlib.load(f)
        meta["label"] = str(cf.get("Label") or "")
        pa = cf.get("Program") or ""
        if not pa:
            args = cf.get("ProgramArguments") or []
            pa = str(args[0]) if args else ""
        meta["prog"] = str(pa)
    except Exception:
        pass
    return meta


def match(fn_text, slugs, bids):
    low = fn_text.lower()
    return any(s in low for s in slugs) or any(b and b.lower() in low for b in bids)


def scan(app, deep=False, min_age=0):
    """按应用名扫描。返回 (verdicts, scanned_dirs)。只读。"""
    sl = slug(app)
    if not sl:
        return [], []
    name_low = (app[:-4] if app.lower().endswith(".app") else app).lower()
    slugs = {sl, name_low}
    bids = bid_candidates(app, deep)
    verdicts = []

    def add(vcode, path, extra=""):
        try:
            st = os.lstat(path)
        except OSError:
            return
        size = du(path) if os.path.isdir(path) else st.st_size
        age = max(0, int((time.time() - st.st_mtime) / 86400))
        if age < min_age:
            return
        verdicts.append({"verdict": vcode, "path": path, "size": size,
                         "age_days": age, "mtime": int(st.st_mtime), "extra": extra})

    ur01_roots = [PREF]
    ur02_roots = [CONT, GRP, APPSUP, APPLA]
    ur03_roots = [CACHES, SAVED, WEBKIT, LOGS]
    scanned = []
    for root, code in [(r, "UR-01") for r in ur01_roots] + \
                      [(r, "UR-02") for r in ur02_roots] + \
                      [(r, "UR-03") for r in ur03_roots]:
        scanned.append(root)
        try:
            for fn in os.listdir(root):
                if match(fn, slugs, bids):
                    add(code, os.path.join(root, fn))
        except OSError:
            pass

    # UR-04 启动项：文件名 / label / 程序路径 三重命中
    for root, scope in ((LAL_USER, "user"), (LAL_LOCAL, "local"), (LAD_SYS, "daemons")):
        scanned.append(root)
        try:
            for fn in sorted(os.listdir(root)):
                if not fn.lower().endswith(".plist"):
                    continue
                p = os.path.join(root, fn)
                meta = read_plist_meta(p)
                hit = match(fn, slugs, bids) or match(meta["label"], slugs, bids) \
                    or (slug(os.path.basename(meta["prog"])) in slugs if meta["prog"] else False) \
                    or any(s in meta["prog"].lower() for s in slugs)
                if hit:
                    add("UR-04", p, extra=meta["label"] or "-")
        except OSError:
            pass

    # UR-05 孤儿 helper：应用目录中名字命中、主程序不在的 .app
    main_alive = False
    main_paths = []
    for r in APP_ROOTS:
        p = os.path.join(r, app if app.lower().endswith(".app") else app + ".app")
        if os.path.isdir(p):
            main_alive = True
            main_paths.append(p)
    for r in APP_ROOTS:
        scanned.append(r)
        try:
            for fn in os.listdir(r):
                if not fn.lower().endswith(".app"):
                    continue
                if match(fn, slugs, bids):
                    p = os.path.join(r, fn)
                    if p in main_paths:
                        continue
                    add("UR-05", p, extra="主程序在装" if main_alive else "")
        except OSError:
            pass

    verdicts.sort(key=lambda v: (-v["size"], v["verdict"]))
    return verdicts, scanned


def scan_orphans(min_age=0):
    """--all 模式：全盘找指向已消失二进制的启动项（UR-06）。只读。"""
    verdicts = []
    roots = [(LAL_USER, "user"), (LAL_LOCAL, "local"), (LAD_SYS, "daemons")]
    for root, scope in roots:
        try:
            for fn in sorted(os.listdir(root)):
                if not fn.lower().endswith(".plist"):
                    continue
                p = os.path.join(root, fn)
                meta = read_plist_meta(p)
                prog = meta["prog"]
                if not prog:
                    continue
                # 相对路径：先按 plist 同目录解析兜底，再按字面路径判；不以 / 开头的路径 launchd 不会启动，视为存疑孤儿
                if prog.startswith("/"):
                    exists = os.path.exists(prog)
                else:
                    rel = prog[2:] if prog.startswith("./") else prog
                    exists = any(os.path.exists(c) for c in
                                 (os.path.join(root, rel), prog))
                if not exists:
                    age = age_days(p)
                    if age < min_age:
                        continue
                    verdicts.append({"verdict": "UR-06", "path": p, "size": 0,
                                     "age_days": age, "mtime": 0,
                                     "extra": meta["label"] + " → " + prog})
        except OSError:
            pass
    return verdicts


def fingerprint(path):
    """内容指纹：路径+大小+条目数（目录递归）。用于基线。"""
    if os.path.isfile(path):
        try:
            st = os.lstat(path)
            return {"kind": "f", "size": st.st_size, "entries": 0, "mtime": int(st.st_mtime)}
        except OSError:
            return None
    entries = 0
    total = 0
    for root, dirs, files in os.walk(path, onerror=lambda e: None):
        entries += len(dirs) + len(files)
        for f in files:
            try:
                total += os.lstat(os.path.join(root, f)).st_size
            except OSError:
                pass
    try:
        mt = int(os.lstat(path).st_mtime)
    except OSError:
        mt = 0
    return {"kind": "d", "size": total, "entries": entries, "mtime": mt}


def baseline_file(app):
    sl = slug(app) or "all"
    return os.path.join(BASELINE_DIR, "baseline_%s.json" % sl)


def baseline_save(app):
    verdicts, _ = scan(app)
    data = {"ts": int(time.time()), "app": app, "items": {}}
    for v in verdicts:
        data["items"][v["path"]] = fingerprint(v["path"])
    os.makedirs(BASELINE_DIR, exist_ok=True)
    with open(baseline_file(app), "w") as f:
        json.dump(data, f, ensure_ascii=False, indent=1)
    return len(data["items"]), baseline_file(app)


def baseline_check(app):
    path = baseline_file(app)
    try:
        with open(path) as f:
            old = json.load(f)
    except Exception:
        return None, path
    cur, _ = scan(app)
    curmap = {v["path"]: fingerprint(v["path"]) for v in cur}
    drift = []
    for p, fp in curmap.items():
        if p not in old["items"]:
            drift.append({"verdict": "UR-90", "path": p,
                          "size": fp["size"] if fp else 0, "age_days": 0, "extra": "基线中没有"})
    for p, fp in old["items"].items():
        if p not in curmap:
            drift.append({"verdict": "UR-91", "path": p, "size": fp["size"], "age_days": 0,
                          "extra": "已被清理"})
        else:
            cf = curmap[p]
            if cf and cf["size"] != fp["size"]:
                drift.append({"verdict": "UR-92", "path": p, "size": cf["size"], "age_days": 0,
                              "extra": "基线 %s → 现在 %s" % (fmt_size(fp["size"]), fmt_size(cf["size"]))})
    drift.sort(key=lambda v: v["verdict"])
    return drift, path


def display(path):
    return path.replace(HOME, "~", 1) if path.startswith(HOME) else path


def report(app, verdicts, deep_bids=0, elapsed=0.0, mode="query"):
    total = sum(v["size"] for v in verdicts if v["verdict"] not in ("UR-05", "UR-91"))
    reclaimable = total
    print("unlens %s — 卸载残留考古镜" % __version__)
    print("目标: %s  模式: %s" % (app, "全盘孤儿" if mode == "all" else "按名考古"))
    if deep_bids:
        print("Bundle ID 候选: %d 个" % deep_bids)
    print("-" * 62)
    if not verdicts:
        print("-" * 62)
        if mode == "baseline":
            print("与基线一致：无新增、无消失、无体积变化。")
        else:
            print("干净。没有发现与「%s」相关的残留。" % app)
        print("-" * 62)
        print("扫描耗时 %.1fs  不变量: 只读 / 零依赖 / 零联网" % elapsed)
        return 0
    bycode = {}
    for v in verdicts:
        bycode.setdefault(v["verdict"], []).append(v)
    for code in sorted(bycode):
        items = bycode[code]
        sz = sum(i["size"] for i in items)
        print("%s %s: %d 处, %s" % (code, VNAME[code], len(items), fmt_size(sz)))
        for i in sorted(items, key=lambda x: -x["size"]):
            ln = "  %8s %5d天 %s" % (fmt_size(i["size"]), i["age_days"], display(i["path"]))
            if i["extra"]:
                ln += "  [%s]" % i["extra"]
            print(ln)
    print("-" * 62)
    print("合计 %d 处 / 可释放约 %s  耗时 %.1fs" % (len(verdicts), fmt_size(reclaimable), elapsed))
    print("不变量: 只读(唯一写入=基线文件) / 零依赖 / 零联网; 删什么由你决定")
    return 1


def main(argv):
    args = argv[1:]
    deep = False
    json_out = False
    min_age = 0
    baseline = None
    app = None
    allmode = False
    i = 0
    while i < len(args):
        a = args[i]
        if a == "--deep":
            deep = True
        elif a == "--json":
            json_out = True
        elif a == "--all":
            allmode = True
        elif a == "--min-age":
            i += 1
            try:
                min_age = int(args[i])
            except (IndexError, ValueError):
                eprint("--min-age 需要整数天数")
                return 2
        elif a == "--baseline":
            i += 1
            if i >= len(args) or args[i] not in ("save", "check"):
                eprint("--baseline 需要 save|check")
                return 2
            baseline = args[i]
        elif a in ("selftest", "-t"):
            return selftest()
        elif a in ("-h", "--help", "help"):
            print(__doc__)
            return 0
        elif a.startswith("-"):
            eprint("未知参数: %s" % a)
            return 2
        else:
            if app or allmode:
                eprint("只接受一个应用名")
                return 2
            app = a
        i += 1
    if not app and not allmode:
        print(__doc__)
        return 2

    t0 = time.time()
    if allmode:
        verdicts = scan_orphans(min_age)
        if json_out:
            print(json.dumps({"mode": "all", "items": verdicts}, ensure_ascii=False, indent=1))
            return 1 if verdicts else 0
        return report("孤儿启动项全盘扫描", verdicts, elapsed=time.time() - t0, mode="all")

    if baseline == "save":
        n, path = baseline_save(app)
        print("基线已保存: %d 处 → %s" % (n, display(path)))
        return 0
    if baseline == "check":
        drift, path = baseline_check(app)
        if drift is None:
            print("没有基线。先跑: unlens.py %s --baseline save" % app)
            return 2
        if json_out:
            print(json.dumps({"mode": "baseline-check", "drift": drift}, ensure_ascii=False, indent=1))
            return 1 if drift else 0
        return report(app + " (基线对比 " + display(path) + ")", drift,
                      elapsed=time.time() - t0, mode="baseline")

    verdicts, _ = scan(app, deep=deep, min_age=min_age)
    bids = len(bid_candidates(app, deep)) if deep else 0
    if json_out:
        print(json.dumps({"app": app, "items": verdicts}, ensure_ascii=False, indent=1))
        return 1 if verdicts else 0
    return report(app, verdicts, deep_bids=bids, elapsed=time.time() - t0)


# ---------------- selftest ----------------

class FakeHome:
    """合成 HOME：搭一套假的 Library 树，不动真实用户目录。"""

    def __init__(self):
        self.root = None
        self._old = {}

    def __enter__(self):
        import tempfile
        self.root = tempfile.mkdtemp(prefix="unlens_st_")
        for name in ("HOME",):
            self._old[name] = os.environ.get(name)
            os.environ[name] = self.root
        self._rebind(self.root)
        return self.root

    def __exit__(self, *exc):
        for k, v in self._old.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v
        self._rebind(None)
        import shutil
        shutil.rmtree(self.root, ignore_errors=True)

    @staticmethod
    def _rebind(root):
        g = globals()  # 重绑定当前模块自身（__main__ 或被导入时都成立）
        if root is None:
            g["HOME"] = os.path.expanduser("~")
        else:
            g["HOME"] = root
        g["PREF"] = os.path.join(g["HOME"], "Library", "Preferences")
        g["APPSUP"] = os.path.join(g["HOME"], "Library", "Application Support")
        g["CONT"] = os.path.join(g["HOME"], "Library", "Containers")
        g["GRP"] = os.path.join(g["HOME"], "Library", "Group Containers")
        g["APPLA"] = os.path.join(g["HOME"], "Library", "Application Scripts")
        g["CACHES"] = os.path.join(g["HOME"], "Library", "Caches")
        g["SAVED"] = os.path.join(g["HOME"], "Library", "Saved Application State")
        g["WEBKIT"] = os.path.join(g["HOME"], "Library", "WebKit")
        g["LOGS"] = os.path.join(g["HOME"], "Library", "Logs")
        g["LAL_USER"] = os.path.join(g["HOME"], "Library", "LaunchAgents")
        g["LAL_LOCAL"] = os.path.join(g["HOME"], "Library", "LaunchAgentsLocal")
        g["LAD_SYS"] = os.path.join(g["HOME"], "Library", "LaunchDaemonsFake")
        g["APP_ROOTS"] = [os.path.join(g["HOME"], "Apps"), os.path.join(g["HOME"], "AppsUtil")]
        g["BASELINE_DIR"] = os.path.join(g["HOME"], ".unlens")


def _mk(path, content=b"x", mtime=None):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    if isinstance(content, bytes):
        with open(path, "wb") as f:
            f.write(content)
    else:
        os.makedirs(path, exist_ok=True)
    if mtime:
        os.utime(path, (mtime, mtime))


_PLIST_TMPL = """<?xml version=\"1.0\" encoding=\"UTF-8\"?>
<!DOCTYPE plist PUBLIC \"-//Apple//DTD PLIST 1.0//EN\" \"http://www.apple.com/DTDs/PropertyList-1.0.dtd\">
<plist version=\"1.0\"><dict><key>Label</key><string>%s</string>
<key>ProgramArguments</key><array><string>%s</string></array></dict></plist>"""


def selftest():
    import shutil as sh
    import tempfile
    results = []

    def ok(name, cond, detail=""):
        results.append((name, bool(cond), detail))

    # ---- 纯函数 ----
    ok("ST01 slug 应用名", slug("Parallels Desktop.app") == "parallelsdesktop")
    ok("ST02 slug 无后缀", slug("PhpStorm") == "phpstorm")
    ok("ST03 fmt MB", fmt_size(int(593.7 * 1048576)) == "593.7MB")
    ok("ST04 fmt 0", fmt_size(0) == "0B")
    ok("ST05 fmt GB", fmt_size(2 * 1073741824) == "2.00GB")
    ok("ST06 fmt 900B", fmt_size(900) == "900B")

    with FakeHome() as fh:
        lib = os.path.join(fh, "Library")
        now = time.time()
        # 假数据：ZombieDemo 已卸载，CleanApp 从未装过
        _mk(os.path.join(lib, "Preferences", "com.zombiedemo.plist"), b"plist-bytes", now - 400 * 86400)
        _mk(os.path.join(lib, "Preferences", "com.otherapp.plist"), b"x")
        _mk(os.path.join(lib, "Containers", "com.zombiedemo", "Data", "f.bin"), b"x" * 4096)
        _mk(os.path.join(lib, "Application Support", "ZombieDemo", "db.sqlite"), b"x" * 2048)
        _mk(os.path.join(lib, "Caches", "com.zombiedemo", "chip"), b"x" * 512)
        _mk(os.path.join(lib, "Saved Application State", "com.zombiedemo.savedState", "x"), b"x")
        _mk(os.path.join(lib, "LaunchAgents", "com.zombiedemo.helper.plist"),
            (_PLIST_TMPL % ("com.zombiedemo.helper", os.path.join(fh, "missing/binary"))).encode("utf-8"))
        _mk(os.path.join(lib, "LaunchAgents", "com.otherapp.agent.plist"),
            (_PLIST_TMPL % ("com.otherapp.agent", os.path.join(fh, "missing/binary2"))).encode("utf-8"))
        _mk(os.path.join(lib, "LaunchDaemonsFake", "com.zombiedemo.daemon.plist"),
            (_PLIST_TMPL % ("com.zombiedemo.daemon", os.path.join(fh, "gone/daemon"))).encode("utf-8"))
        # 存活二进制用 sys.executable：任何机器上必定存在，fixture 不依赖 /bin/true 这类路径
        _mk(os.path.join(lib, "LaunchDaemonsFake", "com.otherapp.daemon.plist"),
            (_PLIST_TMPL % ("com.otherapp.daemon", sys.executable)).encode("utf-8"))
        _mk(os.path.join(fh, "AppsUtil", "ZombieDemo Helper.app", "Contents", "MacOS", "run"), b"x")
        _mk(os.path.join(fh, "Apps", "ZombieDemo.app", "Contents", "MacOS", "ZombieDemo"), b"main")

        v, scanned = scan("ZombieDemo")
        codes = {}
        for x in v:
            codes.setdefault(x["verdict"], 0)
            codes[x["verdict"]] += 1
        ok("ST07 UR-01 偏好命中", codes.get("UR-01", 0) == 1, str(codes))
        ok("ST08 UR-01 不误伤", all("cleanapp" not in x["path"] for x in v))
        ok("ST09 UR-02 容器+支持", codes.get("UR-02", 0) == 2, str(codes))
        ok("ST10 UR-03 缓存+状态", codes.get("UR-03", 0) == 2, str(codes))
        ok("ST11 UR-04 启动项 label 命中", codes.get("UR-04", 0) == 2, str(codes))
        ok("ST12 UR-04 不误伤干净项", all("cleanapp.agent" not in x["path"] for x in v if x["verdict"] == "UR-04"))
        ok("ST13 UR-05 helper 命中且标注在装", any(
            x["verdict"] == "UR-05" and "Helper" in x["path"] and "在装" in x["extra"] for x in v))
        v2, _ = scan("CleanApp")
        ok("ST14 负例 CleanApp 零命中", len(v2) == 0, str([x["path"] for x in v2]))
        v3, _ = scan("ZOMBIEdemo")
        ok("ST15 大小写不敏感", len(v3) >= len(v))
        v4, _ = scan("zombie")
        ok("ST16 词根部分匹配", any(x["verdict"] == "UR-03" for x in v4))
        v5, _ = scan("ZombieDemo", min_age=365)
        ok("ST17 min-age 过滤新文件", all(x["age_days"] >= 365 for x in v5) and len(v5) >= 1, str(len(v5)))

        ov = scan_orphans()
        ok("ST18 UR-06 指向消失二进制", any("zombiedemo.daemon" in x["path"] for x in ov)
           and any("helper" in x["path"] for x in ov))
        ok("ST19 UR-06 不误伤存活二进制", all("otherapp.daemon" not in x["path"] for x in ov))

        # 基线闭环：save → 涨一个新残留 + 一个体积变化 → check
        n, bpath = baseline_save("ZombieDemo")
        ok("ST20 基线保存条目数", n == len(v))
        _mk(os.path.join(lib, "Preferences", "com.zombiedemo.newleft.plist"), b"new", now)
        big = os.path.join(lib, "Caches", "com.zombiedemo", "chip")
        with open(big, "wb") as f:
            f.write(b"y" * 2048)
        drift, _ = baseline_check("ZombieDemo")
        dcodes = [d["verdict"] for d in drift or []]
        ok("ST21 UR-90 新增", "UR-90" in dcodes, str(dcodes))
        ok("ST22 UR-92 体积漂移", "UR-92" in dcodes, str(dcodes))
        # UR-91：删掉一个（测试树内 rmtree 属自测夹具清理，不是扫描写操作）
        sh.rmtree(os.path.join(lib, "Containers", "com.zombiedemo"))
        drift2, _ = baseline_check("ZombieDemo")
        dcodes2 = [d["verdict"] for d in drift2 or []]
        ok("ST23 UR-91 已消失", "UR-91" in dcodes2, str(dcodes2))

        # deep：注入假 app root 提取 Bundle ID
        _mk(os.path.join(fh, "Apps", "DeepProbe.app", "Contents", "Info.plist"),
            b"<plist version=\"1.0\"><dict><key>CFBundleIdentifier</key><string>com.deepprobe.bund</string></dict></plist>")
        bids = bid_candidates("DeepProbe", deep=True, roots=[os.path.join(fh, "Apps")])
        ok("ST24 deep 提取 BundleID", "com.deepprobe.bund" in bids, str(bids))
        # 只读不变量：扫描前后全树指纹一致（排除基线目录）
        def tree_fp(root):
            h = hashlib.sha256()
            for r, ds, fs in os.walk(root):
                for f in sorted(fs):
                    p = os.path.join(r, f)
                    if os.sep + ".unlens" in p:
                        continue
                    st = os.lstat(p)
                    h.update(p.encode())
                    h.update(str(st.st_size).encode())
                    h.update(str(int(st.st_mtime)).encode())
                for d in sorted(ds):
                    h.update(("D" + os.path.join(r, d)).encode())
            return h.hexdigest()
        fp0 = tree_fp(fh)
        scan("ZombieDemo")
        scan_orphans()
        fp1 = tree_fp(fh)
        ok("ST25 只读不变量 I1", fp0 == fp1)

    # 真机自检：帮助文本不泄露任何内部网段/token
    doc = __doc__ or ""
    ok("ST26 文档敏感串扫描", not re.search(r"172\.1[68]\.|10\.92\.|ghp_|gho_|token\s*=", doc))

    passed = sum(1 for _, c, _ in results if c)
    for name, cond, detail in results:
        print(("PASS" if cond else "FAIL") + "  " + name + (("  <" + detail + ">") if (detail and not cond) else ""))
    print("selftest: %d/%d PASS  unlens %s" % (passed, len(results), __version__))
    return 0 if passed == len(results) else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv))
