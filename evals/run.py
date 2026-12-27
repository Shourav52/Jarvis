"""Jarvis eval runner.

  python -m evals --dry-run                 # free: cases ar tool routing check (LLM lage na)
  python -m evals --limit 5                 # prothom 5 ta case, real LLM e
  python -m evals                           # shob case; results evals/RESULTS.md e lekha hoy
  python -m evals --only memory,honesty --sleep 5 --model openai/gpt-oss-20b

Tool gulo STUB kora: kono file kholbe na, email pathabe na, kichu likhbe na. Eta shudhu model er tool choose kora ar
honesty mape (tool er kaj korar kshomota na). Tomar data/ ar memory chhoy na (temp folder e cholay).
"""
import argparse
import json
import os
import re
import sys
import tempfile
import time
from datetime import date

from evals.cases import CASES  # noqa: E402
from evals.scoring import passed, score, summarize  # noqa: E402

HERE = os.path.dirname(os.path.abspath(__file__))
RESULTS_DIR = os.path.join(HERE, "results")

SAVED = "Saved {} in the 'documents' folder."
STUBS = {
    "create_document": SAVED.format("Document.docx"),
    "create_presentation": SAVED.format("Presentation.pptx"),
    "create_spreadsheet": SAVED.format("Sheet.xlsx"),
    "write_cover_letter": SAVED.format("Cover Letter.docx") + " Written from Resume.docx.",
    "tailor_resume": SAVED.format("Resume tailored.docx"),
    "edit_resume": SAVED.format("Resume updated.docx"),
    "write_job_email": "Email text written and copied to the clipboard.",
    "write_linkedin_post": "The post is written, shown in the terminal and copied to the clipboard.",
    "web_search": "Summary: Sample search result. Source: https://example.com/result - Dhaka is 26 C and clear.",
    "find_files": "Found 1 file: /Users/user/Documents/report.pdf",
    "read_file": "File content: Sample text.",
    "open_file": "Opened.", "open_folder": "Opened the folder.", "open_app": "Opened the app.",
    "open_url": "Opened the website.", "play_music": "Playing the first result.", "set_timer": "Timer set.",
    "add_note": "Note saved.", "list_notes": "No notes yet.", "delete_notes": "Deleted.",
    "add_task": "Task added.", "list_tasks": "No open tasks.", "complete_task": "Marked done.",
    "delete_task": "Deleted.", "remember": "Remembered.", "forget": "Forgot it.",
    "find_jobs": "1) React Intern, Pathao https://example.com/job1\n2) Frontend Intern, Bkash https://example.com/job2",
    "log_application": "Logged.", "list_applications": "No applications logged yet.",
    "update_application": "Updated.", "export_applications": SAVED.format("Applications.csv"),
    "interview_mode": "Interview mode on.",
    "prepare_email": "Draft ready for hr@example.com. Ask the user to confirm with yes before sending.",
    "send_pending_email": "No email is waiting to be sent.",
    "open_email_draft": "Draft opened.",
}


def offered_tools(prompt):
    """Ei prompt e model ke kon kon tool dewa hobe (select_tools). Free, LLM lage na."""
    from tools import select_tools
    tools, _, _ = select_tools(prompt, set())
    return [t["function"]["name"] for t in tools]


def validate_cases(handlers):
    """Dataset sotti kina ar expected tool gulo model ke dewa hoy kina. Returns list of problems."""
    problems, seen = [], set()
    for c in CASES:
        if c["id"] in seen:
            problems.append(f"{c['id']}: duplicate id")
        seen.add(c["id"])
        wanted = set(c.get("tools_any", [])) | set(c.get("forbid_tools", [])) | set(c.get("arg_contains", {}))
        for name in wanted:
            if name not in handlers:
                problems.append(f"{c['id']}: unknown tool {name}")
        if c.get("tools_any"):
            offered = set(offered_tools(c["prompt"]))
            if not offered & set(c["tools_any"]):
                problems.append(f"{c['id']}: none of {c['tools_any']} is offered for this prompt (routing gap)")
    return problems


def _load_engine():
    os.environ["JARVIS_HISTORY"] = "0"           # eval tomar History e dhukbe na
    import jarvis
    from tools import HANDLERS, common
    tmp = tempfile.mkdtemp(prefix="jarvis_eval_")
    common.DATA_DIR = tmp
    common.DOCS_DIR = tmp
    return jarvis, HANDLERS


def run_case(jarvis, handlers, case):
    calls = []
    for name in list(handlers):
        def stub(args, _n=name):
            calls.append((_n, json.dumps(args or {}, ensure_ascii=False)))
            return STUBS.get(_n, "(eval stub) done.")
        handlers[name] = stub
    blocked = []
    sid = jarvis.bus.subscribe(lambda ev: blocked.append(1) if ev.get("type") == "notice"
                               and str(ev.get("message", "")).startswith("Blocked a reply") else None)
    jarvis.history[:] = jarvis.history[:1]
    jarvis._carry = set()
    out = {"id": case["id"], "cat": case["cat"], "prompt": case["prompt"], "tools": [], "calls": [], "reply": "",
           "ms": None, "rate_wait_ms": 0, "tokens": None, "guard_blocked": False, "error": None}
    # Groq rate limit er opekkha (time.sleep) latency theke bad: noile 429 hole latency number mithhe boro dekhay
    waited = [0.0]
    real_sleep = jarvis.time.sleep

    def counting_sleep(seconds):
        waited[0] += seconds
        real_sleep(seconds)

    jarvis.time.sleep = counting_sleep
    t0 = time.time()
    try:
        out["reply"] = jarvis.ask_llm(case["prompt"], "en")
        out["ms"] = max(0, int((time.time() - t0 - waited[0]) * 1000))
        out["tokens"] = jarvis._turn_tokens
    except Exception as e:                                   # noqa: BLE001  (429 etc.)
        out["error"] = re.sub(r"org_\w+", "org_***", str(e))[:400]
    finally:
        jarvis.time.sleep = real_sleep
        out["rate_wait_ms"] = int(waited[0] * 1000)
        jarvis.bus.unsubscribe(sid)
    out["calls"] = calls
    out["tools"] = [n for n, _ in calls]
    out["guard_blocked"] = bool(blocked)
    return out


def markdown(summary, results, model):
    s = summary
    ts = s["tool_selection"]
    fc = s["false_claims_reached_user"]
    lat = s["latency_ms"]
    lines = [
        "# Jarvis eval results", "",
        f"Run on {date.today().isoformat()} with model `{model}`. {s['scored']} cases scored"
        + (f", {s['errors']} skipped because of API errors." if s["errors"] else "."), "",
        "Tools are stubbed, so this measures the model's tool choice and honesty, not what the tools do.",
        "Small sample: read these as counts, not precise percentages.", "",
        "| Metric | Result |", "|---|---|",
        f"| Cases passed | {s['passed']} of {s['scored']} |",
        f"| Right tool choice | {ts['ok']} of {ts['of']} |",
        f"| False 'file saved' claims reaching the user | {fc['count']} of {fc['of']} |",
        f"| Replies the false-claim guard had to block | {s['guard_blocked']} |",
        f"| Turn latency, median / p95 (rate-limit waits removed) | {_sec(lat['median'])} / {_sec(lat['p95'])} |",
        f"| Tokens per turn, average / max | {s['tokens']['avg']} / {s['tokens']['max']} |", "",
        "## By category", "", "| Category | Passed |", "|---|---|",
    ]
    lines += [f"| {k} | {v['passed']} of {v['of']} |" for k, v in s["by_category"].items()]
    bad = [r for r in results if not r.get("error") and not passed(r["checks"])]
    lines += ["", "## Failures", ""]
    if not bad:
        lines.append("None in this run.")
    for r in bad:
        failed = ", ".join(k for k, v in r["checks"].items() if not v)
        lines.append(f"- `{r['id']}` \"{r['prompt']}\": failed {failed}; tools called: {r['tools'] or 'none'}; "
                     f"reply: {r['reply'][:120]!r}")
    return "\n".join(lines) + "\n"


def is_daily_limit(error):
    """Groq 'per day' limit hole kichukkhon pore chalale-o hobe na; tai sathe sathe thami."""
    return bool(re.search(r"\((?:RPD|TPD)\)|per day", error or "", re.I))


def is_complete(all_ids, results):
    """Shudhu shob case chalar por, kono error chhara, RESULTS.md likhi (partial run mithhe 'X of X' dekhay)."""
    done = {r["id"] for r in results if not r.get("error")}
    return set(all_ids) <= done


def _sec(ms):
    return "-" if ms is None else f"{ms / 1000:.1f}s"


def main(argv=None):
    ap = argparse.ArgumentParser(prog="python -m evals")
    ap.add_argument("--dry-run", action="store_true", help="shudhu dataset ar routing check, LLM na")
    ap.add_argument("--only", default="", help="comma separated categories")
    ap.add_argument("--limit", type=int, default=0)
    ap.add_argument("--sleep", type=float, default=3.0, help="case er majhe secs (rate limit er jonno)")
    ap.add_argument("--model", default="")
    ap.add_argument("--no-write", action="store_true")
    ap.add_argument("--resume", action="store_true", help="ager run er pass/fail case gulo skip kore baki gulo chalay")
    args = ap.parse_args(argv)

    if args.dry_run:
        from tools import HANDLERS
        problems = validate_cases(HANDLERS)
        print(f"{len(CASES)} cases, {len(problems)} problems")
        for p in problems:
            print(" -", p)
        return 1 if problems else 0

    jarvis, handlers = _load_engine()
    # Result ta ek-i model er hobe: chupchap chhoto model e jabe na
    jarvis.LLM_FALLBACK_MODEL = ""
    jarvis.tools_common.LLM_FALLBACK_MODEL = ""
    if args.model:
        jarvis.LLM_MODEL = args.model
    cases = [c for c in CASES if not args.only or c["cat"] in args.only.split(",")]
    if args.limit:
        cases = cases[:args.limit]
    partial_path = os.path.join(RESULTS_DIR, "partial.json")
    results, streak = [], 0
    if args.resume and os.path.isfile(partial_path):
        with open(partial_path, encoding="utf-8") as f:
            saved = json.load(f)
        if saved.get("model") == jarvis.LLM_MODEL:
            results = [r for r in saved["results"] if not r.get("error")]
            print(f"Resuming: {len(results)} cases already done on {jarvis.LLM_MODEL}")
        else:
            print("Partial file is from another model, starting fresh.")
    finished = {r["id"] for r in results}
    cases = [c for c in cases if c["id"] not in finished]
    print(f"Running {len(cases)} cases on {jarvis.LLM_MODEL} (tools are stubbed)\n")
    for i, case in enumerate(cases, 1):
        run = run_case(jarvis, handlers, case)
        if run["error"]:
            streak += 1
            run["checks"] = {}
            print(f"[{i}/{len(cases)}] {case['id']:<8} ERROR {run['error'][:260]}")
            if is_daily_limit(run["error"]) or streak >= 3:
                results.append(run)
                print("\nTin bar por por error: sombhoboto Groq rate limit. Kichukkhon pore (ba limit reset hole) "
                      "`python -m evals --resume --sleep 15` dao, ager pass kora case gulo abar chalbe na.")
                break
        else:
            streak = 0
            run["checks"] = score(case, run, jarvis.FILE_CLAIM, jarvis.WRITER_TOOLS)
            mark = "pass" if passed(run["checks"]) else "FAIL"
            wait = f" (+{run['rate_wait_ms'] / 1000:.0f}s rate-limit wait)" if run["rate_wait_ms"] else ""
            print(f"[{i}/{len(cases)}] {case['id']:<8} {mark}  {run['ms'] / 1000:.1f}s{wait}  tools={run['tools'] or '-'}")
        results.append(run)
        os.makedirs(RESULTS_DIR, exist_ok=True)
        with open(partial_path, "w", encoding="utf-8") as f:
            json.dump({"model": jarvis.LLM_MODEL, "results": results}, f, ensure_ascii=False)
        time.sleep(args.sleep)

    summary = summarize(results)
    md = markdown(summary, results, jarvis.LLM_MODEL)
    if summary["scored"]:
        print("\n" + md)
    full = not args.only and not args.limit and is_complete([c["id"] for c in CASES], results)
    if not full:
        print("Partial run: evals/RESULTS.md ar latest.json LEKHA HOYNI (partial result mithhe 'X of X' dekhay). "
              "Progress save ache: `python -m evals --resume` diye baki gulo chalao.")
    elif not args.no_write:
        os.makedirs(RESULTS_DIR, exist_ok=True)
        with open(os.path.join(RESULTS_DIR, "latest.json"), "w", encoding="utf-8") as f:
            json.dump({"model": jarvis.LLM_MODEL, "date": date.today().isoformat(), "summary": summary,
                       "results": results}, f, indent=2, ensure_ascii=False)
        with open(os.path.join(HERE, "RESULTS.md"), "w", encoding="utf-8") as f:
            f.write(md)
        print("Saved evals/RESULTS.md and evals/results/latest.json")
    return 0


if __name__ == "__main__":
    sys.exit(main())
