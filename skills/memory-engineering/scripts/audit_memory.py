# /// script
# requires-python = ">=3.10"
# dependencies = []
# ///
"""唯讀的長期記憶體檢。

盤點 auto memory 目錄、專案 CLAUDE.md 與 episodic 教訓檔，輸出一份 JSON 體檢結果到 stdout。
本 script 只列「候選」（重複、過期、可升級），真偽由呼叫它的 skill 判定；
它絕不寫入、刪除或移動任何檔案。

Exit code：0 = 體檢完成（不論有無發現）；2 = 輸入路徑不存在或參數錯誤。
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import subprocess
import sys
from datetime import date
from itertools import combinations
from pathlib import Path
from typing import Any

TEMPORAL_WORDS = ("目前", "暫時", "待", "TODO", "下次", "known gap")
PROMOTED_MARKERS = ("已升級", "promoted", "已處理")
BACKUP_DIR_NAMES = {"backup", "backups"}
INDEX_FILE = "MEMORY.md"
JACCARD_THRESHOLD = 0.6

DATE_RE = re.compile(r"(?<!\d)(\d{4})-(\d{2})-(\d{2})(?!\d)")
BACKTICK_RE = re.compile(r"`([^`\n]+)`")
MDLINK_RE = re.compile(r"\[[^\]\n]*\]\(([^)\s]+)\)")
INDEX_LINE_RE = re.compile(r"^\s*[-*]\s+\[([^\]]+)\]\(([^)\s]+)\)")
FUNC_RE = re.compile(r"^([A-Za-z_][A-Za-z0-9_.]*)\(\)$")
EXT_RE = re.compile(r"\.[A-Za-z][A-Za-z0-9]{0,7}$")
LINE_SUFFIX_RE = re.compile(r":\d+(?:-\d+)?$")
SKILL_RE = re.compile(
    r"(?<![A-Za-z0-9_.\-/])/([a-z0-9][a-z0-9-]{1,63})(?![A-Za-z0-9_.\-/])"
)
CJK_RE = re.compile(r"[㐀-鿿豈-﫿]+")
WORD_RE = re.compile(r"[a-z0-9_]+")
FENCE_RE = re.compile(r"^\s*(```|~~~)")
NON_PATH_CHARS = set("$<>{}*|\"' \t")


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="唯讀體檢長期記憶：失效引用、重複候選、過期候選、索引不一致、可升級的教訓群。"
    )
    parser.add_argument("--memory-dir", action="append", default=[], help="auto memory 目錄（可重複）")
    parser.add_argument("--claude-md", action="append", default=[], help="CLAUDE.md 檔案（可重複）")
    parser.add_argument("--lessons", action="append", default=[], help="episodic 教訓檔（可重複）")
    parser.add_argument("--project-root", default=".", help="解析相對路徑與函式名引用的基準目錄")
    parser.add_argument("--today", default=None, help="今天日期 YYYY-MM-DD（預設系統今天，測試用）")
    parser.add_argument("--stale-days", type=int, default=180, help="過期天數門檻（預設 180）")
    parser.add_argument("--promote-threshold", type=int, default=3, help="教訓升級門檻 N（預設 3）")
    return parser.parse_args(argv)


def fail(message: str) -> int:
    print(message, file=sys.stderr)
    return 2


def read_text(path: Path) -> str:
    return path.read_text(encoding="utf-8", errors="replace")


def split_frontmatter(text: str) -> tuple[dict[str, Any], str, int]:
    """回傳 (frontmatter, 內文, 內文起始行號)。只支援一層巢狀的簡易 YAML。"""
    lines = text.splitlines()
    if not lines or lines[0].strip() != "---":
        return {}, text, 1
    for end in range(1, len(lines)):
        if lines[end].strip() == "---":
            break
    else:
        return {}, text, 1
    data: dict[str, Any] = {}
    parent: str | None = None
    for raw in lines[1:end]:
        if not raw.strip() or raw.lstrip().startswith("#"):
            continue
        indented = raw.startswith((" ", "\t"))
        key, sep, value = raw.strip().partition(":")
        if not sep:
            continue
        value = value.strip().strip("\"'")
        if indented and parent is not None:
            data.setdefault(parent, {})
            if isinstance(data[parent], dict):
                data[parent][key.strip()] = value
            continue
        key = key.strip()
        if value:
            data[key] = value
            parent = None
        else:
            data[key] = {}
            parent = key
    body = "\n".join(lines[end + 1 :])
    return data, body, end + 2


def split_sections(text: str, start_line: int = 1) -> tuple[str, list[dict[str, Any]]]:
    """以 `## ` 標題切分（忽略 fenced code block 內的標題），回傳 (前言, 各節)。"""
    preamble: list[str] = []
    sections: list[dict[str, Any]] = []
    in_fence = False
    current: dict[str, Any] | None = None
    for offset, line in enumerate(text.splitlines()):
        if FENCE_RE.match(line):
            in_fence = not in_fence
        if not in_fence and line.startswith("## "):
            current = {"title": line[3:].strip(), "lines": [], "line": start_line + offset}
            sections.append(current)
            continue
        if current is None:
            preamble.append(line)
        else:
            current["lines"].append(line)
    for section in sections:
        section["body"] = "\n".join(section.pop("lines"))
    return "\n".join(preamble), sections


def title_tokens(title: str) -> set[str]:
    """標題去掉日期與升級標記後切 token：英數取單字，中日韓文取相鄰兩字。"""
    cleaned = DATE_RE.sub(" ", title).lower()
    for marker in PROMOTED_MARKERS:
        cleaned = cleaned.replace(marker.lower(), " ")
    tokens = {word for word in WORD_RE.findall(cleaned) if len(word) >= 2}
    for run in CJK_RE.findall(cleaned):
        if len(run) == 1:
            tokens.add(run)
        else:
            tokens.update(run[i : i + 2] for i in range(len(run) - 1))
    return tokens


def jaccard(a: set[str], b: set[str]) -> float:
    if not a or not b:
        return 0.0
    return len(a & b) / len(a | b)


def looks_like_path(candidate: str) -> bool:
    if not candidate or any(ch in NON_PATH_CHARS for ch in candidate):
        return False
    lowered = candidate.lower()
    if lowered.startswith(("http://", "https://", "mailto:", "#")):
        return False
    return "/" in candidate or bool(EXT_RE.search(candidate))


def normalize_ref(candidate: str) -> str:
    ref = candidate.split("#", 1)[0]
    ref = LINE_SUFFIX_RE.sub("", ref)
    if ref.startswith("./"):
        ref = ref[2:]
    return ref


def extract_refs(body: str) -> tuple[list[tuple[str, int]], list[tuple[str, int]]]:
    """回傳 (路徑引用, 函式名引用)，各為 (字串, 內文相對行號)。"""
    paths: list[tuple[str, int]] = []
    funcs: list[tuple[str, int]] = []
    for lineno, line in enumerate(body.splitlines()):
        for match in BACKTICK_RE.finditer(line):
            value = match.group(1).strip()
            func = FUNC_RE.match(value)
            if func:
                funcs.append((func.group(1), lineno))
            elif looks_like_path(value):
                paths.append((normalize_ref(value), lineno))
        for match in MDLINK_RE.finditer(line):
            value = match.group(1).strip()
            if looks_like_path(value):
                paths.append((normalize_ref(value), lineno))
    return paths, funcs


def entry_entities(entry: dict[str, Any]) -> set[tuple[str, str]]:
    entities: set[tuple[str, str]] = {("path", ref) for ref, _ in entry["path_refs"] if ref}
    entities.update(("skill", name) for name in SKILL_RE.findall(entry["body"]))
    if entry.get("fm_name"):
        entities.add(("name", entry["fm_name"]))
    return entities


def is_backup_path(path: Path) -> bool:
    return any(part.lower() in BACKUP_DIR_NAMES for part in path.resolve().parts)


def git_tracked(path: Path) -> tuple[bool | None, str]:
    """回傳 (是否 git 追蹤, 說明)；None 表示無法判定。只執行唯讀的 git 查詢。"""
    parent = path.resolve().parent
    try:
        inside = subprocess.run(
            ["git", "-C", str(parent), "rev-parse", "--is-inside-work-tree"],
            capture_output=True,
            text=True,
            check=False,
        )
    except OSError:
        return None, "找不到 git，無法判定是否被追蹤"
    if inside.returncode != 0 or inside.stdout.strip() != "true":
        return False, "不在 git 工作樹內"
    tracked = subprocess.run(
        ["git", "-C", str(parent), "ls-files", "--error-unmatch", path.name],
        capture_output=True,
        text=True,
        check=False,
    )
    if tracked.returncode == 0:
        return True, "git ls-files --error-unmatch 命中：git 追蹤的團隊檔案"
    return False, "git ls-files --error-unmatch 未命中：未被 git 追蹤"


def classify_source(path: Path, kind: str) -> dict[str, Any]:
    """產出 sources[] 的一列；red_zone 是 skill 在動手前核對用的機械判定。"""
    source: dict[str, Any] = {"path": str(path), "type": kind}
    if is_backup_path(path):
        source.update(red_zone=True, reason="位於使用者備份目錄，一律不刪不改")
        return source
    if kind == "claude_md":
        tracked, why = git_tracked(path)
        if tracked is None:
            source.update(red_zone=True, reason=f"{why}，保守視為紅區")
        else:
            source.update(red_zone=tracked, reason=why)
    elif kind == "lessons":
        source.update(
            red_zone=True,
            append_allowed=True,
            reason="append-only 教訓檔：既有條目屬紅區，檔尾追加新條目不屬紅區",
        )
    elif kind == "memory_index":
        source.update(red_zone=False, reason="auto memory 索引檔，非 git 追蹤的團隊檔案")
    else:
        source.update(red_zone=False, reason="auto memory 記憶檔，非 git 追蹤的團隊檔案")
    return source


def make_entry(kind: str, path: Path, title: str, body: str, line: int, fm: dict[str, Any]) -> dict[str, Any]:
    path_refs, func_refs = extract_refs(body)
    metadata = fm.get("metadata")
    entry = {
        "kind": kind,
        "file": str(path),
        "title": title,
        "body": body,
        "line": line,
        "fm_name": fm.get("name") if isinstance(fm.get("name"), str) else None,
        "modified": metadata.get("modified") if isinstance(metadata, dict) else None,
        "path_refs": path_refs,
        "func_refs": func_refs,
    }
    entry["tokens"] = title_tokens(title)
    entry["entities"] = entry_entities(entry)
    return entry


def parse_index(index_path: Path) -> list[dict[str, Any]]:
    items = []
    for lineno, line in enumerate(read_text(index_path).splitlines(), start=1):
        match = INDEX_LINE_RE.match(line)
        if match:
            items.append({"title": match.group(1).strip(), "target": match.group(2).strip(), "line": lineno})
    return items


def collect_memory_dir(memory_dir: Path, sources: list, entries: list, mismatches: list) -> None:
    index_path = memory_dir / INDEX_FILE
    index_titles: dict[str, str] = {}
    indexed: set[str] = set()
    if index_path.is_file():
        sources.append(classify_source(index_path, "memory_index"))
        for item in parse_index(index_path):
            target = normalize_ref(item["target"])
            indexed.add(target)
            index_titles[target] = item["title"]
            if not (memory_dir / target).is_file():
                mismatches.append(
                    {
                        "type": "missing_file",
                        "index": str(index_path),
                        "line": item["line"],
                        "target": target,
                        "title": item["title"],
                    }
                )
    else:
        mismatches.append({"type": "missing_index", "index": str(index_path), "target": INDEX_FILE})

    for md in sorted(memory_dir.glob("*.md")):
        if md.name == INDEX_FILE:
            continue
        sources.append(classify_source(md, "memory"))
        if index_path.is_file() and md.name not in indexed:
            mismatches.append({"type": "unindexed_file", "index": str(index_path), "target": md.name})
        fm, body, body_line = split_frontmatter(read_text(md))
        heading = next((l[2:].strip() for l in body.splitlines() if l.startswith("# ")), None)
        title = fm.get("name") if isinstance(fm.get("name"), str) else None
        title = title or index_titles.get(md.name) or heading or md.stem
        entries.append(make_entry("memory", md, title, body, body_line, fm))


def collect_claude_md(path: Path, sources: list, entries: list) -> None:
    sources.append(classify_source(path, "claude_md"))
    _, body, body_line = split_frontmatter(read_text(path))
    preamble, sections = split_sections(body, body_line)
    if preamble.strip():
        heading = next((l[2:].strip() for l in preamble.splitlines() if l.startswith("# ")), path.name)
        entries.append(make_entry("claude_md", path, heading, preamble, body_line, {}))
    for section in sections:
        entries.append(make_entry("claude_md", path, section["title"], section["body"], section["line"], {}))


def fingerprint(text: str) -> str:
    """條目指紋：去掉尾端空白後取 sha256，讓檔尾追加新條目不會改變前一條的指紋。"""
    return hashlib.sha256(text.rstrip().encode("utf-8", "surrogateescape")).hexdigest()


def collect_lessons(path: Path, sources: list, lessons: list) -> None:
    source = classify_source(path, "lessons")
    preamble, sections = split_sections(read_text(path))
    # 舊條目原文基準：Phase 5 以同一組指紋逐條比對，確認舊條目未變、新內容只在檔尾。
    source["preamble_sha256"] = fingerprint(preamble)
    source["entry_fingerprints"] = [
        {"line": s["line"], "title": s["title"], "sha256": fingerprint(f"{s['title']}\n{s['body']}")}
        for s in sections
    ]
    sources.append(source)
    for section in sections:
        entry = make_entry("lessons", path, section["title"], section["body"], section["line"], {})
        text = f"{section['title']}\n{section['body']}".lower()
        entry["promoted"] = any(marker.lower() in text for marker in PROMOTED_MARKERS)
        lessons.append(entry)


def function_exists(name: str, project_root: Path, cache: dict[str, bool]) -> bool:
    if name in cache:
        return cache[name]
    bare = name.rsplit(".", 1)[-1]
    found = False
    for path in project_root.rglob("*"):
        if not path.is_file() or ".git" in path.parts:
            continue
        try:
            if path.stat().st_size > 2_000_000:
                continue
            if bare in path.read_text(encoding="utf-8", errors="ignore"):
                found = True
                break
        except OSError:
            continue
    cache[name] = found
    return found


def check_broken_refs(entries: list, project_root: Path) -> list[dict[str, Any]]:
    """相對路徑先以 --project-root 解析，找不到再以條目所在目錄解析（記憶檔互相連結的情形）。"""
    results = []
    cache: dict[str, bool] = {}
    for entry in entries:
        file_dir = Path(entry["file"]).parent
        for ref, offset in entry["path_refs"]:
            if not ref:
                continue
            expanded = Path(ref).expanduser()
            if expanded.is_absolute():
                exists = expanded.exists()
            else:
                exists = (project_root / expanded).exists() or (file_dir / expanded).exists()
            if not exists:
                results.append(
                    {
                        "file": entry["file"],
                        "line": entry["line"] + offset,
                        "entry": entry["title"],
                        "ref": ref,
                        "kind": "path",
                        "confidence": "high",
                    }
                )
        for name, offset in entry["func_refs"]:
            if not function_exists(name, project_root, cache):
                results.append(
                    {
                        "file": entry["file"],
                        "line": entry["line"] + offset,
                        "entry": entry["title"],
                        "ref": f"{name}()",
                        "kind": "function",
                        "confidence": "low",
                    }
                )
    return results


def similarity_reasons(a: dict[str, Any], b: dict[str, Any]) -> list[str]:
    reasons = []
    for kind, value in sorted(a["entities"] & b["entities"]):
        label = {"path": "同一路徑", "skill": "同一 skill 名", "name": "frontmatter name 相同"}[kind]
        reasons.append(f"{label}: {value}")
    score = jaccard(a["tokens"], b["tokens"])
    if score >= JACCARD_THRESHOLD:
        reasons.append(f"標題 token Jaccard = {score:.2f}")
    return reasons


def check_duplicates(entries: list) -> list[dict[str, Any]]:
    results = []
    for a, b in combinations(entries, 2):
        reasons = similarity_reasons(a, b)
        if reasons:
            results.append(
                {
                    "a": {"file": a["file"], "line": a["line"], "entry": a["title"]},
                    "b": {"file": b["file"], "line": b["line"], "entry": b["title"]},
                    "reason": "；".join(reasons),
                }
            )
    return results


def parse_date(value: str) -> date | None:
    match = DATE_RE.search(value or "")
    if not match:
        return None
    try:
        return date(int(match.group(1)), int(match.group(2)), int(match.group(3)))
    except ValueError:
        return None


def check_stale(entries: list, today: date, stale_days: int) -> list[dict[str, Any]]:
    """取條目內最新的日期判斷年齡；只有日期舊而沒有時效字眼的歷史紀錄不列入。"""
    results = []
    for entry in entries:
        dates = [d for d in (parse_date(m.group(0)) for m in DATE_RE.finditer(entry["body"])) if d]
        modified = parse_date(entry["modified"]) if entry["modified"] else None
        if modified:
            dates.append(modified)
        if not dates:
            continue
        latest = max(dates)
        age = (today - latest).days
        if age <= stale_days:
            continue
        text = f"{entry['title']}\n{entry['body']}".lower()
        words = [w for w in TEMPORAL_WORDS if w.lower() in text]
        if not words:
            continue
        results.append(
            {
                "file": entry["file"],
                "line": entry["line"],
                "entry": entry["title"],
                "latest_date": latest.isoformat(),
                "age_days": age,
                "temporal_words": words,
            }
        )
    return results


def group_lessons(lessons: list) -> list[list[int]]:
    parent = list(range(len(lessons)))

    def find(i: int) -> int:
        while parent[i] != i:
            parent[i] = parent[parent[i]]
            i = parent[i]
        return i

    for i, j in combinations(range(len(lessons)), 2):
        if similarity_reasons(lessons[i], lessons[j]):
            parent[find(i)] = find(j)
    groups: dict[int, list[int]] = {}
    for i in range(len(lessons)):
        groups.setdefault(find(i), []).append(i)
    return list(groups.values())


def check_promote(lessons: list, threshold: int) -> tuple[list[dict[str, Any]], set[int]]:
    """回傳 (可升級群, 已處理群的成員索引)。

    append-only 教訓檔不能改寫舊條目，所以升級後是在檔尾追加一筆沿用原標題、帶「已升級」標記的紀錄；
    同群只要有一筆帶標記，整群就視為已處理，不再列為可升級，也不計入待處理數。
    """
    results = []
    handled: set[int] = set()
    for members in group_lessons(lessons):
        if any(lessons[i]["promoted"] for i in members):
            handled.update(members)
            continue
        if len(members) >= threshold:
            results.append(
                {
                    "size": len(members),
                    "file": lessons[members[0]]["file"],
                    "entries": [{"line": lessons[i]["line"], "entry": lessons[i]["title"]} for i in members],
                }
            )
    return results, handled


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    if args.stale_days < 0 or args.promote_threshold < 1:
        return fail("--stale-days 必須 >= 0，--promote-threshold 必須 >= 1")
    if args.today:
        today = parse_date(args.today)
        if today is None or not re.fullmatch(r"\d{4}-\d{2}-\d{2}", args.today):
            return fail(f"--today 格式錯誤（需要 YYYY-MM-DD）：{args.today}")
    else:
        today = date.today()
    if not (args.memory_dir or args.claude_md or args.lessons):
        return fail("至少要提供一個 --memory-dir、--claude-md 或 --lessons")

    project_root = Path(args.project_root).expanduser()
    if not project_root.is_dir():
        return fail(f"--project-root 不存在或不是目錄：{project_root}")
    memory_dirs = [Path(p).expanduser() for p in args.memory_dir]
    claude_mds = [Path(p).expanduser() for p in args.claude_md]
    lessons_files = [Path(p).expanduser() for p in args.lessons]
    for path in memory_dirs:
        if not path.is_dir():
            return fail(f"--memory-dir 不存在或不是目錄：{path}")
    for path in claude_mds + lessons_files:
        if not path.is_file():
            return fail(f"輸入檔不存在：{path}")

    sources: list[dict[str, Any]] = []
    entries: list[dict[str, Any]] = []
    lessons: list[dict[str, Any]] = []
    mismatches: list[dict[str, Any]] = []
    for path in memory_dirs:
        collect_memory_dir(path, sources, entries, mismatches)
    for path in claude_mds:
        collect_claude_md(path, sources, entries)
    for path in lessons_files:
        collect_lessons(path, sources, lessons)

    broken = check_broken_refs(entries + lessons, project_root)
    duplicates = check_duplicates(entries)
    stale = check_stale(entries, today, args.stale_days)
    promote, handled = check_promote(lessons, args.promote_threshold)
    pending = sum(1 for i, lesson in enumerate(lessons) if not lesson["promoted"] and i not in handled)
    pending_threshold = args.promote_threshold * 5

    report = {
        "today": today.isoformat(),
        "sources": sources,
        "broken_refs": broken,
        "duplicate_candidates": duplicates,
        "stale_candidates": stale,
        "index_mismatch": mismatches,
        "promote_candidates": promote,
        "pending_lessons": {
            "count": pending,
            "threshold": pending_threshold,
            "threshold_exceeded": pending >= pending_threshold,
        },
        "summary": {
            "sources": len(sources),
            "red_zone_sources": sum(1 for s in sources if s["red_zone"]),
            "entries": len(entries),
            "lessons": len(lessons),
            "broken_refs": len(broken),
            "duplicate_candidates": len(duplicates),
            "stale_candidates": len(stale),
            "index_mismatch": len(mismatches),
            "promote_candidates": len(promote),
            "pending_lessons": pending,
        },
    }
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
