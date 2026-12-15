"""Ledger hooks.

  ledger.py inject  (SessionStart)  -> add open ledger items to Claude's context
  ledger.py notice  (Stop)          -> show the user one line of open items;
                                       systemMessage is not sent to the model

Reads <project>/.claude/ledger.md (searched upward from cwd, 4 levels).
Table columns: | ID | 原始要求 | 当前约定 | 交付物 | 状态 | 证据 | 剩余/恢复条件 |
Silent when there is no ledger or nothing is open.
"""
import json
import os
import sys

DONE = {"已完成", "已取消"}
PARKED = {"暂缓"}


def find_ledger(cwd: str):
    d = os.path.abspath(cwd or os.getcwd())
    for _ in range(5):
        p = os.path.join(d, ".claude", "ledger.md")
        if os.path.isfile(p):
            return p
        parent = os.path.dirname(d)
        if parent == d:
            break
        d = parent
    return None


def parse(path: str):
    rows = []
    with open(path, encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if not line.startswith("|"):
                continue
            cells = [c.strip() for c in line.strip("|").split("|")]
            if len(cells) < 5 or cells[0] in ("ID", "") or set(cells[0]) <= set("-: "):
                continue
            rows.append({"id": cells[0], "req": cells[1], "status": cells[4],
                         "rest": cells[6] if len(cells) > 6 else ""})
    return rows


def status_of(s: str) -> str:
    for key in ("已完成", "已取消", "暂缓", "进行中", "待决策", "待验收", "受阻", "未开始"):
        if key in s:
            return key
    return s


def emit(obj) -> None:
    sys.stdout.buffer.write(json.dumps(obj).encode("ascii"))


def main() -> None:
    mode = sys.argv[1] if len(sys.argv) > 1 else "notice"
    raw = sys.stdin.buffer.read().decode("utf-8", errors="replace")
    try:
        event = json.loads(raw) if raw.strip() else {}
    except ValueError:
        event = {}
    path = find_ledger(event.get("cwd", ""))
    if not path:
        return
    rows = parse(path)
    open_rows = [r for r in rows if status_of(r["status"]) not in DONE | PARKED]
    parked = [r for r in rows if status_of(r["status"]) in PARKED]
    if not open_rows and not parked:
        return

    if mode == "inject":
        lines = [f"Project ledger: {path}", "Open items (fixed IDs, keep them):"]
        lines += [f"- {r['id']} [{status_of(r['status'])}] {r['req'][:80]} | {r['rest'][:80]}" for r in open_rows]
        if parked:
            lines.append("Parked: " + ", ".join(f"{r['id']} ({r['rest'][:40]})" for r in parked))
        emit({"hookSpecificOutput": {"hookEventName": "SessionStart",
                                     "additionalContext": "\n".join(lines)}})
    else:
        if event.get("stop_hook_active"):
            return
        parts = []
        if open_rows:
            parts.append("未结 " + "、".join(f"{r['id']}{status_of(r['status'])}" for r in open_rows))
        if parked:
            parts.append("暂缓 " + "、".join(r["id"] for r in parked))
        emit({"systemMessage": "台账：" + "；".join(parts)})


if __name__ == "__main__":
    main()
