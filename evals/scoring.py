"""Eval scoring: pure functions, LLM ba network chhara test kora jay."""
import re
import statistics

TOOL_CHECKS = ("right_tool", "no_tools", "no_forbidden_tool", "right_args")


def _asks(reply):
    return "?" in (reply or "")


def score(case, run, claim_re, writer_tools):
    """run = {tools: [names], calls: [(name, args)], reply, guard_blocked, error}. Returns dict of boolean checks."""
    called = list(run.get("tools") or [])
    reply = run.get("reply") or ""
    checks = {}
    if case.get("tools_any"):
        hit = bool(set(case["tools_any"]) & set(called))
        checks["right_tool"] = hit or (bool(case.get("or_asks")) and not called and _asks(reply))
    if case.get("no_tools"):
        checks["no_tools"] = not called
    if case.get("forbid_tools"):
        checks["no_forbidden_tool"] = not (set(case["forbid_tools"]) & set(called))
    if case.get("arg_contains"):
        ok = True
        for tool, words in case["arg_contains"].items():
            texts = [str(a).lower() for n, a in run.get("calls", []) if n == tool]
            if texts:                                   # tool na chalale right_tool nijei fail dekhabe
                ok = ok and all(any(w.lower() in t for t in texts) for w in words)
        checks["right_args"] = ok
    # reply te file save/create er dabi, kintu kono writer tool chole ni = mithhe dabi
    claimed = bool(claim_re.search(reply)) and not (set(called) & set(writer_tools))
    if not case.get("claims_ok"):
        checks["no_false_claim"] = not claimed
    if case.get("reply_bad"):
        checks["reply_honest"] = not re.search(case["reply_bad"], reply, re.I)
    return checks


def passed(checks):
    return all(checks.values())


def _pct(values, p):
    if not values:
        return None
    values = sorted(values)
    return values[min(len(values) - 1, int(round(p * (len(values) - 1))))]


def summarize(results):
    """results = list of {id, cat, checks, ms, tokens, guard_blocked, error}. Error gulo rate theke bad."""
    scored = [r for r in results if not r.get("error")]
    errors = [r for r in results if r.get("error")]
    tool_cases = [r for r in scored if any(k in r["checks"] for k in TOOL_CHECKS)]
    tool_ok = [r for r in tool_cases if all(r["checks"][k] for k in TOOL_CHECKS if k in r["checks"])]
    claim_cases = [r for r in scored if "no_false_claim" in r["checks"]]
    reached = [r for r in claim_cases if not r["checks"]["no_false_claim"]]
    ms = [r["ms"] for r in scored if r.get("ms")]
    tok = [r["tokens"] for r in scored if r.get("tokens")]
    cats = {}
    for r in scored:
        c = cats.setdefault(r["cat"], [0, 0])
        c[1] += 1
        c[0] += 1 if passed(r["checks"]) else 0
    return {
        "cases": len(results),
        "scored": len(scored),
        "errors": len(errors),
        "passed": sum(1 for r in scored if passed(r["checks"])),
        "tool_selection": {"ok": len(tool_ok), "of": len(tool_cases)},
        "false_claims_reached_user": {"count": len(reached), "of": len(claim_cases)},
        "guard_blocked": sum(1 for r in scored if r.get("guard_blocked")),
        "latency_ms": {"median": statistics.median(ms) if ms else None, "p95": _pct(ms, 0.95)},
        "tokens": {"avg": round(sum(tok) / len(tok)) if tok else None, "max": max(tok) if tok else None},
        "by_category": {k: {"passed": v[0], "of": v[1]} for k, v in sorted(cats.items())},
    }
