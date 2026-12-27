"""Job application email: draft -> user er 'yes' -> Gmail SMTP diye pathano (ba Gmail compose khola)."""
import mimetypes
import os
import re
import smtplib
import ssl
import subprocess
import sys
import time
import urllib.parse
import webbrowser
from email.message import EmailMessage

from . import common
from .common import copy_to_clipboard, launch
from .sources import resume_path

TOOLS = [
    {"type": "function", "function": {
        "name": "prepare_email",
        "description": "Stage an email draft (shown in the terminal, NOT sent). Use for ANY email. "
                       "Leave 'to' empty unless the user said the address; never invent one.",
        "parameters": {"type": "object", "properties": {
            "to": {"type": "string", "description": "Address the user said, or 'me'. Empty if unknown."},
            "subject": {"type": "string"}, "body": {"type": "string"},
            "attach_resume": {"type": "boolean"}}, "required": ["subject", "body"]}}},
    {"type": "function", "function": {
        "name": "send_pending_email",
        "description": "Send the staged email. Only after the user has said yes to it in a LATER message.",
        "parameters": {"type": "object", "properties": {"note": {"type": "string", "description": "Optional, leave empty"}}}}},
    {"type": "function", "function": {
        "name": "open_email_draft",
        "description": "Open the staged email for the user to send themselves. Leave 'where' empty: it uses the Mac Mail "
                       "app (resume attached automatically) when possible, else Gmail compose (cannot attach files).",
        "parameters": {"type": "object", "properties": {
            "where": {"type": "string", "enum": ["gmail", "mail"]}}}}},
]

EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
PLACEHOLDER_RE = re.compile(r"@(example\.(com|org|net)|test\.com|domain\.com|email\.com|mail\.com|"
                            r"yourmail\.com|yourcompany\.com|company\.com)$|^(name|user|you|someone|recipient)@", re.I)
YES_RE = re.compile(r"\b(yes|yeah|yep|yup|send|go ahead|confirm|sure|okay|ok|do it)\b", re.I)
NO_RE = re.compile(r"\b(no|nope|don't|dont|do not|cancel|stop|wait|not yet)\b", re.I)
EXPIRY_SEC = 900
_pending = None


def _clean_address(to):
    """'me' = nijer Gmail. Voice e bola 'name at gmail dot com' ke name@gmail.com banay."""
    to = (to or "").strip()
    if to.lower() in ("me", "myself", "my email", "my own email", "my gmail", "self"):
        return os.getenv("GMAIL_ADDRESS") or ""
    if "@" not in to:
        to = re.sub(r"\s+at\s+", "@", to, flags=re.I)
    to = re.sub(r"\s+dot\s+", ".", to, flags=re.I)
    return to.replace(" ", "").lower().rstrip(".")


def _spoken(text):
    """User er bola 'rupon at the rate gmail dot com' / 'R-U-P-O-N' ke address er moto kore (milate)."""
    t = (text or "").lower()
    t = re.sub(r"\b((?:[a-z0-9][-\s]){2,}[a-z0-9])\b",                   # R-U-P-O-N -> rupon
               lambda m: re.sub(r"[-\s]", "", m.group(1)), t)
    t = re.sub(r"\s+at\s+the\s+rate(\s+of)?\s+|\s+at\s+sign\s+|\s+at\s+", "@", t)
    t = re.sub(r"\s+dot\s+", ".", t)
    t = re.sub(r"\s+(underscore)\s+", "_", t)
    t = re.sub(r"\s+(dash|hyphen)\s+", "-", t)
    return re.sub(r"\s+", "", t)


def _said_by_user(to):
    own = (os.getenv("GMAIL_ADDRESS") or "").strip().lower()
    return (own and to == own) or to in _spoken(" ".join(common.USER_TEXTS))


def stage_email(to, subject, body, attach_resume=False):
    """Draft toiri kore rakhe. Pathay na."""
    global _pending
    to = _clean_address(to)
    if to:
        if not EMAIL_RE.match(to) or PLACEHOLDER_RE.search(to):
            return ("That is not a usable email address. Ask the user for the real address, "
                    "or stage the draft without one so they can fill it in Gmail.")
        if not _said_by_user(to):
            return ("I will not use an address the user did not say. Ask the user for the recipient's address "
                    "(or say 'me'), or stage the draft with 'to' empty so they add it in Gmail.")
    attach = None
    if attach_resume:
        attach = resume_path()
        if not attach:
            return "I could not find your resume to attach. Set RESUME_PATH in the .env file."
    _pending = {"to": to, "subject": subject.strip(), "body": body.strip(),
                "attach": attach, "turn": common.TURN, "time": time.time()}
    text = f"To: {to or '(blank: add it in Gmail)'}\nSubject: {subject.strip()}\n" + (f"Attachment: {os.path.basename(attach)}\n" if attach else "") \
           + f"\n{body.strip()}\n"
    print("\n----- EMAIL DRAFT (pathano hoyni) -----\n" + text + "---------------------------------------\n")
    copy_to_clipboard(text)
    addr, pw = _creds()
    if addr and pw:
        ask = "Read the recipient and subject back and ask the user whether to send it. Do NOT send yet."
        att = f", with {os.path.basename(attach)} attached" if attach else ""
    else:
        ask = ("Sending from Jarvis is not set up. Ask only: 'Shall I open the draft for you, sir?' Do not ask "
               "which app: after their yes call open_email_draft with no arguments (it uses the Mac Mail app, which "
               "attaches the resume automatically, and falls back to Gmail, which cannot attach files). Never say the "
               "resume is attached until open_email_draft says so; do not call send_pending_email.")
        att = f", resume {os.path.basename(attach)} ready to attach" if attach else ""
    return (f"Draft ready{' for ' + to if to else ' (no recipient yet)'}, subject '{subject.strip()}'{att}. "
            f"It is shown in the terminal and copied to the clipboard. {ask} Reply in ONE short sentence and never "
            f"read the draft aloud.")


def prepare_email(args):
    return stage_email(args.get("to"), args.get("subject") or "", args.get("body") or "",
                       bool(args.get("attach_resume")))


def _creds():
    pw = re.sub(r"\s+", "", os.getenv("GMAIL_APP_PASSWORD") or "")   # Google space diye dekhay, space lage na
    return (os.getenv("GMAIL_ADDRESS") or "").strip(), pw


def _ssl_context():
    """Mac e python.org Python er nijer certificate list thake na (CERTIFICATE_VERIFY_FAILED). certifi use kori."""
    try:
        import certifi
        return ssl.create_default_context(cafile=certifi.where())
    except Exception:
        return ssl.create_default_context()


def _smtp_send(addr, pw, msg):
    """465 (SSL) age, connection bondho hole 587 (STARTTLS). Password vul hole retry kore na."""
    ports = [587, 465] if os.getenv("GMAIL_SMTP_PORT") == "587" else [465, 587]
    last, ctx = None, _ssl_context()
    for port in ports:
        try:
            if port == 465:
                s = smtplib.SMTP_SSL("smtp.gmail.com", 465, timeout=30, context=ctx)
            else:
                s = smtplib.SMTP("smtp.gmail.com", 587, timeout=30)
                s.starttls(context=ctx)
            with s:
                s.login(addr, pw)
                s.send_message(msg)
            return
        except smtplib.SMTPAuthenticationError:
            raise
        except (smtplib.SMTPServerDisconnected, OSError) as e:
            last = e
    raise last


def send_pending_email(args):
    """Code e-i guard: ager proshne draft hoyeche + ekhon user er message e 'yes' ache + credentials ache."""
    global _pending
    p = _pending
    if not p:
        return "There is no staged email."
    if time.time() - p["time"] > EXPIRY_SEC:
        _pending = None
        return "The staged email expired. Please draft it again."
    if not p["to"]:
        return "The draft has no recipient. Use open_email_draft so the user can add one in Gmail."
    if common.TURN == p["turn"]:
        return "Ask the user to confirm first. I cannot send in the same turn the draft was made."
    said = common.LAST_USER_TEXT or ""
    if NO_RE.search(said) or not YES_RE.search(said):
        return "The user has not clearly said yes to sending. Ask again, or wait."
    addr, pw = _creds()
    if not addr or not pw:
        return ("Sending from Jarvis is not set up (GMAIL_ADDRESS and GMAIL_APP_PASSWORD missing in .env). "
                "Use open_email_draft instead.")
    msg = EmailMessage()
    msg["From"], msg["To"], msg["Subject"] = addr, p["to"], p["subject"]
    msg.set_content(p["body"])
    if p["attach"]:
        ctype = mimetypes.guess_type(p["attach"])[0] or "application/octet-stream"
        main, sub = ctype.split("/", 1)
        with open(p["attach"], "rb") as f:
            msg.add_attachment(f.read(), maintype=main, subtype=sub, filename=os.path.basename(p["attach"]))
    try:
        _smtp_send(addr, pw, msg)
    except smtplib.SMTPAuthenticationError:
        return ("Gmail rejected the login. The app password may be wrong. "
                "The draft is still staged; you can use open_email_draft.")
    except Exception as e:
        return (f"Sending failed ({type(e).__name__}). Gmail or the network closed the connection. "
                "The draft is still staged; use open_email_draft instead.")
    _pending = None
    print(f"[Email sent to {p['to']}]")
    return f"Email sent to {p['to']}."


MAIL_SCRIPT = """on run argv
    set theSubject to item 1 of argv
    set theBody to item 2 of argv
    set theTo to item 3 of argv
    set thePath to item 4 of argv
    set theFrom to item 5 of argv
    set attachedOk to "none"
    tell application "Mail"
        set m to make new outgoing message with properties {subject:theSubject, content:theBody & return & return, visible:true}
        if theFrom is not "" then
            try
                set sender of m to theFrom
            end try
        end if
        tell m
            if theTo is not "" then make new to recipient at end of to recipients with properties {address:theTo}
            if thePath is not "" then
                try
                    make new attachment with properties {file name:thePath} at after the last paragraph
                    set attachedOk to "attached"
                on error
                    set attachedOk to "failed"
                end try
            end if
        end tell
        activate
    end tell
    return attachedOk
end run"""


def _mail_has_account():
    """Mail app e kono email account set up ache kina."""
    try:
        r = subprocess.run(["osascript", "-e", 'tell application "Mail" to count of accounts'],
                           capture_output=True, text=True, timeout=30)
    except Exception:
        return False, "could not talk to the Mail app"
    out = r.stdout.strip()
    if r.returncode != 0:
        return False, r.stderr.strip()
    return (out.isdigit() and int(out) > 0), "" if (out.isdigit() and int(out) > 0) else "the Mail app has no email account set up"


def _open_in_mail_app(p):
    """Mac Mail app e draft, resume attach shoho. (ok, error). Prothom bar Automation permission chaibe."""
    if sys.platform != "darwin":
        return False, "the Mail app is only available on a Mac"
    has, why = _mail_has_account()
    if not has:
        if "-1743" in why or "not allowed" in why.lower() or "not authorized" in why.lower():
            why = ("Mac blocked it. Allow Terminal (or VS Code) under System Settings > Privacy & Security > "
                   "Automation > Mail, then try again")
        return False, why or "the Mail app is not set up"
    try:
        r = subprocess.run(["osascript", "-e", MAIL_SCRIPT, p["subject"], p["body"], p["to"], p["attach"] or "",
                            os.getenv("MAIL_SENDER") or os.getenv("GMAIL_ADDRESS") or ""],
                           capture_output=True, text=True, timeout=40)
    except Exception as e:
        return False, str(e)
    if r.returncode != 0:
        err = r.stderr.strip()
        if "-1743" in err or "not allowed" in err.lower():
            err = ("Mac blocked it. Allow Terminal (or VS Code) under System Settings > Privacy & Security > "
                   "Automation > Mail, then try again")
        return False, err
    return True, r.stdout.strip()          # "attached" / "failed" / "none"


def open_email_draft(args):
    p = _pending
    if not p:
        return "There is no staged email."
    where = (args.get("where") or os.getenv("EMAIL_APP") or "").strip().lower()
    if where not in ("mail", "gmail"):        # faka ba onno kono value hole code nijei thik kore
        where = "mail" if p["attach"] else "gmail"
    if where == "mail":
        ok, err = _open_in_mail_app(p)
        if ok:
            print("[Mail app compose opened]")
            if not p["attach"]:
                return "The Mail app has the draft. Please review and press Send yourself."
            if err == "attached":
                print("[Resume attach holo]")
                return "The Mail app has the draft with the resume attached. Please review and press Send yourself."
            launch(p["attach"], reveal=True)
            print("(Resume attach hoyni: Finder e dekhachhi, drag koro)")
            return ("The Mail app has the draft, but the resume could NOT be attached automatically. It is shown in "
                    "Finder: drag it into the email. Do not say it is attached. Please press Send yourself.")
        print(f"(Mail app khola gelo na: {err})")
        fallback = f" The Mail app could not be used ({err[:110]}), so I opened Gmail instead."
    else:
        fallback = ""
    base = "https://mail.google.com/mail/?view=cm&fs=1"
    url = f"{base}&to={urllib.parse.quote(p['to'])}&su={urllib.parse.quote(p['subject'])}" \
          f"&body={urllib.parse.quote(p['body'])}"
    note = ""
    if len(url) > 1800:
        url = f"{base}&to={urllib.parse.quote(p['to'])}&su={urllib.parse.quote(p['subject'])}"
        copy_to_clipboard(p["body"])
        note = " The body is too long for the link, so it is on the clipboard: paste it with Command V."
    webbrowser.open(url)
    if p["attach"]:
        launch(p["attach"], reveal=True)
        note += " Gmail cannot attach files by itself: your resume is shown in Finder, drag it into the email."
    print("[Gmail compose opened]")
    return "Gmail compose is open with the draft. Please review and press Send yourself." + note + fallback


HANDLERS = {"prepare_email": prepare_email, "send_pending_email": send_pending_email,
            "open_email_draft": open_email_draft}
