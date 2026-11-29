"""Best-effort repair of JSON object answers from an LLM (shared by the LLM node, AutoPrompt and the
development Storyboard). Pure stdlib, importable without a running ComfyUI."""

from __future__ import annotations


def repair_json_object(text: str) -> str | None:
    """Best-effort repair of a JSON object answer the LLM cut off or dirtied (213: the model
    closed the array but forgot the final `}` - finish_reason stop, complete content, broken
    syntax). Returns a parseable object string, or None when no object can be recovered:
    - takes the text from the first `{`,
    - scans string-aware (quotes + escapes) with a bracket stack,
    - a balanced object that closes before the end -> that prefix (trailing chatter dropped),
    - all strings closed but brackets still open at the end -> strip a trailing comma and
      append the missing closers (the content is complete, only the syntax is broken),
    - a string left open -> the content itself is cut off mid-word -> None (no fabrication;
      the caller fails with its own clear error)."""
    s = str(text or "")
    start = s.find("{")
    if start < 0:
        return None
    s = s[start:]
    stack = []
    in_str = False
    esc = False
    for i, ch in enumerate(s):
        if in_str:
            if esc:
                esc = False
            elif ch == "\\":
                esc = True
            elif ch == '"':
                in_str = False
            continue
        if ch == '"':
            in_str = True
        elif ch in "{[":
            stack.append(ch)
        elif ch in "}]":
            if not stack or (stack[-1] == "{" and ch != "}") or (stack[-1] == "[" and ch != "]"):
                return None
            stack.pop()
            if not stack:
                prefix = s[:i + 1]
                head = prefix[:-1].rstrip()
                if head.endswith(","):   # a trailing comma before the final closer is not JSON
                    prefix = head[:-1] + ch
                return prefix
    if in_str:
        return None
    if not stack:
        return None
    out = s.rstrip()
    if out.endswith(","):
        out = out[:-1]
    for open_ch in reversed(stack):
        out += "}" if open_ch == "{" else "]"
    return out
