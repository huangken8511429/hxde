#!/usr/bin/env bash
# lint-plugin.sh — static checks for the hxde repository.
#
# This is a cheap, API-free lint suitable for CI. It does NOT run
# hxde-skill-eval (which would need spawn-agent capability and an
# Anthropic API key) — semantic / behavioural checks are left to a
# manual or nightly workflow.
#
# Exit code: 0 = all checks pass; 1 = at least one check failed.
#
# Checks performed:
#   1. plugin.json, marketplace.json, hooks.json, .claude/settings.json
#      are valid JSON.
#   2. Every plugin manifest path (skills/commands/agents/hooks) resolves
#      to an existing directory or file.
#   3. Every SKILL.md / commands/*.md / agents/*.md has a valid
#      frontmatter block with required fields.
#   4. SKILL.md name field matches its containing directory.
#   5. Skills declaring a `stage` use a permitted value.
#   6. Shell scripts under hooks/ and scripts/ pass `bash -n` syntax
#      check and have the executable bit set.
#   7. Vendored spec-pack drift: plugin pack phases/ and dogfood install
#      phases/ must be byte-identical (root SKILL.md is the only legitimate
#      divergence and is excluded). Re-sync with scripts/sync-spec-pack.sh.
#   8. extract_session_signals.py fixture self-test: against
#      tests/fixtures/session-transcript/ in a mktemp project — no .hxde/
#      → no sessions.jsonl; with .hxde/ → exactly 1 row matching
#      expected.json (kind counts, outcome, human_interventions); rerun
#      stays 1 row and keeps captured_at; traces/.gitignore is created;
#      --backfill → 2 rows; excerpts ≤200 chars with none of the planted
#      secrets; hooks/capture-session.sh via stdin adds a row, and
#      HXDE_SKIP_SESSION_CAPTURE=1 adds none.
#   9. audit_memory.py fixture self-test: against tests/fixtures/memory-audit/
#      with --today 2027-01-01 — exit 0, valid JSON, finding counts and
#      positive/negative assertions match expected.json, lessons
#      entry_fingerprints survive a tail append (scratch copy) and break on
#      a rewrite, and the fixture tree checksum is unchanged (read-only).

set -uo pipefail

cd "$(dirname "$0")/.."
PLUGIN_ROOT="$PWD"

FAIL=0
fail() { echo "  ❌ $*"; FAIL=1; }
ok()   { echo "  ✅ $*"; }
step() { echo ""; echo "▶ $*"; }

# ---------- 1. JSON validity ----------
step "JSON manifests"
for f in .claude-plugin/plugin.json .claude-plugin/marketplace.json hooks/hooks.json .claude/settings.json; do
  if [ ! -f "$f" ]; then
    fail "$f missing"; continue
  fi
  if python3 -c "import json,sys; json.load(open('$f'))" 2>/dev/null; then
    ok "$f valid"
  else
    fail "$f invalid JSON"
  fi
done

# ---------- 2. plugin.json paths resolve ----------
step "plugin.json paths"
SKILLS_DIR="$(python3 -c "import json; print(json.load(open('.claude-plugin/plugin.json')).get('skills',''))")"
COMMANDS_DIR="$(python3 -c "import json; print(json.load(open('.claude-plugin/plugin.json')).get('commands',''))")"
AGENTS_DIR="$(python3 -c "import json; print(json.load(open('.claude-plugin/plugin.json')).get('agents',''))")"
HOOKS_FILE="$(python3 -c "import json; print(json.load(open('.claude-plugin/plugin.json')).get('hooks',''))")"

for p in "$SKILLS_DIR" "$COMMANDS_DIR" "$AGENTS_DIR"; do
  [ -z "$p" ] && continue
  if [ -d "$p" ]; then ok "$p is a directory"; else fail "$p declared but missing"; fi
done
if [ -n "$HOOKS_FILE" ]; then
  if [ -f "$HOOKS_FILE" ]; then ok "$HOOKS_FILE present"; else fail "$HOOKS_FILE declared but missing"; fi
fi

# ---------- 3. Frontmatter on SKILL.md / commands/*.md / agents/*.md ----------
check_frontmatter() {
  local f="$1"; shift
  local required=("$@")
  python3 - <<PY
import re, sys
content = open("$f").read()
m = re.match(r'^---\n(.*?)\n---', content, re.DOTALL)
if not m:
    print("missing frontmatter")
    sys.exit(1)
fm = m.group(1)
required = ${required[@]@Q}
missing = [r for r in [${"\"$(printf "%s\",\""  "${required[@]}")\""}] if (r+":") not in fm]
if missing:
    print("missing fields: " + ",".join(missing))
    sys.exit(1)
PY
}

step "SKILL.md frontmatter"
shopt -s nullglob
for d in skills/*/; do
  name="${d%/}"; name="${name##*/}"
  f="$d/SKILL.md"
  [ -f "$f" ] || { fail "$d missing SKILL.md"; continue; }
  fm="$(awk '/^---$/{c++; if(c==2)exit} c==1' "$f")"
  if ! grep -q '^name:' <<<"$fm"; then fail "$f: missing name"; continue; fi
  if ! grep -q '^description:' <<<"$fm"; then fail "$f: missing description"; continue; fi
  declared_name="$(grep -E '^name:' <<<"$fm" | head -1 | sed 's/^name:[[:space:]]*//')"
  if [ "$declared_name" != "$name" ]; then
    fail "$f: name='$declared_name' does not match dir '$name'"
    continue
  fi
  # If stage is declared, check value
  if grep -q '^stage:' <<<"$fm"; then
    stage="$(grep -E '^stage:' <<<"$fm" | head -1 | sed 's/^stage:[[:space:]]*//')"
    case "$stage" in
      pre-build|spec|plan|build|post-build|verify|review|ship)
        ok "$f stage=$stage" ;;
      *)
        fail "$f: invalid stage '$stage'" ;;
    esac
  else
    ok "$f"
  fi
done

step "commands/*.md frontmatter"
for f in commands/*.md; do
  fm="$(awk '/^---$/{c++; if(c==2)exit} c==1' "$f")"
  if ! grep -q '^description:' <<<"$fm"; then
    fail "$f: missing description"
  else
    ok "$f"
  fi
done

step "agents/*.md frontmatter"
for f in agents/*.md; do
  fm="$(awk '/^---$/{c++; if(c==2)exit} c==1' "$f")"
  for field in name description tools; do
    if ! grep -q "^${field}:" <<<"$fm"; then
      fail "$f: missing $field"
      continue 2
    fi
  done
  ok "$f"
done
shopt -u nullglob

# ---------- 4. Shell scripts ----------
step "Shell scripts syntax + executable bit"
for f in hooks/*.sh scripts/*.sh; do
  [ -e "$f" ] || continue
  if bash -n "$f" 2>/dev/null; then ok "$f bash -n"; else fail "$f bash -n failed"; fi
  if [ -x "$f" ]; then ok "$f executable"; else fail "$f not executable"; fi
done

# ---------- 5. Plan validator self-test ----------
step "validate_plan.py fixture self-test"
VALIDATOR="skills/hxde-specformula/scripts/validate_plan.py"
FIXTURE="tests/fixtures/plan-valid"
if [ ! -f "$VALIDATOR" ]; then
  fail "$VALIDATOR missing"
elif [ ! -d "$FIXTURE" ]; then
  fail "$FIXTURE missing"
else
  out="$(python3 "$VALIDATOR" "$FIXTURE" 2>&1)"
  if [ $? -eq 0 ]; then
    ok "$VALIDATOR passes on $FIXTURE"
  else
    fail "$VALIDATOR failed on $FIXTURE:"
    echo "$out" | sed 's/^/     /'
  fi
fi

# ---------- 5b. Plan validator touches self-test ----------
step "validate_plan.py touches / independence-overlap self-test"
if [ ! -f "$VALIDATOR" ] || [ ! -d "$FIXTURE" ]; then
  fail "touches self-test skipped: $VALIDATOR or $FIXTURE missing"
else
  # (a) positive: fixture declares touches on every phase → --require-touches passes
  out="$(python3 "$VALIDATOR" --require-touches "$FIXTURE" 2>&1)"
  if [ $? -eq 0 ]; then
    ok "$VALIDATOR --require-touches passes on $FIXTURE"
  else
    fail "$VALIDATOR --require-touches failed on $FIXTURE:"
    echo "$out" | sed 's/^/     /'
  fi
  # (b) negative: make phases 05 and 06 (parallel-eligible) touch the same glob
  #     → validator must exit 1 and mention the overlap
  tmpneg="$(mktemp -d)"
  cp -R "$FIXTURE" "$tmpneg/plan-overlap"
  python3 - "$tmpneg/plan-overlap/plan.md" <<'PY'
import sys
path = sys.argv[1]
text = open(path, encoding="utf-8").read()
new = text.replace('files: ["src/frontend/**"]', 'files: ["src/backend/**"]', 1)
assert new != text, "fixture no longer declares phase 06 glob src/frontend/**"
open(path, "w", encoding="utf-8").write(new)
PY
  if [ $? -ne 0 ]; then
    fail "could not prepare overlap fixture copy in $tmpneg"
  else
    out="$(python3 "$VALIDATOR" "$tmpneg/plan-overlap" 2>&1)"
    rc=$?
    if [ "$rc" -eq 1 ] && grep -qi "overlap" <<<"$out"; then
      ok "$VALIDATOR rejects overlapping touches on parallel phases (exit 1, mentions overlap)"
    else
      fail "$VALIDATOR negative test: expected exit 1 mentioning 'overlap', got exit $rc:"
      echo "$out" | sed 's/^/     /'
    fi
  fi
  rm -rf "$tmpneg"
fi

# ---------- 6. Status renderer self-test ----------
step "render_status.py fixture self-test"
RENDERER="scripts/render_status.py"
if [ ! -f "$RENDERER" ]; then
  fail "$RENDERER missing"
elif [ ! -d "$FIXTURE" ]; then
  fail "$FIXTURE missing"
else
  tmproot="$(mktemp -d)"
  mkdir -p "$tmproot/plans"
  cp -R "$FIXTURE" "$tmproot/plans/plan-valid"
  out_html="$tmproot/status.html"
  if python3 "$RENDERER" "$tmproot" --output "$out_html" >/dev/null 2>&1 && [ -f "$out_html" ]; then
    missing_phases=""
    for pid in 01 02 03 04 05 06 07 08; do
      grep -q "data-phase=\"$pid\"" "$out_html" || missing_phases="$missing_phases $pid"
    done
    if [ -z "$missing_phases" ]; then
      ok "$RENDERER renders fixture with all 8 phase ids"
    else
      fail "$RENDERER output missing phase id(s):$missing_phases"
    fi
    # Interactive dashboard invariants:
    #   - embedded JSON detail blob (drawer data, no fetch at runtime)
    #   - dependency edges drawn (fixture DAG has 8 edges; require >= 7)
    #   - no external resource references (self-contained, file:// safe)
    if grep -q 'type="application/json" id="hxde-status-data"' "$out_html"; then
      ok "$RENDERER embeds phase-detail JSON blob"
    else
      fail "$RENDERER output missing embedded JSON blob (hxde-status-data)"
    fi
    edge_count="$(grep -oE '<(line|path)[^>]*class="dag-edge"' "$out_html" | wc -l | tr -d ' ')"
    if [ "$edge_count" -ge 7 ]; then
      ok "$RENDERER draws $edge_count dependency edges (>= 7)"
    else
      fail "$RENDERER output has only $edge_count dependency edges (expected >= 7)"
    fi
    if grep -qE '(src|href)="https?://' "$out_html"; then
      fail "$RENDERER output references external resources (must be self-contained)"
    else
      ok "$RENDERER output is self-contained (no external src/href)"
    fi
  else
    fail "$RENDERER failed on $tmproot (fixture copy of $FIXTURE)"
  fi
  rm -rf "$tmproot"
fi

# ---------- 7. Vendored spec-pack drift ----------
step "spec-pack drift check (plugin pack vs dogfood install)"
PACK_PHASES="skills/hxde-core/assets/spec-pack-pm-to-eng/phases"
DOGFOOD_PHASES=".hxde/skills/pm-to-eng-spec/phases"
if [ ! -d "$PACK_PHASES" ]; then
  fail "$PACK_PHASES missing"
elif [ ! -d "$DOGFOOD_PHASES" ]; then
  fail "$DOGFOOD_PHASES missing (dogfood install absent)"
else
  # Root SKILL.md is the only legitimate divergence between the two pack
  # copies (plugin side declares `stage: spec`, dogfood side does not),
  # so only the phases/ trees are compared.
  drift="$(diff -rq -x .DS_Store -x __pycache__ "$PACK_PHASES" "$DOGFOOD_PHASES" 2>&1)" || true
  if [ -z "$drift" ]; then
    ok "phases/ trees identical"
  else
    fail "spec-pack drift — plugin side is source of truth; run scripts/sync-spec-pack.sh:"
    echo "$drift" | sed 's/^/     /'
  fi
fi

# Section 8 exercises the SessionEnd capture path end to end, because the
# extractor has no other test runner in this repo. Every run happens inside a
# mktemp project, so the real .hxde/traces/ of this repo is never written.
step "extract_session_signals.py fixture self-test"
EXTRACTOR="scripts/extract_session_signals.py"
CAPTURE_HOOK="hooks/capture-session.sh"
ST_FIXTURE="tests/fixtures/session-transcript"
ST_ID1="a1b2c3d4-0000-4000-8000-000000000001"
ST_ID2="a1b2c3d4-0000-4000-8000-000000000002"
if [ ! -f "$EXTRACTOR" ]; then
  fail "$EXTRACTOR missing"
elif [ ! -f "$CAPTURE_HOOK" ]; then
  fail "$CAPTURE_HOOK missing"
elif [ ! -f "$ST_FIXTURE/expected.json" ] || [ ! -f "$ST_FIXTURE/$ST_ID1.jsonl" ] || [ ! -f "$ST_FIXTURE/$ST_ID2.jsonl" ]; then
  fail "$ST_FIXTURE incomplete (expected.json / $ST_ID1.jsonl / $ST_ID2.jsonl)"
else
  tmpst="$(mktemp -d)"
  sessions="$tmpst/.hxde/traces/sessions.jsonl"
  line_count() { if [ -f "$1" ]; then wc -l <"$1" | tr -d ' '; else echo 0; fi; }

  # The extractor must not create .hxde/ in a project that never opted in.
  python3 "$EXTRACTOR" --transcript "$PLUGIN_ROOT/$ST_FIXTURE/$ST_ID1.jsonl" --cwd "$tmpst" >/dev/null 2>&1
  if [ ! -e "$sessions" ] && [ ! -e "$tmpst/.hxde" ]; then
    ok "$EXTRACTOR writes nothing when project has no .hxde/"
  else
    fail "$EXTRACTOR wrote into a project without .hxde/"
  fi

  mkdir -p "$tmpst/.hxde"
  python3 "$EXTRACTOR" --transcript "$PLUGIN_ROOT/$ST_FIXTURE/$ST_ID1.jsonl" --cwd "$tmpst" >/dev/null 2>&1
  rc=$?
  n="$(line_count "$sessions")"
  if [ "$rc" -eq 0 ] && [ "$n" -eq 1 ]; then
    ok "$EXTRACTOR --transcript writes exactly 1 row"
  else
    fail "$EXTRACTOR --transcript: expected exit 0 and 1 row, got exit $rc and $n row(s)"
  fi
  # expected.json is the single source of truth for the assertions, so a
  # wrong number in it makes this check fail instead of silently passing.
  out="$(python3 - "$sessions" "$ST_FIXTURE/expected.json" "$ST_ID1.jsonl" <<'PY' 2>&1
import json, sys
sessions, expected_path, fname = sys.argv[1:4]
exp = json.load(open(expected_path, encoding="utf-8"))["transcripts"][fname]
rows = [json.loads(l) for l in open(sessions, encoding="utf-8") if l.strip()]
errs = []
row = next((r for r in rows if r.get("run_id") == exp["run_id"]), None)
if row is None:
    print(f"no row with run_id {exp['run_id']}"); sys.exit(1)
for key in ("outcome", "human_interventions"):
    if row.get(key) != exp[key]:
        errs.append(f"{key}: expected {exp[key]!r}, got {row.get(key)!r}")
counts = {}
for s in row.get("signals", []):
    counts[s.get("kind")] = counts.get(s.get("kind"), 0) + 1
for kind, want in exp["counts"].items():
    if counts.get(kind, 0) != want:
        errs.append(f"count[{kind}]: expected {want}, got {counts.get(kind, 0)}")
extra = set(counts) - set(exp["counts"])
if extra:
    errs.append(f"unexpected signal kinds: {sorted(extra)}")
kinds = [f.get("note", "").split(" ")[0] for f in row.get("failures", [])]
if kinds != exp["failure_kinds"]:
    errs.append(f"failure_kinds: expected {exp['failure_kinds']}, got {kinds}")
if errs:
    print("\n".join(errs)); sys.exit(1)
PY
)"
  if [ $? -eq 0 ]; then
    ok "$EXTRACTOR row matches $ST_FIXTURE/expected.json (kind counts, outcome, human_interventions)"
  else
    fail "$EXTRACTOR row does not match $ST_FIXTURE/expected.json:"
    echo "$out" | sed 's/^/     /'
  fi

  # traces/ may hold conversation excerpts, so the first write drops a
  # .gitignore ("*") next to sessions.jsonl.
  if [ "$(cat "$tmpst/.hxde/traces/.gitignore" 2>/dev/null)" = "*" ]; then
    ok "$EXTRACTOR creates .hxde/traces/.gitignore (*) on first write"
  else
    fail "$EXTRACTOR did not create .hxde/traces/.gitignore containing *"
  fi

  # A second run of the same session must replace its row, not append one,
  # and keep the first-write captured_at (hill-climb's watermark key).
  captured_of() { python3 -c 'import json,sys;print(json.loads(open(sys.argv[1]).readline()).get("captured_at",""))' "$1" 2>/dev/null; }
  ca_before="$(captured_of "$sessions")"
  sleep 1
  python3 "$EXTRACTOR" --transcript "$PLUGIN_ROOT/$ST_FIXTURE/$ST_ID1.jsonl" --cwd "$tmpst" >/dev/null 2>&1
  n="$(line_count "$sessions")"
  ca_after="$(captured_of "$sessions")"
  if [ "$n" -eq 1 ] && [ -n "$ca_before" ] && [ "$ca_before" = "$ca_after" ]; then
    ok "$EXTRACTOR rerun is idempotent (still 1 row, captured_at kept)"
  else
    fail "$EXTRACTOR rerun: expected 1 row with unchanged captured_at, got $n row(s), captured_at '$ca_before' -> '$ca_after'"
  fi

  python3 "$EXTRACTOR" --backfill "$PLUGIN_ROOT/$ST_FIXTURE" --cwd "$tmpst" >/dev/null 2>&1
  rc=$?
  n="$(line_count "$sessions")"
  if [ "$rc" -eq 0 ] && [ "$n" -eq 2 ]; then
    ok "$EXTRACTOR --backfill yields 2 rows"
  else
    fail "$EXTRACTOR --backfill: expected exit 0 and 2 rows, got exit $rc and $n row(s)"
  fi

  # The fixture plants fake secrets (JSON/YAML keys, env, Authorization/Bearer,
  # PEM, github/slack/openai-style tokens) and an over-long error, so a leak or
  # a missing truncation shows up here rather than in a real user's trace file.
  out="$(python3 - "$sessions" "$ST_FIXTURE/expected.json" <<'PY' 2>&1
import json, sys
raw = open(sys.argv[1], encoding="utf-8").read()
exp = json.load(open(sys.argv[2], encoding="utf-8"))["transcripts"]
errs = []
if "sk-FAKE" in raw:
    errs.append("sessions.jsonl contains sk-FAKE (secret not redacted)")
for t in exp.values():
    for secret in t.get("secrets_must_not_appear", []):
        if secret in raw:
            errs.append(f"sessions.jsonl contains {secret!r} (secret not redacted)")
want = sum(t.get("redacted_min", 0) for t in exp.values())
if raw.count("[REDACTED]") < want:
    errs.append(f"[REDACTED] appears {raw.count('[REDACTED]')} time(s), expected >= {want}")
for line in raw.splitlines():
    if not line.strip():
        continue
    row = json.loads(line)
    for s in row.get("signals", []):
        ex = s.get("excerpt", "")
        if len(ex) > 200:
            errs.append(f"{row.get('run_id')}: excerpt length {len(ex)} > 200")
if errs:
    print("\n".join(errs)); sys.exit(1)
PY
)"
  if [ $? -eq 0 ]; then
    ok "$EXTRACTOR excerpts ≤200 chars and secrets redacted (expected.json secrets_must_not_appear)"
  else
    fail "$EXTRACTOR excerpt / redaction check failed:"
    echo "$out" | sed 's/^/     /'
  fi

  # The hook runs with cwd set to the tmp project, so the check still holds
  # on machines without jq, where the hook falls back to $PWD.
  before="$(line_count "$sessions")"
  printf '{"session_id":"lint-hook-session","transcript_path":"%s","cwd":"%s"}' \
    "$PLUGIN_ROOT/$ST_FIXTURE/$ST_ID2.jsonl" "$tmpst" \
    | (cd "$tmpst" && bash "$PLUGIN_ROOT/$CAPTURE_HOOK") >/dev/null 2>&1
  rc=$?
  after="$(line_count "$sessions")"
  if [ "$rc" -eq 0 ] && [ "$after" -eq $((before + 1)) ]; then
    ok "$CAPTURE_HOOK (stdin) exits 0 and adds 1 row"
  else
    fail "$CAPTURE_HOOK (stdin): expected exit 0 and $((before + 1)) rows, got exit $rc and $after"
  fi
  before="$after"
  printf '{"session_id":"lint-hook-skipped","transcript_path":"%s","cwd":"%s"}' \
    "$PLUGIN_ROOT/$ST_FIXTURE/$ST_ID2.jsonl" "$tmpst" \
    | (cd "$tmpst" && HXDE_SKIP_SESSION_CAPTURE=1 bash "$PLUGIN_ROOT/$CAPTURE_HOOK") >/dev/null 2>&1
  rc=$?
  after="$(line_count "$sessions")"
  if [ "$rc" -eq 0 ] && [ "$after" -eq "$before" ]; then
    ok "$CAPTURE_HOOK honours HXDE_SKIP_SESSION_CAPTURE=1 (row count unchanged)"
  else
    fail "$CAPTURE_HOOK with HXDE_SKIP_SESSION_CAPTURE=1: expected exit 0 and $before rows, got exit $rc and $after"
  fi
  rm -rf "$tmpst"
fi

# Section 9 checks that the memory audit finds exactly the planted problems
# and nothing else. It also proves the audit is read-only by comparing a
# checksum of the fixture tree before and after the run.
step "audit_memory.py fixture self-test"
AUDITOR="skills/memory-engineering/scripts/audit_memory.py"
MA_FIXTURE="tests/fixtures/memory-audit"
if [ ! -f "$AUDITOR" ]; then
  fail "$AUDITOR missing"
elif [ ! -f "$MA_FIXTURE/expected.json" ]; then
  fail "$MA_FIXTURE/expected.json missing"
else
  tree_sum() {
    python3 - "$1" <<'PY'
import hashlib, os, sys
root = sys.argv[1]
h = hashlib.sha256()
for d, dirs, files in os.walk(root):
    dirs.sort()
    for f in sorted(files):
        p = os.path.join(d, f)
        h.update(os.path.relpath(p, root).encode() + b"\0")
        h.update(open(p, "rb").read() + b"\0")
print(h.hexdigest())
PY
  }
  tmpma="$(mktemp -d)"
  sum_before="$(tree_sum "$MA_FIXTURE")"
  python3 "$AUDITOR" --memory-dir "$MA_FIXTURE/memory" --lessons "$MA_FIXTURE/lessons.md" \
    --project-root "$MA_FIXTURE/project" --today 2027-01-01 >"$tmpma/audit.json" 2>"$tmpma/audit.err"
  rc=$?
  sum_after="$(tree_sum "$MA_FIXTURE")"
  if [ "$rc" -eq 0 ]; then
    ok "$AUDITOR exits 0 on $MA_FIXTURE (--today 2027-01-01)"
  else
    fail "$AUDITOR exited $rc on $MA_FIXTURE:"
    sed 's/^/     /' "$tmpma/audit.err"
  fi
  out="$(python3 - "$tmpma/audit.json" "$MA_FIXTURE/expected.json" <<'PY' 2>&1
import json, os, sys
try:
    got = json.load(open(sys.argv[1], encoding="utf-8"))
except Exception as e:
    print(f"output is not valid JSON: {e}"); sys.exit(1)
exp = json.load(open(sys.argv[2], encoding="utf-8"))
base = os.path.basename
errs = []
for k, want in exp["summary"].items():
    if got.get("summary", {}).get(k) != want:
        errs.append(f"summary.{k}: expected {want}, got {got.get('summary', {}).get(k)}")
    items = got.get(k)
    n = items.get("count") if isinstance(items, dict) else len(items or [])
    if n != want:
        errs.append(f"{k}: expected {want} finding(s), got {n}")
refs = [b.get("ref") for b in got.get("broken_refs", [])]
for r in exp["broken_refs"]["must_include_refs"]:
    if r not in refs: errs.append(f"broken_refs missing {r}")
for r in exp["broken_refs"]["must_exclude_refs"]:
    if r in refs: errs.append(f"broken_refs must not include {r}")
pairs = [sorted([base(d["a"]["file"]), base(d["b"]["file"])]) for d in got.get("duplicate_candidates", [])]
if sorted(exp["duplicate_candidates"]["must_include_pair"]) not in pairs:
    errs.append(f"duplicate_candidates missing pair {exp['duplicate_candidates']['must_include_pair']}")
stale = [base(s.get("file", "")) for s in got.get("stale_candidates", [])]
for f in exp["stale_candidates"]["must_include_files"]:
    if f not in stale: errs.append(f"stale_candidates missing {f}")
for f in exp["stale_candidates"]["must_exclude_files"]:
    if f in stale: errs.append(f"stale_candidates must not include {f} (negative assertion)")
for typ in ("missing_file", "unindexed_file"):
    targets = [base(m.get("target", "")) for m in got.get("index_mismatch", []) if m.get("type") == typ]
    for t in exp["index_mismatch"][typ]:
        if t not in targets: errs.append(f"index_mismatch {typ} missing {t}")
pc = got.get("promote_candidates", [])
if len(pc) != exp["promote_candidates"]["groups"]:
    errs.append(f"promote_candidates groups: expected {exp['promote_candidates']['groups']}, got {len(pc)}")
if any(g.get("size", 0) < exp["promote_candidates"]["min_size"] for g in pc):
    errs.append(f"promote_candidates group smaller than {exp['promote_candidates']['min_size']}")
kw = exp["promote_candidates"].get("title_keyword")
if kw and not any(kw in e.get("entry", "") for g in pc for e in g.get("entries", [])):
    errs.append(f"promote_candidates entries do not mention {kw!r}")
pl = got.get("pending_lessons", {})
if pl.get("threshold_exceeded") != exp["pending_lessons"]["threshold_exceeded"]:
    errs.append(f"pending_lessons.threshold_exceeded: expected {exp['pending_lessons']['threshold_exceeded']}")
for s in got.get("sources", []):
    if base(s.get("path", "")) == "lessons.md" and s.get("red_zone") != exp["red_zone"]["lessons.md"]:
        errs.append(f"sources lessons.md red_zone: expected {exp['red_zone']['lessons.md']}")
    if s.get("type") == "memory" and s.get("red_zone") != exp["red_zone"]["memory_files"]:
        errs.append(f"sources {base(s.get('path', ''))} red_zone: expected {exp['red_zone']['memory_files']}")
if errs:
    print("\n".join(errs)); sys.exit(1)
PY
)"
  if [ $? -eq 0 ]; then
    ok "$AUDITOR output is valid JSON and matches $MA_FIXTURE/expected.json (counts + negative assertions)"
  else
    fail "$AUDITOR output does not match $MA_FIXTURE/expected.json:"
    echo "$out" | sed 's/^/     /'
  fi
  # Lessons fingerprints are the Phase 5 baseline for "old entries unchanged,
  # new content only at the tail". Check it on a scratch copy: a tail append
  # must keep every old fingerprint as a prefix, a rewrite must break one.
  cp "$MA_FIXTURE/lessons.md" "$tmpma/lessons.md"
  printf '\n## 2027-01-01 已升級：Edit 前未先 Read 目標檔\n- 已產出 hook 提案。\n' >>"$tmpma/lessons.md"
  python3 "$AUDITOR" --lessons "$tmpma/lessons.md" --project-root "$MA_FIXTURE/project" \
    --today 2027-01-01 >"$tmpma/append.json" 2>/dev/null
  sed 's/改檔前先 Read 一次/改檔前先讀一次/' "$MA_FIXTURE/lessons.md" >"$tmpma/rewrite.md"
  python3 "$AUDITOR" --lessons "$tmpma/rewrite.md" --project-root "$MA_FIXTURE/project" \
    --today 2027-01-01 >"$tmpma/rewrite.json" 2>/dev/null
  out="$(python3 - "$tmpma/audit.json" "$tmpma/append.json" "$tmpma/rewrite.json" "$MA_FIXTURE/expected.json" <<'PY' 2>&1
import json, sys
def fps(path):
    try:
        data = json.load(open(path, encoding="utf-8"))
    except Exception:
        return None, None
    for s in data.get("sources", []):
        if s.get("type") == "lessons":
            return s.get("entry_fingerprints"), s.get("preamble_sha256")
    return None, None
exp = json.load(open(sys.argv[4], encoding="utf-8"))["lessons_fingerprints"]
base, pre = fps(sys.argv[1])
app, app_pre = fps(sys.argv[2])
rew, _ = fps(sys.argv[3])
errs = []
if not isinstance(base, list) or len(base) != exp["entries"] or not pre:
    errs.append(f"lessons entry_fingerprints: expected {exp['entries']} entries + preamble_sha256, got {base!r}")
else:
    if not app or app[: len(base)] != base or len(app) != len(base) + 1 or app_pre != pre:
        errs.append("tail append changed an old fingerprint (or the new entry is missing)")
    if not rew or [f["sha256"] for f in rew] == [f["sha256"] for f in base]:
        errs.append("rewriting an old entry did not change its fingerprint")
if errs:
    print("\n".join(errs)); sys.exit(1)
PY
)"
  if [ $? -eq 0 ]; then
    ok "$AUDITOR lessons fingerprints: tail append keeps old entries, rewrite is detected"
  else
    fail "$AUDITOR lessons fingerprints check failed:"
    echo "$out" | sed 's/^/     /'
  fi
  if [ -n "$sum_before" ] && [ "$sum_before" = "$sum_after" ]; then
    ok "$AUDITOR left $MA_FIXTURE unchanged (checksum identical)"
  else
    fail "$AUDITOR modified $MA_FIXTURE (checksum before/after differ)"
  fi
  rm -rf "$tmpma"
fi

echo ""
if [ "$FAIL" -eq 0 ]; then
  echo "🎉 All lint checks passed."
  exit 0
else
  echo "💥 Lint failed — see ❌ entries above."
  exit 1
fi
