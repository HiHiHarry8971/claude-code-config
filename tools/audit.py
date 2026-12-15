"""Local usage audit over Claude Code transcripts. Zero API cost.

  python -I ~/.claude/tools/audit.py [--since YYYY-MM-DD] [--project SUBSTR] [--top N]

Reads ~/.claude/projects/*/*.jsonl (main sessions) and */subagents/*.jsonl.
Records are deduplicated globally (message id / uuid): forked and compacted
sessions replay earlier records into new files.
Reports, per project: sessions, user prompts, correction rate, requests,
token structure per model, main-thread context size p50/p95/max, compactions,
subagent token share, large tool results.

"Input-equivalent" (IE) weights tokens by Anthropic's standard ratios relative
to base input price: cache read 0.1x, 5m cache write 1.25x, 1h cache write 2x,
output 5x. It compares token structure within one model; it is NOT a price and
does not weight across models.
"""
import argparse
import collections
import glob
import json
import os
import re
import statistics

CORRECTION = re.compile(
    r"(?<!对)不对|不是这样|不是这个意思|不是我想要|(?<![没不])错了|你理解错|理解偏了|我说的是|我的意思是"
    r"|你漏了|漏掉|没说到点|答非所问|太长了|太啰嗦|看着难受|看得难受|又来了|说过了|别再|不要再"
    r"|什么玩意|\bwrong\b|\bactually\b", re.I)
BIG_TOOL_RESULT = 12000


def ie(u):
    return (u["in"] + 0.1 * u["cr"] + 1.25 * u["cw5"] + 2 * u["cw1"] + 5 * u["out"])


def new_u():
    return collections.Counter(**{"in": 0, "cr": 0, "cw5": 0, "cw1": 0, "out": 0, "req": 0})


def add_usage(acc, usage):
    its = usage.get("iterations") or [usage]
    for it in its:
        cc = it.get("cache_creation") or {}
        cw1 = cc.get("ephemeral_1h_input_tokens", 0) or 0
        cw5 = cc.get("ephemeral_5m_input_tokens", 0) or 0
        if not cc:
            cw5 = it.get("cache_creation_input_tokens", 0) or 0
        acc["in"] += it.get("input_tokens", 0) or 0
        acc["cr"] += it.get("cache_read_input_tokens", 0) or 0
        acc["cw5"] += cw5
        acc["cw1"] += cw1
        acc["out"] += it.get("output_tokens", 0) or 0
    acc["req"] += 1
    first = its[0]
    return ((first.get("input_tokens", 0) or 0) + (first.get("cache_read_input_tokens", 0) or 0)
            + (first.get("cache_creation_input_tokens", 0) or 0))


def user_text(msg):
    c = msg.get("content")
    if isinstance(c, str):
        return c
    if isinstance(c, list):
        if any(isinstance(b, dict) and b.get("type") == "tool_result" for b in c):
            return None
        return "\n".join(b.get("text", "") for b in c if isinstance(b, dict) and b.get("type") == "text")
    return None


def tool_result_sizes(msg):
    c = msg.get("content")
    if not isinstance(c, list):
        return []
    sizes = []
    for b in c:
        if isinstance(b, dict) and b.get("type") == "tool_result":
            inner = b.get("content")
            if isinstance(inner, str):
                sizes.append(len(inner))
            elif isinstance(inner, list):
                sizes.append(sum(len(x.get("text", "")) for x in inner if isinstance(x, dict)))
    return sizes


SEEN = set()  # global: forks/compactions replay earlier records into new files


def scan(path, since, stats, is_sub):
    seen = SEEN
    try:
        fh = open(path, encoding="utf-8")
    except OSError:
        return
    with fh:
        for line in fh:
            try:
                d = json.loads(line)
            except ValueError:
                continue
            ts = d.get("timestamp", "")
            if since and ts and ts[:10] < since:
                continue
            t = d.get("type")
            if t == "assistant":
                m = d.get("message") or {}
                mid = m.get("id")
                if not mid or mid in seen or not m.get("usage"):
                    continue
                seen.add(mid)
                model = m.get("model", "?")
                ctx = add_usage(stats["models"][model], m["usage"])
                if is_sub:
                    add_usage(stats["sub"], m["usage"])
                elif not d.get("isSidechain"):
                    stats["ctx"].append(ctx)
            elif t == "user" and not is_sub and not d.get("isSidechain"):
                uid = d.get("uuid")
                if uid in seen:
                    continue
                seen.add(uid)
                m = d.get("message") or {}
                stats["big"] += sum(1 for s in tool_result_sizes(m) if s > BIG_TOOL_RESULT)
                if d.get("isCompactSummary"):
                    continue
                txt = user_text(m)
                if txt and not txt.lstrip().startswith("<"):
                    stats["prompts"] += 1
                    if CORRECTION.search(txt):
                        stats["corr"] += 1
            elif t == "system" and d.get("subtype") == "compact_boundary" and not is_sub \
                    and d.get("uuid") not in seen:
                seen.add(d.get("uuid"))
                stats["compact"] += 1


def pct(vals, p):
    if not vals:
        return 0
    vals = sorted(vals)
    return vals[min(len(vals) - 1, int(round(p / 100 * (len(vals) - 1))))]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--since")
    ap.add_argument("--project")
    ap.add_argument("--top", type=int, default=15)
    a = ap.parse_args()
    root = os.path.join(os.path.expanduser("~"), ".claude", "projects")
    projects = {}
    pdirs = sorted(glob.glob(os.path.join(root, "*")),
                   key=lambda p: min((os.path.getmtime(f) for f in glob.glob(os.path.join(p, "*.jsonl"))), default=0))
    for pdir in pdirs:
        name = os.path.basename(pdir)
        if a.project and a.project.lower() not in name.lower():
            continue
        st = {"models": collections.defaultdict(new_u), "sub": new_u(), "ctx": [],
              "prompts": 0, "corr": 0, "compact": 0, "big": 0, "sessions": 0, "subfiles": 0}
        for f in sorted(glob.glob(os.path.join(pdir, "*.jsonl")), key=os.path.getmtime):
            st["sessions"] += 1
            scan(f, a.since, st, False)
        for f in glob.glob(os.path.join(pdir, "*", "subagents", "*.jsonl")):
            st["subfiles"] += 1
            scan(f, a.since, st, True)
        total_req = sum(u["req"] for u in st["models"].values())
        if total_req:
            projects[name] = st

    def total_ie(st):
        return sum(ie(u) for u in st["models"].values())

    ranked = sorted(projects.items(), key=lambda kv: -total_ie(kv[1]))[: a.top]
    allm = collections.defaultdict(new_u)
    print(f"# Claude Code usage audit{'  since ' + a.since if a.since else ''}\n")
    print("| project | sess | prompts | corr% | req | ctx p50/p95/max (k) | compact | sub% | big>12k | IE (M) |")
    print("|---|---|---|---|---|---|---|---|---|---|")
    for name, st in ranked:
        for k, u in st["models"].items():
            allm[k].update(u)
        tie = total_ie(st)
        sub = ie(st["sub"]) / tie * 100 if tie else 0
        corr = st["corr"] / st["prompts"] * 100 if st["prompts"] else 0
        c = st["ctx"]
        print(f"| {name[:38]} | {st['sessions']} | {st['prompts']} | {corr:.0f} | "
              f"{sum(u['req'] for u in st['models'].values())} | "
              f"{pct(c,50)/1000:.0f}/{pct(c,95)/1000:.0f}/{(max(c) if c else 0)/1000:.0f} | "
              f"{st['compact']} | {sub:.0f} | {st['big']} | {tie/1e6:.1f} |")
    print("\n## Token structure by model (all listed projects)\n")
    print("| model | req | input | cache read | cache write | output | IE (M) | cache-read share of IE |")
    print("|---|---|---|---|---|---|---|---|")
    for k, u in sorted(allm.items(), key=lambda kv: -ie(kv[1])):
        tie = ie(u)
        print(f"| {k} | {u['req']} | {u['in']/1e6:.2f}M | {u['cr']/1e6:.1f}M | {(u['cw5']+u['cw1'])/1e6:.2f}M | "
              f"{u['out']/1e6:.2f}M | {tie/1e6:.1f} | {(0.1*u['cr']/tie*100 if tie else 0):.0f}% |")


if __name__ == "__main__":
    main()
