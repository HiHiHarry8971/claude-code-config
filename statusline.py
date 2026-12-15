"""Status line: model · effort · context · cache hit · 5h usage. Runs locally,
uses no API tokens. Also appends a row to ~/.claude/metrics/usage.csv whenever
the 5-hour usage percentage changes (for zero-cost before/after comparison).
"""
import json
import os
import sys
import time


def g(d, *keys, default=None):
    for k in keys:
        if not isinstance(d, dict):
            return default
        d = d.get(k)
    return default if d is None else d


def main() -> None:
    raw = sys.stdin.buffer.read().decode("utf-8", errors="replace")
    try:
        s = json.loads(raw)
    except ValueError:
        return
    model = g(s, "model", "display_name", default="?")
    effort = g(s, "effort", "level", default="")
    ctx = g(s, "context_window", "total_input_tokens", default=0) or 0
    pct = g(s, "context_window", "used_percentage")
    hit = g(s, "prompt_cache", "hit_ratio")
    five = g(s, "rate_limits", "five_hour", "used_percentage")

    parts = [model + (f" {effort}" if effort else "")]
    ctx_txt = f"ctx {ctx/1000:.0f}k" + (f" ({pct:.0f}%)" if isinstance(pct, (int, float)) else "")
    parts.append(ctx_txt)
    if isinstance(hit, (int, float)):
        parts.append(f"cache {hit*100:.0f}%" if hit <= 1 else f"cache {hit:.0f}%")
    if isinstance(five, (int, float)):
        parts.append(f"5h {five:.0f}%")
    sys.stdout.buffer.write(" | ".join(parts).encode("utf-8"))

    if isinstance(five, (int, float)):
        try:
            mdir = os.path.join(os.path.expanduser("~"), ".claude", "metrics")
            os.makedirs(mdir, exist_ok=True)
            state = os.path.join(mdir, "last5h.txt")
            last = open(state).read().strip() if os.path.exists(state) else ""
            cur = f"{five:.0f}"
            if cur != last:
                with open(state, "w") as f:
                    f.write(cur)
                with open(os.path.join(mdir, "usage.csv"), "a", encoding="utf-8") as f:
                    f.write(f"{time.strftime('%Y-%m-%d %H:%M:%S')},{g(s,'session_id',default='')},"
                            f"{g(s,'model','id',default='')},{cur},{ctx}\n")
        except OSError:
            pass


if __name__ == "__main__":
    main()
