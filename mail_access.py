import subprocess
import time
import re

_mail_running = False


def _ensure_mail_running():
    global _mail_running
    if not _mail_running:
        script = 'tell application "Mail" to launch'
        subprocess.run(["osascript", "-e", script], capture_output=True, timeout=10)
        time.sleep(2)
        _mail_running = True


def _run_mail_script(script: str, timeout: int = 20) -> str:
    try:
        result = subprocess.run(
            ["osascript", "-e", script],
            capture_output=True, text=True, timeout=timeout
        )
        return result.stdout.strip()
    except Exception:
        return ""


def get_unread_count() -> dict:
    _ensure_mail_running()
    script = '''
tell application "Mail"
    set output to ""
    set total to 0
    repeat with a in accounts
        set cnt to unread count of inbox of a
        set total to total + cnt
        set output to output & (name of a) & "|||" & cnt & linefeed
    end repeat
    return (total as string) & "|||ACCOUNTS|||" & output
end tell
'''
    raw = _run_mail_script(script)
    if not raw:
        return {"total": 0, "accounts": {}}
    parts = raw.split("|||ACCOUNTS|||")
    total = int(parts[0]) if parts[0].strip().isdigit() else 0
    accounts = {}
    if len(parts) > 1:
        for line in parts[1].splitlines():
            p = line.split("|||")
            if len(p) >= 2 and p[1].strip().isdigit():
                accounts[p[0].strip()] = int(p[1].strip())
    return {"total": total, "accounts": accounts}


def get_recent_messages(count: int = 10) -> list[dict]:
    _ensure_mail_running()
    script = f'''
tell application "Mail"
    set output to ""
    set msgs to (messages of inbox whose date received >= (current date) - 7 * days)
    set msgs to items 1 thru (min of {count} and (count of msgs)) of msgs
    repeat with m in msgs
        set s to sender of m
        set sub to subject of m
        set d to (date received of m) as string
        set r to read status of m
        set prev to (first {150} characters of content of m)
        set output to output & s & "|||" & sub & "|||" & d & "|||" & r & "|||" & prev & linefeed
    end repeat
    return output
end tell
'''
    raw = _run_mail_script(script, timeout=30)
    msgs = []
    for line in raw.splitlines():
        p = line.split("|||")
        if len(p) >= 5:
            msgs.append({
                "sender": p[0],
                "subject": p[1],
                "date": p[2],
                "read": p[3] == "true",
                "preview": p[4][:150],
            })
    return msgs


def get_unread_messages(count: int = 10) -> list[dict]:
    msgs = get_recent_messages(count * 2)
    return [m for m in msgs if not m["read"]][:count]


def search_mail(query: str, count: int = 10) -> list[dict]:
    _ensure_mail_running()
    safe_query = query.replace('"', '\\"')
    script = f'''
tell application "Mail"
    set output to ""
    set msgs to (messages of inbox whose subject contains "{safe_query}" or sender contains "{safe_query}")
    set msgs to items 1 thru (min of {count} and (count of msgs)) of msgs
    repeat with m in msgs
        set output to output & (sender of m) & "|||" & (subject of m) & "|||" & ((date received of m) as string) & "|||" & (read status of m) & "|||" & linefeed
    end repeat
    return output
end tell
'''
    raw = _run_mail_script(script)
    msgs = []
    for line in raw.splitlines():
        p = line.split("|||")
        if len(p) >= 4:
            msgs.append({"sender": p[0], "subject": p[1], "date": p[2], "read": p[3] == "true", "preview": ""})
    return msgs


def read_message(subject_match: str) -> dict:
    _ensure_mail_running()
    safe = subject_match.replace('"', '\\"')
    script = f'''
tell application "Mail"
    set msgs to (messages of inbox whose subject contains "{safe}")
    if (count of msgs) = 0 then return ""
    set m to item 1 of msgs
    return (sender of m) & "|||" & (subject of m) & "|||" & ((date received of m) as string) & "|||" & content of m
end tell
'''
    raw = _run_mail_script(script, timeout=30)
    if not raw:
        return {}
    p = raw.split("|||", 3)
    if len(p) < 4:
        return {}
    return {"sender": p[0], "subject": p[1], "date": p[2], "content": p[3][:3000]}


def _short_sender(sender: str) -> str:
    m = re.match(r"^(.+?)\s*<", sender)
    if m:
        return m.group(1).strip()
    return sender.split("@")[0]


def format_unread_summary(unread: dict) -> str:
    total = unread.get("total", 0)
    if total == 0:
        return "Inbox is clear, sir."
    accounts = unread.get("accounts", {})
    parts = [f"{name} {cnt}" for name, cnt in accounts.items() if cnt > 0]
    return f"You have {total} unread message{'s' if total > 1 else ''}: {', '.join(parts)}."


def format_messages_for_voice(messages: list) -> str:
    if not messages:
        return "No messages, sir."
    if len(messages) == 1:
        m = messages[0]
        return f"One message from {_short_sender(m['sender'])}: {m['subject']}."
    return f"{len(messages)} messages, most recently from {_short_sender(messages[0]['sender'])}: {messages[0]['subject']}."
