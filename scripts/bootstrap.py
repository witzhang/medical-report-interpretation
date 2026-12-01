#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""一键环境就绪（bootstrap）：探测解释器 → 找可用 fitz → 缺则自动装 → 写复用缓存。

    python3 scripts/bootstrap.py              # 幂等；装过一次之后秒过
    python3 scripts/bootstrap.py --mirror 清华  # 国内镜像（清华/阿里/中科大/豆瓣，或裸 URL）
    python3 scripts/bootstrap.py --no-install  # 只探测不装，看"该用哪个 python"

解决「**首次跑很久 / 跑不起来**」的第一类根因：不同机器的 ``python3`` 指向不同，
PyMuPDF（唯一第三方依赖）可能装在某处（conda / homebrew / 系统），而默认 ``python3``
并不一定就是那个环境。本脚本把这些「环境漂移」收敛成一句话：**该用哪个 python 跑本 skill**。

行为（按顺序）：
    1. 收集候选解释器：``sys.executable`` → 常见路径（conda、homebrew、pyenv、
       系统 python3 / python）→ ``python3`` / ``python``（``which``）
    2. 逐个试 ``import fitz``，第一个可用的记作「可用解释器」
    3. 都没有 → 用当前解释器尝试 ``pip install PyMuPDF``（``--mirror`` 可切国内源）；
       再没装上也试 ``python3 -m pip``；仍失败则给出逐条手工处置清单（不假装成功）
    4. 把结论写进 ``<skill>/.checkup-python-env.json``（git-ignored），
       供 agent / 后续脚本一眼定位「该用哪个 python」—— 这是给**各种 agent** 的
       统一锚点：无论 Claude / Codebuddy / ClawBot / 国产 agent，读这个文件即可。
    5. 顺便做 5 项环境预检（复用 preflight 的能力），打印「下一步该跑什么」。

退出码：0 = 环境就绪；1 = 有失败项（输出里带逐条处置）。
不联网、不改系统配置；装库只装进**找到的那个解释器**，不污染全局。
"""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CACHE = os.path.join(HERE, ".checkup-python-env.json")

OK, BAD, WARN = "✓", "✗", "⚠"

#: 国内镜像（裸 URL 直接用；键名是「清华」这类别名）
_MIRRORS = {
    "清华": "https://pypi.tuna.tsinghua.edu.cn/simple",
    "阿里": "https://mirrors.aliyun.com/pypi/simple",
    "中科大": "https://pypi.mirrors.ustc.edu.cn/simple",
    "豆瓣": "https://pypi.doubanio.com/simple",
    "腾讯": "https://mirrors.cloud.tencent.com/pypi/simple",
}


def _candidate_interpreters() -> list[str]:
    """候选解释器（去重、保序、只留存在的文件）。"""
    cands: list[str] = []
    if sys.executable:
        cands.append(sys.executable)
    # 常见虚拟环境 / 发行版路径
    home = os.path.expanduser("~")
    for p in [
        os.path.join(home, "miniconda3", "bin", "python3"),
        os.path.join(home, "anaconda3", "bin", "python3"),
        os.path.join(home, "miniconda", "bin", "python3"),
        "/opt/homebrew/Caskroom/miniconda/base/bin/python3",
        "/opt/homebrew/bin/python3",
        "/usr/local/bin/python3",
        "/usr/bin/python3",
    ]:
        cands.append(p)
    # conda base（若在 PATH）
    for p in ("conda", "python3", "python"):
        found = shutil.which(p)
        if found:
            cands.append(found)
    seen: set[str] = set()
    out: list[str] = []
    for c in cands:
        c = os.path.realpath(c) if os.path.exists(c) else c
        if c and c not in seen and os.path.isfile(c):
            seen.add(c)
            out.append(c)
    return out


def _has_fitz(py: str) -> tuple[bool, str]:
    """解释器能否 ``import fitz``；返回 (ok, 版本或错误)。"""
    try:
        r = subprocess.run(
            [py, "-c", "import fitz; print(getattr(fitz,'__doc__','')[:40])"],
            capture_output=True, text=True, timeout=60,
        )
        if r.returncode == 0:
            ver = (r.stdout or "").strip().splitlines()
            return True, (ver[0] if ver else "ok")
        return False, (r.stderr or "").strip().splitlines()[-1][:120]
    except Exception as e:  # noqa: BLE001
        return False, f"{type(e).__name__}: {e}"


def _pip_install(py: str, mirror: str | None) -> tuple[bool, str]:
    """在指定解释器里装 PyMuPDF；mirror 可为别名或裸 URL。返回 (ok, detail)。"""
    idx = _MIRRORS.get(mirror, mirror) if mirror else None
    cmd = [py, "-m", "pip", "install", "--quiet", "PyMuPDF"]
    if idx:
        cmd += ["-i", idx]
    try:
        r = subprocess.run(cmd, capture_output=True, text=True, timeout=600)
    except subprocess.TimeoutExpired:
        return False, "pip 超时（>10 分钟）—— 网络/代理问题，见下方手工清单"
    if r.returncode == 0:
        return True, "安装成功"
    tail = (r.stderr or r.stdout or "").strip().splitlines()[-3:]
    return False, " · ".join(x[:120] for x in tail) or "pip 退出码非 0"


def _write_cache(entry: dict) -> None:
    try:
        with open(CACHE, "w", encoding="utf-8") as f:
            json.dump(entry, f, ensure_ascii=False, indent=2)
    except OSError:
        pass  # 缓存写不进不致命，只影响"复用"体验


def _read_cache() -> dict | None:
    try:
        with open(CACHE, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return None


def main() -> int:
    ap = __import__("argparse").ArgumentParser(
        description="一键环境就绪（探测解释器 + 自动装 PyMuPDF + 写复用缓存）")
    ap.add_argument("--mirror", default=None,
                    help="pip 国内镜像：清华/阿里/中科大/豆瓣/腾讯，或裸 URL")
    ap.add_argument("--no-install", action="store_true",
                    help="只探测不安装（看该用哪个 python）")
    a = ap.parse_args()

    print("=" * 72)
    print("环境就绪检查（Medical Report Interpretation · bootstrap）")
    print("=" * 72)

    # 0) 已有缓存且仍可用 → 直接复用（幂等，秒过）
    cached = _read_cache()
    if cached and cached.get("python"):
        ok, detail = _has_fitz(cached["python"])
        if ok:
            print(f"  {OK} 复用上次缓存：{cached['python']}")
            print(f"     fitz 可用（{detail}）")
            print(f"     缓存文件：{CACHE}")
            print()
            print("接下来把下面这一行告诉你的 agent，或直接跑：")
            print(f"    {cached['python']}  （本 skill 所有脚本都用它执行）")
            return 0
        print(f"  {WARN} 缓存里的解释器已不可用（{detail}），重新探测…")

    # 1) 收集候选解释器
    cands = _candidate_interpreters()
    print(f"  探测到 {len(cands)} 个候选解释器")

    # 2) 逐个试 fitz
    usable = None
    usable_ver = ""
    for py in cands:
        ok, detail = _has_fitz(py)
        mark = OK if ok else BAD
        print(f"  {mark} {py}" + (f"  —— fitz 可用（{detail}）" if ok else ""))
        if ok and usable is None:
            usable, usable_ver = py, detail

    # 3) 都没有 → 自动装
    if usable is None and not a.no_install:
        print()
        print(f"  {WARN} 没有解释器带 fitz —— 尝试自动安装 PyMuPDF…")
        target = sys.executable
        installed = False
        detail = ""
        for attempt_py in _candidate_interpreters():
            ok, d = _pip_install(attempt_py, a.mirror)
            if ok:
                installed, target, detail = True, attempt_py, d
                break
        if installed:
            print(f"  {OK} 已装进 {target}（{detail}）")
            usable = target
        else:
            print(f"  {BAD} 自动安装失败（{detail}）")
            print("  手工处置（任选其一）：")
            print(f"    1) 换个网络重跑：python3 {os.path.relpath(__file__, HERE)} --mirror 清华")
            print(f"    2) 手动装：{sys.executable} -m pip install PyMuPDF")
            print(f"    3) 若你已有带 fitz 的环境（如 conda base），用它的 python 跑本 skill")
            _write_cache({"python": "", "error": detail,
                          "hint": "见上方手工处置清单"})
            return 1
    elif usable is None and a.no_install:
        print()
        print(f"  {BAD} 未找到带 fitz 的解释器（--no-install 模式下不自动安装）")
        _write_cache({"python": "", "error": "no-install 且无可用解释器",
                      "hint": "去掉 --no-install 重跑，或手工 pip install PyMuPDF"})
        return 1

    # 4) 写缓存
    if usable:
        _write_cache({"python": usable, "fitz": usable_ver,
                      "note": "本 skill 所有脚本请用此解释器执行"})
        print()
        print(f"  {OK} 环境就绪。请用这个解释器执行本 skill 的所有脚本：")
        print(f"     {usable}")
        print(f"  缓存已写：{CACHE}（agent 可读它定位解释器）")

    # 5) 附带 5 项预检
    print()
    preflight = os.path.join(HERE, "engine", "tools", "preflight.py")
    if usable and os.path.isfile(preflight):
        r = subprocess.run([usable, preflight], capture_output=True, text=True)
        print(r.stdout or r.stderr)
        return r.returncode
    return 0


if __name__ == "__main__":
    sys.exit(main())
