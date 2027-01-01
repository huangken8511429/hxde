# /// script
# requires-python = ">=3.10"
# dependencies = []
# ///
"""extract_session_signals.py — 把 Claude Code session transcript 萃取成一行 session trace。

唯一寫入 `<cwd>/.hxde/traces/sessions.jsonl` 的程式。schema 的權威定義在
`skills/hxde-flow/references/run-trace.md` 的「Session Trace（`sessions.jsonl`）」段；
本 script 的輸出欄位必須和那一段逐欄一致（不輸出 slug / point / weight / route / stages）。

模式：
  --hook                               從 stdin 讀 SessionEnd JSON（session_id、transcript_path、cwd）。
                                       永遠 exit 0、不寫 stdout（除非另給 --dry-run）。
  --transcript <path> --cwd <dir>      處理單一 transcript；沒給 --session-id 時用檔名主檔名。
  --backfill <dir> --cwd <dir>         處理 <dir> 第一層的 *.jsonl（不遞迴），最後 stdout 印一行
                                       {"processed":N,"written":M,"skipped":K}。
  --deadline-seconds <n>               預設 8。單一 transcript 的處理（含取鎖與寫入）超時就放棄
                                       該次寫入，stderr 一行說明。backfill 時每個檔案各自計時。
  --dry-run                            把會寫出的行印到 stdout，不寫檔。

寫入前守門（所有模式，含 --dry-run）：
  - <cwd>/.hxde/ 不存在 → 不寫（不建立 .hxde/）
  - <cwd>/.hxde/skip-session-capture 存在 → 不寫
  （與 hooks/capture-session.sh 的 HXDE_SKIP_SESSION_CAPTURE / skip-session-capture 逃生口同名）

Exit code：hook 模式永遠 0；CLI 模式參數錯（檔案 / 目錄不存在、缺必要參數）→ 2，其餘 → 0。

只用標準庫；不呼叫 LLM、不連網、不讀 subagent transcript、不改 runs.jsonl / feedback.jsonl。
給人看的執行方式寫 `uv run scripts/extract_session_signals.py ...`；hook 與 lint 用 `python3` 呼叫。
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

EXTRACTOR_VERSION = 2
SKIP_MARKER = "skip-session-capture"
EXCERPT_MAX = 200
PER_KIND_LIMIT = 50
LOCK_WAIT_SECONDS = 2.0
LOCK_STALE_SECONDS = 60.0

# signals[] 與 failures[] 都依這個順序排列，讓同一份 transcript 每次輸出完全相同。
KINDS = (
    "user-interrupt",
    "hook-denial",
    "tool-error",
    "api-error",
    "compaction",
    "correction-candidate",
)
FAILURE_KINDS = ("user-interrupt", "hook-denial", "tool-error", "api-error")

# 判定中斷與糾正時略過這兩種行：它們存的是使用者輸入的副本，算進去會讓同一句話被數兩次。
EXCLUDED_TYPES = {"api-request-blob", "last-prompt"}

INTERRUPT_PREFIX = "[Request interrupted by user"

# 英文關鍵字比對時不分大小寫。
CORRECTION_KEYWORDS = (
    "不對",
    "不是",
    "錯了",
    "不要",
    "別",
    "應該是",
    "我說的是",
    "重來",
    "wrong",
    "no,",
    "don't",
    "instead",
    "not what",
)

REDACTED = "[REDACTED]"

# 敏感 key 名稱（JSON / YAML / env / 賦值皆適用）。只從「詞首」開始比對、前後綴長度設上限，
# 避免在 tool 輸出的長 base64 / 長字串上回溯爆量（1MB 輸入仍在秒內完成）。
# 引號值缺少收尾引號（例如輸出被截斷）時遮到行尾。
_SECRET_KEY = (
    r"[A-Za-z0-9_.-]{0,40}"
    r"(?:passw(?:or)?d|pwd|secret|token|api[_-]?key|apikey|access[_-]?key|private[_-]?key|credential)"
    r"[A-Za-z0-9_.-]{0,40}"
)


def _keep_quotes(m: re.Match) -> str:
    value = m.group(2)
    if len(value) >= 2 and value[0] in "\"'" and value[-1] == value[0]:
        return f"{m.group(1)}{value[0]}{REDACTED}{value[0]}"
    return f"{m.group(1)}{REDACTED}"


# 依序套用：PEM 區塊 → key/value → Authorization 標頭 → 裸 Bearer → 各家固定前綴 token。
# PEM 沒有 END 行（例如輸出本身被截斷）時遮到字串結尾。
SECRET_PATTERNS = (
    (re.compile(r"-----BEGIN [A-Z0-9 ]*PRIVATE KEY-----[\s\S]*?(?:-----END [A-Z0-9 ]*PRIVATE KEY-----|\Z)"), REDACTED),
    (
        re.compile(
            r"(?i)([\"']?(?<![A-Za-z0-9_.-])" + _SECRET_KEY + r"[\"']?[ \t]*[:=][ \t]*)"
            r"(?!\[REDACTED\])(\"[^\"\n]*\"?|'[^'\n]*'?|[^\s,;\"'}\]]+)"
        ),
        _keep_quotes,
    ),
    (
        re.compile(
            r"(?i)(\bauthorization[\"']?[ \t]*[:=][ \t]*[\"']?(?:(?:bearer|basic|token|digest)[ \t]+)?)"
            r"(?!\[REDACTED\])([^\s\"',;}]+)"
        ),
        lambda m: m.group(1) + REDACTED,
    ),
    (re.compile(r"(?i)\b(bearer[ \t]+)(?!\[REDACTED\])[A-Za-z0-9._~+/=-]{8,}"), lambda m: m.group(1) + REDACTED),
    (re.compile(r"github_pat_[A-Za-z0-9_]{20,}"), REDACTED),
    (re.compile(r"gh[pousr]_[A-Za-z0-9]{20,}"), REDACTED),
    (re.compile(r"xox[baprs]-[A-Za-z0-9-]{10,}"), REDACTED),
    (re.compile(r"sk-[A-Za-z0-9_-]{16,}"), REDACTED),
    (re.compile(r"(?:AKIA|ASIA)[0-9A-Z]{16}"), REDACTED),
)


class DeadlineExceeded(Exception):
    pass


class Deadline:
    def __init__(self, seconds: float) -> None:
        self.end = time.monotonic() + max(seconds, 0.0)

    def check(self) -> None:
        if time.monotonic() > self.end:
            raise DeadlineExceeded()

    def remaining(self) -> float:
        return self.end - time.monotonic()


def err(msg: str) -> None:
    print(f"extract_session_signals: {msg}", file=sys.stderr)


def sanitize(text: str) -> str:
    # 先去敏、再壓換行、最後截斷：PEM 等跨行樣式必須在壓換行前比對。
    for pat, repl in SECRET_PATTERNS:
        text = pat.sub(repl, text)
    text = re.sub(r"\s*[\r\n]+\s*", " ", text).strip()
    # Python 的字串切片以 Unicode 字元計，中文不會被切成半個 byte。
    return text[:EXCERPT_MAX]


def content_texts(content) -> list[str]:
    """回傳 message.content 裡的真人文字（字串或 type=text 項），不含 tool_result。"""
    if isinstance(content, str):
        return [content]
    out: list[str] = []
    if isinstance(content, list):
        for item in content:
            if isinstance(item, dict) and item.get("type") == "text" and isinstance(item.get("text"), str):
                out.append(item["text"])
    return out


def tool_results(content) -> list[dict]:
    if not isinstance(content, list):
        return []
    return [i for i in content if isinstance(i, dict) and i.get("type") == "tool_result"]


def tool_result_text(item: dict) -> str:
    c = item.get("content")
    if isinstance(c, str):
        return c
    if isinstance(c, list):
        parts = []
        for x in c:
            if isinstance(x, dict) and isinstance(x.get("text"), str):
                parts.append(x["text"])
            elif isinstance(x, str):
                parts.append(x)
        return " ".join(parts)
    return ""


def has_correction_keyword(text: str) -> bool:
    low = text.lower()
    return any(k in low for k in CORRECTION_KEYWORDS)


def classify_line(obj: dict) -> list[tuple[str, str]]:
    """回傳這一行產生的 [(kind, 未去敏的 excerpt)]。"""
    found: list[tuple[str, str]] = []
    t = obj.get("type")
    excluded = obj.get("isMeta") is True or t in EXCLUDED_TYPES
    msg = obj.get("message") if isinstance(obj.get("message"), dict) else {}
    content = msg.get("content")

    if t == "user":
        texts = content_texts(content)
        interrupt_texts = [s for s in texts if s.lstrip().startswith(INTERRUPT_PREFIX)]
        if interrupt_texts and not excluded:
            found.append(("user-interrupt", interrupt_texts[0]))

        pd = obj.get("permissionDecision") if isinstance(obj.get("permissionDecision"), dict) else {}
        is_hook_denial = (
            "toolDenialKind" in obj
            and pd.get("decision") == "reject"
            and pd.get("source") == "hook"
        )
        errors = [r for r in tool_results(content) if r.get("is_error") is True]
        if is_hook_denial:
            # 被 hook 拒絕的 tool call 也會帶 is_error=true 的 tool_result，只算 hook-denial 一次。
            first = tool_result_text(errors[0]) if errors else str(obj.get("toolDenialKind", ""))
            found.append(("hook-denial", first))
        else:
            for r in errors:
                found.append(("tool-error", tool_result_text(r)))

        if (
            not excluded
            and "origin" not in obj
            and not tool_results(content)
            and texts
            and not interrupt_texts
        ):
            joined = " ".join(texts)
            if has_correction_keyword(joined):
                found.append(("correction-candidate", joined))

    elif t == "system":
        sub = obj.get("subtype")
        if sub == "compact_boundary":
            meta = obj.get("compactMetadata") if isinstance(obj.get("compactMetadata"), dict) else {}
            found.append(("compaction", str(meta.get("trigger", ""))))
        elif sub == "api_error":
            raw = obj.get("content")
            if not isinstance(raw, str):
                e = obj.get("error")
                raw = json.dumps(e, ensure_ascii=False) if e is not None else ""
            found.append(("api-error", raw))

    elif t == "assistant" and obj.get("isApiErrorMessage") is True:
        found.append(("api-error", " ".join(content_texts(content))))

    return found


def is_interrupt_message(obj: dict) -> bool:
    if obj.get("type") != "user" or obj.get("isMeta") is True:
        return False
    msg = obj.get("message") if isinstance(obj.get("message"), dict) else {}
    return any(s.lstrip().startswith(INTERRUPT_PREFIX) for s in content_texts(msg.get("content")))


def now_iso() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def build_row(run_id: str, transcript: Path, cwd: str, deadline: Deadline) -> dict:
    lines_parsed = 0
    first_ts = None
    last_ts = None
    last_msg = None
    signals: dict[str, list[dict]] = {k: [] for k in KINDS}
    counts: dict[str, int] = {k: 0 for k in KINDS}
    first_excerpt: dict[str, str] = {}

    readable = transcript.is_file()
    if readable:
        with transcript.open("r", encoding="utf-8", errors="replace") as fh:
            for i, raw in enumerate(fh):
                if i % 500 == 0:
                    deadline.check()
                raw = raw.strip()
                if not raw:
                    continue
                try:
                    obj = json.loads(raw)
                except ValueError:
                    continue
                if not isinstance(obj, dict):
                    continue
                lines_parsed += 1
                ts = obj.get("timestamp")
                if isinstance(ts, str) and ts:
                    first_ts = first_ts or ts
                    last_ts = ts
                if obj.get("type") in ("user", "assistant") and obj.get("isMeta") is not True:
                    last_msg = obj
                for kind, excerpt_raw in classify_line(obj):
                    excerpt = sanitize(excerpt_raw)
                    counts[kind] += 1
                    first_excerpt.setdefault(kind, excerpt)
                    if len(signals[kind]) >= PER_KIND_LIMIT:
                        continue
                    sig = {
                        "kind": kind,
                        "uuid": obj.get("uuid") if isinstance(obj.get("uuid"), str) else None,
                        "ts": ts if isinstance(ts, str) else None,
                        "excerpt": excerpt,
                    }
                    if kind == "correction-candidate":
                        sig["candidate"] = True
                    signals[kind].append(sig)

    if not readable or lines_parsed == 0:
        outcome = "unknown"
    elif last_msg is not None and is_interrupt_message(last_msg):
        outcome = "interrupted"
    else:
        outcome = "completed"

    failures = []
    for kind in FAILURE_KINDS:
        if counts[kind]:
            note = f"{kind} ×{counts[kind]}: {first_excerpt.get(kind, '')}"
            failures.append({"tag": "unclassified", "stage": "session", "note": note[:EXCERPT_MAX]})

    row: dict = {
        "run_id": run_id,
        "trigger": "session",
        "ts": last_ts or now_iso(),
    }
    if first_ts:
        row["started_at"] = first_ts
    row.update(
        {
            "cwd": cwd,
            "transcript_path": str(transcript),
            "failures": failures,
            "human_interventions": counts["user-interrupt"],
            "outcome": outcome,
            "signals": [s for k in KINDS for s in signals[k]],
        }
    )
    if any(counts[k] > PER_KIND_LIMIT for k in KINDS):
        row["signals_truncated"] = True
    row["extractor_version"] = EXTRACTOR_VERSION
    return row


def gate_ok(cwd: Path) -> bool:
    hxde = cwd / ".hxde"
    if not hxde.is_dir():
        return False
    return not (hxde / SKIP_MARKER).exists()


def acquire_lock(lock: Path, deadline: Deadline) -> bool:
    give_up_at = time.monotonic() + LOCK_WAIT_SECONDS
    stale_cleared = False
    while True:
        try:
            fd = os.open(str(lock), os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o644)
            os.write(fd, str(os.getpid()).encode())
            os.close(fd)
            return True
        except FileExistsError:
            pass
        if not stale_cleared:
            # 上一次執行被強制終止時會留下鎖檔；超過 60 秒沒更新就當作殘留，刪掉再試一次。
            try:
                if time.time() - lock.stat().st_mtime > LOCK_STALE_SECONDS:
                    lock.unlink()
                    stale_cleared = True
                    continue
            except OSError:
                pass
        if time.monotonic() >= give_up_at or deadline.remaining() <= 0:
            return False
        time.sleep(0.05)


def ensure_gitignore(traces: Path) -> None:
    """traces/ 可能含對話片段；沒有 .gitignore 就建一份（內容 `*`），避免 trace 被 commit。已存在則不動。"""
    gi = traces / ".gitignore"
    if gi.exists():
        return
    try:
        fd = os.open(str(gi), os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o644)
    except OSError:
        return
    try:
        os.write(fd, b"*\n")
    finally:
        os.close(fd)


def with_captured_at(row: dict, captured_at: str) -> dict:
    """把 captured_at 放在 ts 之後，讓欄位順序與 run-trace.md 的 schema 一致。"""
    out: dict = {}
    for k, v in row.items():
        if k == "captured_at":
            continue
        out[k] = v
        if k == "ts":
            out["captured_at"] = captured_at
    return out


def upsert(cwd: Path, row: dict, deadline: Deadline) -> bool:
    traces = cwd / ".hxde" / "traces"
    traces.mkdir(parents=True, exist_ok=True)
    ensure_gitignore(traces)
    target = traces / "sessions.jsonl"
    lock = traces / "sessions.jsonl.lock"
    tmp = traces / "sessions.jsonl.tmp"

    if not acquire_lock(lock, deadline):
        err("could not acquire sessions.jsonl.lock; skipped write")
        return False
    try:
        deadline.check()
        existing: list[str] = []
        if target.exists():
            with target.open("r", encoding="utf-8", errors="surrogateescape") as fh:
                existing = [ln.rstrip("\n") for ln in fh]
        # captured_at = 這個 run_id 第一次寫入的時間；重跑同一個 session 時沿用舊值。
        # hill-climb 用它跟 watermark 比，事後 backfill 的舊 session 也會被當成新 trace。
        captured_at = now_iso()
        parsed: list[tuple[str, object]] = []
        for ln in existing:
            if ln == "":
                continue
            rid = None
            try:
                obj = json.loads(ln)
                if isinstance(obj, dict):
                    rid = obj.get("run_id")
                    if rid == row["run_id"] and isinstance(obj.get("captured_at"), str) and obj["captured_at"]:
                        captured_at = obj["captured_at"]
            except ValueError:
                # 別人的資料即使格式壞了也不由本 script 刪除，原樣保留。
                pass
            parsed.append((ln, rid))
        new_line = json.dumps(with_captured_at(row, captured_at), ensure_ascii=False)
        out: list[str] = []
        placed = False
        for ln, rid in parsed:
            if rid == row["run_id"]:
                if not placed:
                    out.append(new_line)
                    placed = True
                continue
            out.append(ln)
        if not placed:
            out.append(new_line)
        deadline.check()
        with tmp.open("w", encoding="utf-8", errors="surrogateescape") as fh:
            fh.write("\n".join(out) + "\n")
        os.replace(tmp, target)
        return True
    finally:
        try:
            if tmp.exists():
                tmp.unlink()
        except OSError:
            pass
        try:
            lock.unlink()
        except OSError:
            pass


def process(run_id: str, transcript: Path, cwd: Path, seconds: float, dry_run: bool) -> bool:
    """處理一個 transcript；回傳是否寫出（dry-run 時為是否印出）。"""
    if not gate_ok(cwd):
        return False
    deadline = Deadline(seconds)
    try:
        row = build_row(run_id, transcript, str(cwd), deadline)
        if dry_run:
            print(json.dumps(row, ensure_ascii=False))
            return True
        return upsert(cwd, row, deadline)
    except DeadlineExceeded:
        err(f"deadline of {seconds}s exceeded for {transcript.name}; write abandoned")
        return False


def run_hook(seconds: float, dry_run: bool) -> int:
    try:
        raw = sys.stdin.read()
    except Exception:
        raw = ""
    try:
        data = json.loads(raw) if raw.strip() else None
    except ValueError:
        data = None
    if not isinstance(data, dict):
        err("hook stdin is not a JSON object; nothing captured")
        return 0
    cwd_s = data.get("cwd") if isinstance(data.get("cwd"), str) and data.get("cwd") else os.getcwd()
    tp = data.get("transcript_path") if isinstance(data.get("transcript_path"), str) else ""
    sid = data.get("session_id") if isinstance(data.get("session_id"), str) else ""
    if not sid and tp:
        sid = Path(tp).stem
    if not sid:
        err("hook stdin has neither session_id nor transcript_path; nothing captured")
        return 0
    # transcript 不存在時仍寫一行 outcome=unknown，讓 triage 知道這個 session 發生過。
    transcript = Path(tp) if tp else Path("/nonexistent-transcript.jsonl")
    process(sid, transcript, Path(cwd_s), seconds, dry_run)
    return 0


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(
        description="Extract session failure signals from a Claude Code transcript into .hxde/traces/sessions.jsonl",
    )
    mode = ap.add_mutually_exclusive_group(required=True)
    mode.add_argument("--hook", action="store_true", help="read SessionEnd JSON from stdin (always exit 0)")
    mode.add_argument("--transcript", metavar="PATH", help="process a single transcript .jsonl")
    mode.add_argument("--backfill", metavar="DIR", help="process first-level *.jsonl under DIR")
    ap.add_argument("--cwd", metavar="DIR", help="project root (required with --transcript / --backfill)")
    ap.add_argument("--session-id", metavar="ID", help="run_id for --transcript (default: file stem)")
    ap.add_argument("--deadline-seconds", type=float, default=8.0, metavar="N", help="per-transcript time budget (default 8)")
    ap.add_argument("--dry-run", action="store_true", help="print rows to stdout instead of writing")

    if argv is None:
        argv = sys.argv[1:]

    if "--hook" in argv:
        # hook 模式下任何錯誤（含參數錯）都不能讓 session 結束失敗，所以一律吞掉並回 0。
        try:
            args, _ = ap.parse_known_args(argv)
            return run_hook(args.deadline_seconds, args.dry_run)
        except SystemExit:
            return 0
        except Exception as e:  # noqa: BLE001
            err(f"hook mode failed (non-fatal): {e}")
            return 0

    args = ap.parse_args(argv)
    if not args.cwd:
        err("--cwd is required with --transcript / --backfill")
        return 2
    cwd = Path(args.cwd)
    if not cwd.is_dir():
        err(f"--cwd is not a directory: {cwd}")
        return 2

    if args.transcript:
        tp = Path(args.transcript)
        if not tp.is_file():
            err(f"transcript not found: {tp}")
            return 2
        tp = tp.resolve()
        process(args.session_id or tp.stem, tp, cwd, args.deadline_seconds, args.dry_run)
        return 0

    bdir = Path(args.backfill)
    if not bdir.is_dir():
        err(f"backfill directory not found: {bdir}")
        return 2
    processed = written = skipped = 0
    for tp in sorted(p for p in bdir.resolve().glob("*.jsonl") if p.is_file()):
        processed += 1
        if process(tp.stem, tp, cwd, args.deadline_seconds, args.dry_run):
            written += 1
        else:
            skipped += 1
    print(json.dumps({"processed": processed, "written": written, "skipped": skipped}))
    return 0


if __name__ == "__main__":
    sys.exit(main())
