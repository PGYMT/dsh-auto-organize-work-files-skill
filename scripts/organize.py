#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""工作文件自动整理引擎 v5.3。

v5 相对 v4.2：结构规格读表（[[structure]]）、structure_eval 三态、structurally_ok 退成薄壳、
[owned] 前缀匹配、plan 多打印「规格」一行、lint 支持 state="stay" 结构样例并做交叉检查。
没有 [structure] 段时完全走 v4.2 老逻辑，旧区行为不变。
v5.2：文档补齐 v5 语义；sync_checklist.py 默认只读本地权威源（本文件整理逻辑不变）。
v5.3：章节判定先认节号、判不准送收件箱不硬猜；{chapter} 只认 [chapters] 目录名，dirs 支持通配；
--dest 做工作区包含检查；规则可用 requires_dest；check 分出「结构不合规」；apply 每步落盘，undo --batch。

只读命令：plan / lint / selftest / validate / dsh-official；check 默认写报告（--no-report 才是只读）
会改磁盘：apply / undo / archive（都必须显式调用）
"""

from __future__ import annotations

import argparse
import datetime as dt
import fnmatch
import json
import os
import re
import shutil
import sys
import tomllib

DEFAULT_REGISTRY = os.path.expanduser("~/.dsh/storages/auto-organize/registry.toml")
RULES_REL = ".organize/rules.toml"
SAMPLES_REL = ".organize/samples.toml"
REPORTS_REL = ".organize/reports"
JOURNAL_REL = ".organize/journal"
LOCK_REL = ".organize/lock"
KEEP_REPORTS = 30

SKIP_DIR_NAMES = {"node_modules", "__pycache__", "vendor", ".venv", "site-packages"}
SKIP_DIR_SUFFIXES = (".dist-info", ".libs")
SKIP_FILE_SUFFIXES = (".pyc", ".pyo", ".lock", ".tmp")
SKIP_FILE_NAMES = {".DS_Store", "Thumbs.db", "AGENTS.md", "CLAUDE.md",
                   "AGENTS.local.md", "CLAUDE.local.md"}
# 有主之树：这些顶层目录由各自流程自己管，整理脚本对其内部文件一律放过。
# 可在工作区 rules.toml 的 [owned] 段补充更多；内置三棵始终豁免。
OWNED_TOP_NAMES = ("00-模板与规范", "99-待处理", "08-网络资源")
OFFICIAL_DSH_NAMES = ["AGENTS.md", "CLAUDE.md", "AGENTS.local.md", "CLAUDE.local.md",
                      ".git", ".dsh", ".dsh-module-fallback", "node_modules",
                      "__pycache__", "vendor"]


def _norm_path(path):
    """比对路径用：绝对、规范大小写、解开链接。"""
    return os.path.normcase(os.path.realpath(os.path.abspath(str(path))))


def _inside_workspace(workspace, rel):
    """把 rel 接在工作区下再规范化，判断是否仍在工作区内（挡住盘符、.. 与链接逃逸）。"""
    if not workspace:
        return True
    base = _norm_path(workspace)
    target = _norm_path(os.path.join(base, str(rel).replace("/", os.sep)))
    try:
        return os.path.commonpath([base, target]) == base
    except ValueError:
        return False


def eprint(*a):
    print(*a, file=sys.stderr)


def read_toml(path, what):
    if not os.path.isfile(path):
        eprint(f"错误：{what}不存在：{path}")
        sys.exit(2)
    try:
        with open(path, "rb") as f:
            return tomllib.load(f)
    except Exception as ex:
        eprint(f"错误：{what}无法解析：{path}：{ex}")
        sys.exit(2)


def load_registry(path):
    data = read_toml(path, "注册表")
    entries = data.get("workspaces")
    if not isinstance(entries, list) or not entries:
        eprint("错误：注册表缺少 [[workspaces]] 段")
        sys.exit(2)
    return entries


def load_rules(workspace):
    return read_toml(os.path.join(workspace, RULES_REL), "规则文件")


def admit(entries, workspace):
    if not workspace:
        eprint("错误：必须显式给出 --workspace")
        sys.exit(2)
    path = os.path.abspath(workspace)
    if not os.path.isdir(path):
        eprint(f"错误：工作区不存在：{path}")
        sys.exit(2)
    entry = None
    want = _norm_path(path)
    for e in entries:
        if _norm_path(str(e.get("path", ""))) == want:
            entry = e
            break
    if entry is None:
        eprint(f"错误：工作区未在注册表中：{path}")
        sys.exit(2)
    kind = str(entry.get("kind", ""))
    if kind != "documents" or not entry.get("enabled", False):
        eprint(f"错误：该工作区 kind={kind or '未设置'} enabled={entry.get('enabled')}，不允许整理")
        sys.exit(2)
    home = _norm_path(os.path.expanduser(os.environ.get("DSH_HOME") or "~/.dsh"))
    here = _norm_path(path)
    if here == home or here.startswith(home + os.sep):
        eprint(f"错误：不允许整理 $DSH_HOME 下的目录：{path}")
        sys.exit(2)
    if os.path.exists(os.path.join(path, ".git")) and not entry.get("allow_git", False):
        eprint("错误：目录含 .git（代码仓库）；确需整理请在注册表该条目写 allow_git = true")
        sys.exit(2)
    return path, entry


def skip_dir(name, rel_dir, extra):
    if name.startswith("."):
        return True
    if name in SKIP_DIR_NAMES or name.endswith(SKIP_DIR_SUFFIXES):
        return True
    rel = (rel_dir + "/" + name).strip("/")
    return any(fnmatch.fnmatch(rel, p) or fnmatch.fnmatch(name, p) for p in extra)


def skip_file(name, rel, extra):
    if name.startswith("."):
        return True
    if name.endswith(SKIP_FILE_SUFFIXES) or name in SKIP_FILE_NAMES:
        return True
    return any(fnmatch.fnmatch(rel, p) or fnmatch.fnmatch(name, p) for p in extra)


def walk_files(workspace, extra):
    for dirpath, dirnames, filenames in os.walk(workspace, topdown=True, followlinks=False):
        reldir = os.path.relpath(dirpath, workspace)
        reldir = "" if reldir == "." else reldir.replace(os.sep, "/")
        if reldir and (os.path.exists(os.path.join(dirpath, ".archived"))
                       or os.path.exists(os.path.join(dirpath, ".organize-ignore"))):
            dirnames[:] = []
            continue
        dirnames[:] = [d for d in dirnames
                       if not skip_dir(d, reldir, extra)
                       and not os.path.islink(os.path.join(dirpath, d))]
        for fn in filenames:
            full = os.path.join(dirpath, fn)
            if os.path.islink(full):
                continue
            rel = (reldir + "/" + fn) if reldir else fn
            if skip_file(fn, rel, extra):
                continue
            yield full, rel


def load_structure(config):
    """解析 [[structure]] 段。

    path 按 / 切段，{占位} 只吃一层非空目录名；files 是「扩展名 -> 允许所在子目录」
    （空串表示就在这一层）；dirs 是放行子树（内部不再逐文件检查）。
    """
    chapter_names = {str(k) for k in (config.get("chapters") or {})}
    specs = []
    for idx, raw in enumerate(config.get("structure") or []):
        if not isinstance(raw, dict):
            continue
        path = str(raw.get("path") or "").strip("/")
        if not path:
            continue
        files = {}
        for k, v in (raw.get("files") or {}).items():
            key = str(k).lower()
            if not key.startswith("."):
                key = "." + key
            files[key] = str(v or "").strip("/")
        dirs = [str(d).strip("/") for d in (raw.get("dirs") or []) if str(d).strip("/")]
        specs.append({"path": path, "segs": path.split("/"), "files": files,
                      "dirs": dirs, "index": idx,
                      "chapter_names": chapter_names or None})
    return specs


def _seg_match(pattern, actual, sp=None):
    if pattern.startswith("{") and pattern.endswith("}"):
        if not actual:
            return False
        if (pattern == "{chapter}" and sp is not None
                and sp.get("chapter_names") is not None):
            return actual in sp["chapter_names"]
        return True
    return pattern == actual


def structure_eval(rel, specs):
    """文件「已经在某位置」合不合法：三态 ok / bad / miss，都带理由。"""
    parts = [p for p in str(rel).split("/") if p]
    if not parts:
        return ("miss", "空路径")
    name = parts[-1]
    if name == "README.md":
        return ("ok", "目录索引 README.md，放在目录根即可")
    holder = parts[:-1]
    ext = os.path.splitext(name)[1].lower()
    for sp in specs:
        segs = sp["segs"]
        if len(holder) < len(segs):
            continue
        if not all(_seg_match(p, a, sp) for p, a in zip(segs, holder)):
            continue
        rest = holder[len(segs):]
        if rest and any(fnmatch.fnmatch(rest[0], d) for d in sp["dirs"]):
            return ("ok", "在放行子树 %s/ 内（%s）" % (rest[0], sp["path"]))
        allowed = sp["files"].get(ext)
        here = "/".join(rest)
        if allowed is None:
            return ("bad", "%s 不在规格里（%s）" % (ext or "无扩展名", sp["path"]))
        if here != allowed:
            return ("bad", "%s 应放在 %s，现在在 %s" % (ext, allowed or "这一层", here or "这一层"))
        return ("ok", "符合结构规格 %s" % sp["path"])
    return ("miss", "没有结构条目覆盖")


def structurally_ok(rel, specs=None):
    """已经在合乎规范的目录结构里，就不再折腾。

    有 [structure] 规格时走规格（薄壳）；没有规格时走原来的硬编码，旧区行为不变。
    """
    if specs:
        state, _why = structure_eval(rel, specs)
        return state == "ok"
    parts = rel.split("/")
    top = parts[0]
    name = parts[-1]
    ext = os.path.splitext(name)[1].lower()
    if name == "README.md" or top in OWNED_TOP_NAMES:
        return True
    if top in ("01-教学计划", "02-培优辅潜"):
        if ext == ".md":
            return len(parts) >= 3 and parts[1] == "md文件"
        if ext in (".docx", ".doc"):
            return len(parts) == 2
        return False
    if top == "03-成绩":
        if ext in (".xlsx", ".csv"):
            return len(parts) >= 3 and parts[1] == "原始数据"
        if ext == ".md":
            return len(parts) >= 4 and parts[1] == "分析" and parts[2] == "md文件"
        if ext == ".docx":
            return len(parts) >= 3 and parts[1] == "分析"
        return False
    if top == "04-教案":
        if ext == ".md":
            return len(parts) >= 4 and parts[2] == "md文件"
        if ext == ".docx":
            return len(parts) == 3
        return False
    if top == "05-课件与文本":
        if "课件素材" in parts:
            return True
        if ext == ".enbx":
            return len(parts) >= 4 and parts[2] == "原始课件"
        if ext == ".md":
            return len(parts) >= 5 and parts[2] == "课件文本" and parts[3] == "md文件"
        return False
    if top == "06-工具与提示词":
        if ext == ".py":
            return len(parts) == 3 and parts[1] == "教程"
        if "历史版本" in rel and ext in (".md", ".bak"):
            return True
        if len(parts) >= 2 and parts[1] == "教程":
            if ext == ".md":
                return len(parts) >= 4 and parts[2] == "md文件"
            return len(parts) == 3
        if len(parts) >= 2 and parts[1] == "提示词":
            if ext == ".md":
                return len(parts) >= 4 and parts[2] == "md文件"
            return len(parts) == 3
        return False
    if top == "07-培训研修":
        if len(parts) >= 3 and parts[1] in ("学习文件", "心得体会"):
            if ext == ".md":
                return len(parts) >= 4 and parts[2] == "md文件"
            return len(parts) == 3
        return False
    return False


def chapter_of(name, chapters, rel=""):
    """按「节号 → 完整章节目录名 → 关键词唯一命中」判章；判不准就返回 None。

    不再按“谁命中的关键词更长”硬猜：两个及以上章节并列最长就交给收件箱，
    免得把 19.1 家庭电路分到第十五章；也不再把 {chapter} 替换成空串。
    """
    chapters = chapters or {}
    # 1) 文件名里的节号（18.1 这种）；只在 [chapters] 登记过的节号里找
    sec_map = {}
    for ch, keys in chapters.items():
        for k in list(keys or []) + [ch]:
            s = str(k)
            if re.fullmatch(r"\d+\.\d+", s):
                sec_map.setdefault(s, ch)
    for m in re.finditer(r"(?<![\d.])(\d{1,2})\.(\d{1,2})(?!\d)", str(name)):
        hit = sec_map.get(m.group(0))
        if hit:
            return hit
    # 2) 文件名或路径里出现完整的章节目录名
    for ch in chapters:
        if ch and (ch in name or (rel and f"/{ch}/" in f"/{rel}/")):
            return ch
    # 3) 关键词：只认最长的那一档，而且只能有一个章节命中
    best = {}
    for ch, keys in chapters.items():
        for k in list(keys or []) + [ch]:
            k = str(k or "")
            if not k or re.fullmatch(r"\d+\.\d+", k):
                continue
            if k in name or (rel and f"/{k}/" in f"/{rel}/"):
                if len(k) > best.get(ch, 0):
                    best[ch] = len(k)
    if not best:
        return None
    top = max(best.values())
    winners = [ch for ch, n in best.items() if n == top]
    return winners[0] if len(winners) == 1 else None


def rule_matches(rule, name, ext, rel):
    locs = rule.get("locations") or ["**"]
    if not any(fnmatch.fnmatch(rel, l) or fnmatch.fnmatch(name, l) for l in locs):
        return False
    f = rule.get("filter") or {}
    exts = [str(x).lower() for x in (f.get("ext") or [])]
    if exts and ext not in exts:
        return False
    nm = f.get("name")
    if nm and not re.search(nm, name):
        return False
    nn = f.get("not_name")
    if nn and re.search(nn, name):
        return False
    for p in rule.get("exclude") or []:
        if fnmatch.fnmatch(rel, str(p)):
            return False
    return True


def classify(name, rel, config):
    rules = config.get("rules") or []
    chapters = config.get("chapters") or {}
    ext = os.path.splitext(name)[1].lower()
    for rule in rules:
        if not rule_matches(rule, name, ext, rel):
            continue
        action = rule.get("action") or {}
        target = action.get("target")
        if not target:
            continue
        rid = rule.get("id", "?")
        target = str(target)
        if "{chapter}" in target:
            chapter = chapter_of(name, chapters, rel)
            if not chapter:
                return {"target": None, "rule": rid,
                        "reason": f"命中规则 {rid}，但判不出章节；请用 --dest 指定目标，或补 [chapters]",
                        "confidence": "low", "severity": rule.get("severity", "warn"),
                        "undetermined": True}
            target = target.replace("{chapter}", chapter)
        if ext == ".md" and action.get("md_to"):
            target = target.rstrip("/") + "/" + str(action["md_to"]).strip("/")
        target = target.strip("/")
        if rule.get("requires_dest"):
            return {"target": None, "rule": rid,
                    "reason": (f"命中规则 {rid}：必须用 --dest 指定具体位置"
                               "（如 教学/试卷与命题/<学年学期>/<考试>/）"),
                    "confidence": "low", "severity": rule.get("severity", "warn"),
                    "requires_dest": True}
        full = f"{target}/{name}" if target else name
        return {"target": full, "rule": rid, "reason": "命中规则",
                "confidence": "high", "severity": rule.get("severity", "warn")}
    return None


def owned_tops(config):
    """有主之树的目录名集合：内置三棵 + 工作区 [owned] 段补充的。"""
    owned = config.get("owned") or {}
    return set(OWNED_TOP_NAMES) | {str(k) for k in owned.keys()}


def owned_hit(rel, config):
    """有主之树改为前缀匹配：条目本身或它下面的整棵子树都算命中。"""
    rel = str(rel).strip("/")
    for name in sorted(owned_tops(config), key=len, reverse=True):
        k = str(name).strip("/")
        if k and (rel == k or rel.startswith(k + "/")):
            return k
    return None


def validate_dest(dest, name, workspace, update=False, exists=os.path.exists):
    """校验显式声明目的地；合法返回 None，否则返回不合法原因。

    update=True 表示声明的是更新已有文件，此时目标已存在同名文件仍算合法。
    """
    raw = str(dest).strip()
    d = raw.replace(os.sep, "/").strip().strip("/")
    if not d:
        return "声明为空"
    if raw.startswith("/") or raw.startswith("\\") or re.match(r"^[A-Za-z]:", d):
        return "声明不能用绝对路径（也不能用盘符）"
    if ":" in d:
        return "声明里不能有冒号"
    if any(part in ("", ".", "..") for part in d.split("/")):
        return "声明里不能有 . 或 .."
    if any(part.startswith(".") for part in d.split("/")):
        return "声明不能指向隐藏目录"
    if workspace and not _inside_workspace(workspace, os.path.join(d, name)):
        return "目标不在工作区内"
    if not update and workspace and exists(os.path.join(workspace, d, name)):
        return f"目标已存在同名文件：{d}/{name}（如要更新请加 --update）"
    return None


def resolve(name, rel, dest, config, workspace="", update=False, exists=os.path.exists,
            specs=None):
    """四步判断去向：显式声明 > 有主之树/已合规 > 名称规则 > 收件箱。"""
    general = config.get("general") or {}
    inbox = str(general.get("inbox", "99-待处理/收件箱")).strip("/")
    if specs is None:
        specs = load_structure(config)
    if not name or name in (".", "..") or "/" in name or "\\" in name:
        return {"action": "inbox", "target": rel, "rule": "非法文件名",
                "reason": "文件名不能为空、不能包含路径分隔符，也不能是 . 或 ..",
                "confidence": "low", "severity": "error", "dest_error": "文件名不合法"}
    if dest:
        reason = validate_dest(dest, name, workspace, update, exists)
        if reason is None:
            d = str(dest).replace(os.sep, "/").strip().strip("/")
            why = "生产方显式声明（--update 更新已有文件）" if update else "生产方显式声明"
            return {"action": "move", "target": f"{d}/{name}", "rule": "声明",
                    "reason": why, "confidence": "high", "severity": "warn"}
        fallback = resolve(name, rel, "", config, workspace, specs=specs)
        fallback["dest_error"] = reason
        fallback["reason"] = f"声明不合法（{reason}），退回规则判断"
        return fallback
    hit = owned_hit(rel, config)
    if hit is not None:
        return {"action": "stay", "target": rel, "rule": "有主之树",
                "reason": f"{hit} 由对应流程自己管理", "confidence": "high",
                "severity": "warn"}
    if specs:
        state, why = structure_eval(rel, specs)
        if state == "ok":
            return {"action": "stay", "target": rel, "rule": "结构规格",
                    "reason": why, "confidence": "high", "severity": "warn"}
    elif structurally_ok(rel):
        return {"action": "stay", "target": rel, "rule": "就地",
                "reason": "已在规范目录结构里", "confidence": "high", "severity": "warn"}
    info = classify(name, rel, config)
    if info is not None:
        if info.get("requires_dest") or info.get("undetermined"):
            return {"action": "inbox", "target": f"{inbox}/{name}",
                    "rule": info.get("rule", "?"), "reason": info.get("reason", ""),
                    "confidence": "low", "severity": info.get("severity", "warn")}
        full = info["target"]
        if workspace and not _inside_workspace(workspace, full):
            return {"action": "inbox", "target": f"{inbox}/{name}",
                    "rule": info.get("rule", "?"),
                    "reason": f"规则目标越出工作区，已拒绝：{full}",
                    "confidence": "low", "severity": "error"}
        return {"action": "move", **info}
    return {"action": "inbox", "target": f"{inbox}/{name}", "rule": "无",
            "reason": "没有命中的规则，建议进收件箱", "confidence": "low",
            "severity": "warn"}


def scan(workspace, config):
    general = config.get("general") or {}
    extra = list(general.get("skip") or [])
    inbox = str(general.get("inbox", "99-待处理/收件箱")).strip("/")
    specs = load_structure(config)
    planned, unknown, in_place = [], [], []
    unknown_details, structure_bad = [], []
    owned_n = struct_ok_n = 0
    for full, rel in walk_files(workspace, extra):
        decision = resolve(os.path.basename(rel), rel, None, config, workspace, specs=specs)
        if decision["action"] == "stay":
            if decision["rule"] == "有主之树":
                owned_n += 1
            else:
                struct_ok_n += 1
            continue
        state, why = structure_eval(rel, specs) if specs else ("ok", "")
        if decision["action"] == "inbox":
            if state == "bad":
                structure_bad.append({"source": rel, "reason": why})
            else:
                unknown.append(rel)
                unknown_details.append({"source": rel, "reason": decision.get("reason", "")})
            continue
        if decision["target"].strip("/") == rel.strip("/"):
            if state == "bad":
                structure_bad.append({"source": rel, "reason": why})
            else:
                in_place.append(rel)
            continue
        st = os.stat(full)
        planned.append({"source": rel, "target": decision["target"].strip("/"),
                        "rule": decision["rule"], "severity": decision["severity"],
                        "size": st.st_size, "mtime": int(st.st_mtime)})
    grouped = {}
    for item in planned:
        grouped.setdefault(item["target"], []).append(item)
    moves, conflicts = [], []
    for target, items in grouped.items():
        if len(items) > 1:
            for it in items:
                conflicts.append({**it, "reason": "本轮重复目标"})
            continue
        it = items[0]
        if os.path.exists(os.path.join(workspace, target)):
            conflicts.append({**it, "reason": "目标已存在"})
        else:
            moves.append(it)
    return {"workspace": workspace, "inbox": inbox, "moves": moves,
            "conflicts": conflicts, "unknown": unknown,
            "unknown_details": unknown_details, "structure_bad": structure_bad,
            "in_place": in_place,
            "counts": {"owned": owned_n, "structure_ok": struct_ok_n,
                       "in_place": len(in_place)},
            "generated_at": dt.datetime.now().isoformat(timespec="seconds")}


def summary_counts(result):
    """报告首行的统一摘要：待移动 / 冲突 / 拿不准 / 结构不合规 / 已在位。"""
    counts = result.get("counts") or {}
    owned = counts.get("owned", 0)
    struct_ok = counts.get("structure_ok", 0)
    in_place = len(result.get("in_place", []))
    return (f"待移动：{len(result['moves'])}　冲突：{len(result['conflicts'])}"
            f"　拿不准：{len(result['unknown'])}　结构不合规：{len(result.get('structure_bad', []))}"
            f"　已在位：{in_place + owned + struct_ok}"
            f"（有主之树 {owned} + 结构合规 {struct_ok}" + (f" + 就地 {in_place}" if in_place else "") + "）")


def render_md(result):
    out = ["# 整理核对报告", "",
           f"- 工作区：{result['workspace']}",
           f"- 时间：{result['generated_at']}",
           f"- {summary_counts(result)}",
           ""]
    if result["moves"]:
        out.append("## 待移动")
        out += [f"- {m['source']} -> {m['target']}（规则 {m['rule']}）" for m in result["moves"]]
        out.append("")
    if result["conflicts"]:
        out.append("## 冲突（只报告，不搬）")
        out += [f"- {c['source']} -> {c['target']}（{c['reason']}）" for c in result["conflicts"]]
        out.append("")
    if result.get("structure_bad"):
        out.append("## 结构不合规（需改规则或放 .organize-ignore，不自动搬）")
        out += [f"- {s['source']}（{s['reason']}）" for s in result["structure_bad"]]
        out.append("")
    if result.get("unknown"):
        out.append("## 拿不准（建议进收件箱）")
        details = {d.get("source"): d.get("reason", "") for d in result.get("unknown_details") or []}
        for u in result["unknown"]:
            why = details.get(u, "")
            out.append(f"- {u}" + (f"（{why}）" if why else ""))
        out.append("")
    return "\n".join(out)

def write_report(workspace, result):
    d = os.path.join(workspace, REPORTS_REL)
    os.makedirs(d, exist_ok=True)
    stamp = dt.datetime.now().strftime("%Y%m%d-%H%M%S-%f")
    base = os.path.join(d, stamp)
    with open(base + ".json", "w", encoding="utf-8") as f:
        json.dump(result, f, ensure_ascii=False, indent=2)
    with open(base + ".md", "w", encoding="utf-8") as f:
        f.write(render_md(result))
    files = sorted(x for x in os.listdir(d) if x[:1].isdigit())
    for old in files[:max(0, len(files) - KEEP_REPORTS * 2)]:
        os.remove(os.path.join(d, old))
    return base + ".json"


def cmd_plan(args, config):
    name = args.name
    rel = (args.dir.replace(os.sep, "/").strip("/") + "/" + name) if args.dir else name
    decision = resolve(name, rel, getattr(args, "dest", ""), config, args.workspace or "",
                       update=getattr(args, "update", False))
    if decision.get("dest_error"):
        eprint(f"声明不合法：{decision['dest_error']}")
    print(f"目标：{decision['target']}")
    print(f"规则：{decision['rule']}")
    print(f"把握度：{decision['confidence']}")
    print(f"理由：{decision['reason']}")
    rc = 1 if decision.get("dest_error") else 0
    if decision.get("confidence") == "low":
        print("提示：把握度低，写文件前请用 --dest 指到确定的位置，或先补规则。")
    specs = load_structure(config)
    if specs:
        tgt = decision["target"]
        if owned_hit(tgt, config) is not None:
            print("规格：有主之树（不设结构约束）")
        else:
            state, why = structure_eval(tgt, specs)
            label = {"ok": "合规", "bad": "不合规", "miss": "未覆盖"}[state]
            print(f"规格：{label}（{why}）")
            if state != "ok":
                print("提示：落点不合规/未覆盖；先补 rules.toml 或 samples.toml，或用 --dest 指到合规位置。")
                rc = 1
    return rc


def cmd_check(args, config):
    result = scan(args.workspace, config)
    print(f"工作区：{args.workspace}")
    print(summary_counts(result))
    for m in result["moves"][:20]:
        print(f"  移动: {m['source']} -> {m['target']}")
    if len(result["moves"]) > 20:
        print(f"  …… 还有 {len(result['moves']) - 20} 条")
    for c in result["conflicts"]:
        print(f"  冲突: {c['source']} -> {c['target']}（{c['reason']}）")
    for s in result.get("structure_bad", [])[:20]:
        print(f"  结构不合规: {s['source']}（{s['reason']}）")
    if len(result.get("structure_bad", [])) > 20:
        print(f"  …… 结构不合规还有 {len(result['structure_bad']) - 20} 条（见报告）")
    details = {d.get("source"): d.get("reason", "") for d in result.get("unknown_details") or []}
    for u in result["unknown"][:20]:
        why = details.get(u, "")
        print(f"  拿不准: {u}" + (f"（{why}）" if why else ""))
    if len(result["unknown"]) > 20:
        print(f"  …… 还有 {len(result['unknown']) - 20} 条")
    if not args.no_report:
        print(f"报告：{write_report(args.workspace, result)}")
    has_error = any(x.get("severity") == "error" for x in result["moves"] + result["conflicts"])
    return 3 if has_error else 0

def _fill_placeholders(target, config):
    """把规则目标里的占位符换成能过结构检查的样本值（只用于 lint 预检）。"""
    chapters = list((config.get("chapters") or {}).keys())
    chapter = chapters[0] if chapters else "未知章节"
    return (str(target).replace("{chapter}", chapter)
            .replace("{学年学期}", "2026-2027学年第一学期")
            .replace("{考试}", "期中"))


def rule_target_problem(rule, specs, config):
    """把规则目标真的按一个样本文件落一次结构检查；不合规返回提示文字，合规返回 None。"""
    action = rule.get("action") or {}
    target = str(action.get("target") or "").strip("/")
    if not target or rule.get("requires_dest"):
        return None
    if owned_hit(target, config) is not None:
        return None
    f = rule.get("filter") or {}
    exts = [str(x).lower() for x in (f.get("ext") or [])] or [".md"]
    for ext in exts:
        t = _fill_placeholders(target, config)
        if ext == ".md" and action.get("md_to"):
            t = t.rstrip("/") + "/" + str(action["md_to"]).strip("/")
        rel = f"{t}/示例文件{ext}" if t else f"示例文件{ext}"
        state, why = structure_eval(rel, specs)
        if state != "ok":
            return (f"路由有、结构不合规：规则 {rule.get('id')} 的 {ext} 样本会落到 {rel}，"
                    f"结构判 {state}（{why}）")
    return None

def structure_lint(config, specs, workspace):
    """结构表交叉检查。返回 (errors, warnings)：errors 会让 lint 判失败。"""
    errors, warnings = [], []
    seen = {}
    for sp in specs:
        segs = sp["segs"]
        holders = [x for x in segs if x.startswith("{") and x.endswith("}")]
        if len(holders) != len(set(holders)):
            errors.append(f"占位符重名：{sp['path']}")
        key = tuple("*" if x.startswith("{") else x for x in segs)
        if key in seen:
            errors.append(f"结构重复：{sp['path']}（与第 {seen[key] + 1} 条同形）")
        seen.setdefault(key, sp["index"])
        if len(segs) <= 1 and len(sp["files"]) >= 2:
            warnings.append(f"结构写太宽：{sp['path']} 只有一层却允许 {len(sp['files'])} 类扩展名，"
                            "可能放行错位")
    # 规则目标要真的能把样本放进去（有主之树、requires_dest 除外）
    for rule in config.get("rules") or []:
        problem = rule_target_problem(rule, specs, config)
        if problem:
            warnings.append(problem)
    return errors, warnings


def cmd_lint(args, config):
    """规则体检：用样本文件名跑一遍，找出误判、多规则争抢与拿不准，并交叉检查结构表。"""
    data = read_toml(os.path.join(args.workspace, SAMPLES_REL), "样本清单")
    samples = data.get("samples") or []
    specs = load_structure(config)
    rules = config.get("rules") or []
    ok = fail = grabbed = stay_ok = stay_fail = 0
    for s in samples:
        fn = os.path.basename(str(s.get("file", "")))
        d = str(s.get("dir", "")).replace(os.sep, "/").strip("/")
        rel = (d + "/" + fn) if d else fn
        if str(s.get("state", "")).strip().lower() == "stay":
            state, why = structure_eval(rel, specs)
            if state == "ok":
                stay_ok += 1
            else:
                stay_fail += 1
                print(f"FAIL[stay]：{rel} 期望就地合规，实际 {state}（{why}）")
            continue
        expect = str(s.get("expect", "")).replace(os.sep, "/").strip("/")
        declared = str(s.get("dest", "")).replace(os.sep, "/").strip("/")
        probe = (lambda _p: True) if s.get("dest_exists") else os.path.exists
        decision = resolve(fn, rel, declared, config, args.workspace,
                           update=bool(s.get("update")), exists=probe, specs=specs)
        actual = os.path.dirname(decision["target"]).strip("/")
        ext = os.path.splitext(fn)[1].lower()
        hits = [r.get("id", "?") for r in rules if rule_matches(r, fn, ext, rel)]
        if len(hits) > 1:
            targets = {str((r.get("action") or {}).get("target", "")) for r in rules
                       if r.get("id") in hits}
            if len(targets) > 1:
                grabbed += 1
                print(f"争抢：{rel} 同时命中 {'、'.join(hits)}")
        if actual == expect:
            ok += 1
        else:
            fail += 1
            print(f"FAIL：{rel}（声明 {declared or '无'}）"
                  f"期望 {expect or '根级'}，实际 {actual or '根级'}")
    errors, warnings = structure_lint(config, specs, args.workspace)
    for w in warnings:
        print(f"提示：{w}")
    for e in errors:
        print(f"结构错误：{e}")
    if not specs:
        print("结构规格：未启用（没有 [structure] 段，走原来的硬编码判断）")
    else:
        print(f"结构规格：{len(specs)} 条，交叉检查错误 {len(errors)}，提示 {len(warnings)}")
    print(f"lint：样本 {len(samples)} 条，通过 {ok}，不符 {fail}，多规则争抢 {grabbed}；"
          f"结构样例就地 {stay_ok}，不符 {stay_fail}")
    return 1 if (fail or grabbed or stay_fail or errors) else 0


def _write_json(path, data):
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)
    os.replace(tmp, path)


def _read_json(path):
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def _prune_emptied(workspace, sources):
    """只删本次搬空的目录（及其空上级），不再全工作区扫。"""
    cand = set()
    for rel in sources:
        d = os.path.dirname(str(rel).replace("\\", "/"))
        while d:
            cand.add(d)
            d = os.path.dirname(d)
    for d in sorted(cand, key=lambda x: (-x.count("/"), x)):
        if not _inside_workspace(workspace, d):
            continue
        full = os.path.join(workspace, d.replace("/", os.sep))
        try:
            if os.path.isdir(full) and not os.listdir(full):
                os.rmdir(full)
                print(f"  已删除空目录: {d}")
        except OSError:
            pass


def cmd_apply(args, config):
    workspace = args.workspace
    lock = os.path.join(workspace, LOCK_REL)
    if os.path.exists(lock):
        eprint(f"错误：已有搬运锁：{lock}（可能有另一个会话在搬，或上次异常退出；确认后可手动删除）")
        return 2
    if args.dry_run:
        result = scan(workspace, config)
        print(f"演习：准备搬 {len(result['moves'])} 个，冲突 {len(result['conflicts'])} 个（未改动任何文件）")
        for m in result["moves"]:
            print(f"  将会移动: {m['source']} -> {m['target']}")
        return 0
    if not args.from_report:
        eprint("错误：apply 需要 --dry-run 或 --from-report <报告.json>")
        return 2
    try:
        result = _read_json(args.from_report)
    except Exception as ex:
        eprint(f"错误：报告无法读取：{args.from_report}：{ex}")
        return 2
    report_ws = result.get("workspace")
    if not report_ws or _norm_path(report_ws) != _norm_path(workspace):
        eprint(f"错误：报告的工作区与本工作区不一致：{report_ws}")
        return 2
    moves = result.get("moves") or []
    for m in moves:
        src_rel = str(m.get("source", ""))
        dst_rel = str(m.get("target", ""))
        if (not src_rel or not dst_rel
                or not _inside_workspace(workspace, src_rel)
                or not _inside_workspace(workspace, dst_rel)):
            eprint(f"错误：报告里的路径越出工作区：{src_rel} -> {dst_rel}")
            return 2
        src = os.path.join(workspace, src_rel)
        dst = os.path.join(workspace, dst_rel)
        if not os.path.isfile(src):
            eprint(f"错误：报告过期，源文件不存在：{m['source']}")
            return 2
        if os.path.exists(dst):
            eprint(f"错误：报告过期，目标已存在：{m['target']}")
            return 2
        st = os.stat(src)
        if st.st_size != m.get("size") or int(st.st_mtime) != m.get("mtime"):
            eprint(f"错误：报告过期，文件已变化：{m['source']}")
            return 2
    if not moves:
        print("整理完成：移动 0 个")
        return 0
    os.makedirs(os.path.dirname(lock), exist_ok=True)
    with open(lock, "w", encoding="utf-8") as f:
        f.write(f"{os.getpid()} {dt.datetime.now().isoformat(timespec='seconds')}")
    jdir = os.path.join(workspace, JOURNAL_REL)
    bdir = os.path.join(jdir, "batches")
    os.makedirs(bdir, exist_ok=True)
    batch_id = dt.datetime.now().strftime("%Y%m%d-%H%M%S-%f")
    batch_path = os.path.join(bdir, batch_id + ".json")
    batch = {"id": batch_id, "workspace": workspace,
             "started_at": dt.datetime.now().isoformat(timespec="seconds"),
             "records": []}
    _write_json(batch_path, batch)
    last_path = os.path.join(jdir, "last.json")
    journal = os.path.join(jdir, dt.datetime.now().strftime("%Y%m%d") + ".jsonl")
    done = batch["records"]
    try:
        for m in moves:
            src = os.path.join(workspace, m["source"])
            dst = os.path.join(workspace, m["target"])
            os.makedirs(os.path.dirname(dst), exist_ok=True)
            shutil.move(src, dst)
            rec = {**m, "time": dt.datetime.now().isoformat(timespec="seconds"), "ok": True}
            done.append(rec)
            _write_json(batch_path, batch)
            _write_json(last_path, done)
            with open(journal, "a", encoding="utf-8") as f:
                f.write(json.dumps(rec, ensure_ascii=False) + "\n")
            print(f"  已移动: {m['source']} -> {m['target']}")
        if args.prune_empty:
            _prune_emptied(workspace, [m["source"] for m in done])
        print(f"整理完成：移动 {len(done)} 个；批次 {batch_id}（撤回：undo --batch {batch_id}）")
        return 0
    except Exception as ex:
        eprint(f"错误：搬运中断，已移动 {len(done)} 个；可用 undo --batch {batch_id} 撤回：{ex}")
        return 1
    finally:
        if os.path.exists(lock):
            os.remove(lock)


def cmd_undo(args, config):
    workspace = args.workspace
    jdir = os.path.join(workspace, JOURNAL_REL)
    last = os.path.join(jdir, "last.json")
    batch = None
    batch_path = ""
    batch_id = getattr(args, "batch", "") or ""
    if batch_id:
        batch_path = os.path.join(jdir, "batches", batch_id + ".json")
        if not os.path.isfile(batch_path):
            eprint(f"错误：找不到批次记录：{batch_id}")
            return 2
        try:
            batch = _read_json(batch_path)
        except Exception as ex:
            eprint(f"错误：批次记录无法读取：{ex}")
            return 2
        records = batch.get("records") or []
    else:
        if not os.path.isfile(last):
            eprint("错误：没有可撤回的记录（找不到 last.json）")
            return 2
        try:
            records = _read_json(last)
        except Exception as ex:
            eprint(f"错误：撤回记录无法读取：{ex}")
            return 2
    if not records:
        eprint("错误：记录里没有可撤回的移动")
        return 2
    for r in records:
        if (not _inside_workspace(workspace, r.get("target", ""))
                or not _inside_workspace(workspace, r.get("source", ""))):
            eprint(f"错误：记录里的路径越出工作区：{r.get('target')}")
            return 2
        dst = os.path.join(workspace, r["target"])
        src = os.path.join(workspace, r["source"])
        if not os.path.isfile(dst):
            eprint(f"错误：目标不存在，无法撤回：{r['target']}")
            return 2
        if os.path.exists(src):
            eprint(f"错误：原位置已被占用，无法撤回：{r['source']}")
            return 2
    for r in reversed(records):
        shutil.move(os.path.join(workspace, r["target"]), os.path.join(workspace, r["source"]))
        print(f"  已撤回: {r['target']} -> {r['source']}")
    if batch is not None:
        batch["undone_at"] = dt.datetime.now().isoformat(timespec="seconds")
        _write_json(batch_path, batch)
    if os.path.isfile(last):
        try:
            current = _read_json(last)
        except Exception:
            current = None
        if batch is None or current == records:
            os.remove(last)
    print(f"撤回完成：{len(records)} 个")
    return 0


def cmd_archive(args, config):
    workspace = args.workspace
    base = os.path.abspath(workspace)
    d = os.path.abspath(os.path.join(workspace, args.dir))
    if not d.startswith(base + os.sep) or not os.path.isdir(d):
        eprint(f"错误：目录不存在或不在工作区内：{args.dir}")
        return 2
    rel = os.path.relpath(d, base).replace(os.sep, "/")
    if rel.startswith(".organize/") or rel == ".organize" or "/" not in rel:
        eprint("错误：只能归档工作区内的子目录（不能是工作区根、顶层分区或 .organize）")
        return 2
    marker = os.path.join(d, ".archived")
    if os.path.exists(marker):
        eprint(f"错误：这个目录已经有 .archived 标记：{rel}")
        return 2
    text = f"归档原因：{args.reason}\n归档日期：{dt.date.today().isoformat()}\n"
    with open(marker, "w", encoding="utf-8") as f:
        f.write(text)
    print(f"已归档标记：{os.path.relpath(marker, workspace)}")
    return 0

def cmd_selftest(args, config):
    general = config.get("general") or {}
    inbox = str(general.get("inbox", "99-待处理/收件箱")).strip("/")
    ok = fail = 0
    for rule in config.get("rules") or []:
        for ex in rule.get("examples") or []:
            fn = str(ex.get("file", ""))
            expected = str(ex.get("to", "")).strip("/")
            info = classify(os.path.basename(fn), fn, config)
            target = info.get("target") if info else None
            actual = (os.path.dirname(target) if target else inbox).strip("/")
            if actual == expected:
                ok += 1
            else:
                fail += 1
                print(f"FAIL [{rule.get('id')}] {fn}：期望 {expected}，实际 {actual}")
    print(f"selftest：通过 {ok}，失败 {fail}")
    return 1 if fail else 0


def cmd_validate(args, entries):
    print(f"注册表条目数：{len(entries)}")
    for e in entries:
        print(f"- {e.get('name')}：kind={e.get('kind')} enabled={e.get('enabled')} path={e.get('path')}")
    if args.workspace:
        path, entry = admit(entries, args.workspace)
        print(f"准入：通过（{path}，kind={entry.get('kind')}）")
    return 0


def cmd_dsh_official(args, config):
    general = config.get("general") or {}
    extra = list(general.get("skip") or [])
    missing = []
    for n in OFFICIAL_DSH_NAMES:
        covered = (n.startswith(".") or n in SKIP_DIR_NAMES or n in SKIP_FILE_NAMES
                   or n.endswith(SKIP_DIR_SUFFIXES) or n.endswith(SKIP_FILE_SUFFIXES)
                   or any(fnmatch.fnmatch(n, p) for p in extra))
        if not covered:
            missing.append(n)
    print(f"DSH 官方名 {len(OFFICIAL_DSH_NAMES)} 个，已覆盖 {len(OFFICIAL_DSH_NAMES) - len(missing)} 个")
    if missing:
        print("需补：" + "、".join(missing))
        return 1
    print("跳过清单已覆盖全部官方名。")
    return 0


def add_common(sp):
    sp.add_argument("--workspace")
    sp.add_argument("--registry", default=DEFAULT_REGISTRY)


def main(argv=None):
    argv = list(sys.argv[1:] if argv is None else argv)
    subs = {"plan", "check", "lint", "apply", "undo", "archive", "selftest",
            "validate", "dsh-official"}
    if argv and argv[0] not in subs:
        if "--check" in argv:
            argv = ["check"] + [a for a in argv if a != "--check"]
        elif "--apply" in argv:
            argv = ["apply"] + [a for a in argv if a != "--apply"]
    parser = argparse.ArgumentParser(description="工作文件自动整理引擎 v5.3")
    common = argparse.ArgumentParser(add_help=False)
    add_common(common)
    sub = parser.add_subparsers(dest="cmd")
    sp = sub.add_parser("plan", parents=[common]); sp.add_argument("--name", required=True)
    sp.add_argument("--dir", default=""); sp.add_argument("--dest", default="")
    sp.add_argument("--update", action="store_true",
                    help="声明的是更新已有文件：目标已有同名文件也算合法")
    sc = sub.add_parser("check", parents=[common]); sc.add_argument("--no-report", action="store_true")
    sub.add_parser("lint", parents=[common])
    sa = sub.add_parser("apply", parents=[common])
    sa.add_argument("--dry-run", action="store_true"); sa.add_argument("--from-report", default="")
    sa.add_argument("--prune-empty", action="store_true")
    su = sub.add_parser("undo", parents=[common]); su.add_argument("--batch", default="",
        help="撤回指定批次的移动（批次号在 apply 输出里）")
    sr = sub.add_parser("archive", parents=[common]); sr.add_argument("dir"); sr.add_argument("--reason", default="未说明")
    sub.add_parser("selftest", parents=[common])
    sub.add_parser("validate", parents=[common])
    sub.add_parser("dsh-official", parents=[common])
    args = parser.parse_args(argv)
    if not args.cmd:
        parser.print_help()
        return 2
    entries = load_registry(args.registry)
    if args.cmd == "validate":
        return cmd_validate(args, entries)
    if args.cmd == "dsh-official":
        ws = args.workspace or next((e.get("path") for e in entries
                                     if e.get("kind") == "documents" and e.get("enabled")), None)
        config = load_rules(admit(entries, ws)[0])
        return cmd_dsh_official(args, config)
    workspace, _entry = admit(entries, args.workspace)
    args.workspace = workspace
    config = load_rules(workspace)
    if args.cmd == "plan":
        return cmd_plan(args, config)
    if args.cmd == "check":
        return cmd_check(args, config)
    if args.cmd == "lint":
        return cmd_lint(args, config)
    if args.cmd == "apply":
        return cmd_apply(args, config)
    if args.cmd == "undo":
        return cmd_undo(args, config)
    if args.cmd == "archive":
        return cmd_archive(args, config)
    if args.cmd == "selftest":
        return cmd_selftest(args, config)
    parser.print_help()
    return 2


if __name__ == "__main__":
    sys.exit(main())
