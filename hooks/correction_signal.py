"""UserPromptSubmit hook: inject a short self-improvement reminder only when the
prompt carries a correction or "remember this" signal. Silent otherwise, so it
costs nothing on ordinary turns. Adapted from pskoett/self-improvement (MIT).
"""
import json
import re
import sys

CORRECTION = (
    r"(?<!对)不对|不是这样|不是这个意思|不是我想要|(?<![没不])错了|你理解错|理解偏了|我说的是|我的意思是"
    r"|你漏了|漏掉|没说到点|答非所问|太长了|太啰嗦|看着难受|看得难受|又来了|说过了|别再|不要再"
    r"|什么玩意|\bwrong\b|\bactually\b|\bnot what i\b"
)
REMEMBER = r"记住|以后都|以后别|下次注意|存成\s*skill|写进.*(CLAUDE|规则)"


def main() -> None:
    raw = sys.stdin.buffer.read().decode("utf-8", errors="replace")
    try:
        prompt = json.loads(raw).get("prompt", "")
    except (ValueError, AttributeError):
        return
    if not isinstance(prompt, str) or not prompt.strip():
        return
    if not (re.search(CORRECTION, prompt, re.I) or re.search(REMEMBER, prompt, re.I)):
        return
    note = (
        "<self-improvement-reminder>This prompt may contain a correction or a "
        "'remember this' request. After answering, decide whether it is a reusable "
        "collaboration preference; if so, log it per the self-improvement skill "
        "(~/.claude/learnings/collab.md). Skip one-off fixes and study content."
        "</self-improvement-reminder>"
    )
    out = {"hookSpecificOutput": {"hookEventName": "UserPromptSubmit", "additionalContext": note}}
    sys.stdout.buffer.write(json.dumps(out).encode("ascii"))


if __name__ == "__main__":
    main()
