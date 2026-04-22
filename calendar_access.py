import asyncio
import os
import re
import subprocess
import time
from datetime import datetime, date
from typing import Optional

CALENDAR_ACCOUNTS = os.getenv("CALENDAR_ACCOUNTS", "")

_cache: dict = {"events": [], "last_refresh": 0.0}
_CACHE_TTL = 300


def _ensure_calendar_running():
    script = 'tell application "Calendar" to launch'
    subprocess.run(["osascript", "-e", script], capture_output=True, timeout=10)
    time.sleep(2)


def _parse_applescript_date(s: str) -> Optional[datetime]:
    s = s.strip()
    patterns = [
        "%A, %B %d, %Y at %I:%M:%S %p",
        "%A, %B %d, %Y at %I:%M:%S\u202f%p",
    ]
    for pat in patterns:
        try:
            return datetime.strptime(s, pat)
        except Exception:
            pass
    try:
        cleaned = re.sub(r"\s+", " ", s)
        cleaned = re.sub(r"(\d{4}) at", r"\1", cleaned)
        return datetime.strptime(cleaned, "%A, %B %d, %Y %I:%M:%S %p")
    except Exception:
        pass
    return None


def _fetch_calendar_events(cal_name: str, timeout: int = 12) -> list[dict]:
    safe_name = cal_name.replace('"', '\\"')
    script = f'''
tell application "Calendar"
    try
        set cal to calendar "{safe_name}"
        set dateList to start date of every event of cal
        set summaryList to summary of every event of cal
        set allDayList to allday event of every event of cal
        set output to ""
        repeat with i from 1 to count of dateList
            set output to output & ((item i of dateList) as string) & "|||" & (item i of summaryList) & "|||" & (item i of allDayList) & linefeed
        end repeat
        return output
    on error
        return ""
    end try
end tell
'''
    try:
        result = subprocess.run(
            ["osascript", "-e", script],
            capture_output=True, text=True, timeout=timeout
        )
        output = result.stdout.strip()
    except Exception:
        return []

    today = date.today()
    events = []
    for line in output.splitlines():
        parts = line.split("|||")
        if len(parts) < 3:
            continue
        date_str, title, all_day_str = parts[0], parts[1], parts[2].strip()
        dt = _parse_applescript_date(date_str)
        if dt and dt.date() == today:
            events.append({
                "calendar": cal_name,
                "title": title,
                "start": dt.strftime("%H:%M") if not (all_day_str == "true") else "All day",
                "start_dt": dt,
                "all_day": all_day_str == "true",
            })
    return events


def _get_all_calendars() -> list[str]:
    script = '''
tell application "Calendar"
    set calNames to {}
    repeat with c in calendars
        set end of calNames to name of c
    end repeat
    return calNames
end tell
'''
    try:
        result = subprocess.run(
            ["osascript", "-e", script],
            capture_output=True, text=True, timeout=15
        )
        raw = result.stdout.strip()
        if raw:
            return [n.strip() for n in raw.split(",") if n.strip()]
    except Exception:
        pass
    return []


def refresh_cache():
    _ensure_calendar_running()
    if CALENDAR_ACCOUNTS:
        cal_names = [a.strip() for a in CALENDAR_ACCOUNTS.split(",") if a.strip()]
    else:
        cal_names = _get_all_calendars()

    all_events = []
    batch_size = 2
    for i in range(0, len(cal_names), batch_size):
        batch = cal_names[i:i + batch_size]
        for name in batch:
            try:
                all_events.extend(_fetch_calendar_events(name))
            except Exception:
                pass

    all_events.sort(key=lambda e: (not e["all_day"], e.get("start_dt") or datetime.min))
    _cache["events"] = all_events
    _cache["last_refresh"] = time.time()


def get_todays_events() -> list[dict]:
    if not _cache["events"] and _cache["last_refresh"] == 0.0:
        try:
            refresh_cache()
        except Exception:
            pass
    return _cache["events"]


def get_upcoming_events(hours: int = 4) -> list[dict]:
    events = get_todays_events()
    now = datetime.now()
    cutoff = now.timestamp() + hours * 3600
    return [
        e for e in events
        if not e["all_day"] and e.get("start_dt") and now.timestamp() <= e["start_dt"].timestamp() <= cutoff
    ]


def format_events_for_context(events: list) -> str:
    if not events:
        return "No events today."
    lines = []
    for e in events:
        lines.append(f"- {e['start']}: {e['title']} ({e['calendar']})")
    return "\n".join(lines)


def format_schedule_summary(events: list) -> str:
    if not events:
        return "Your schedule is clear today, sir."
    return f"You have {len(events)} event{'s' if len(events) > 1 else ''} today."
