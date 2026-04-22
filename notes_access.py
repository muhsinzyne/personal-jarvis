import subprocess
import re


def _run_notes_script(script: str, timeout: int = 20) -> str:
    try:
        result = subprocess.run(
            ["osascript", "-e", script],
            capture_output=True, text=True, timeout=timeout
        )
        return result.stdout.strip()
    except Exception:
        return ""


def get_recent_notes(count: int = 10) -> list[dict]:
    script = f'''
tell application "Notes"
    set output to ""
    set noteList to notes
    set noteList to items 1 thru (min of {count} and (count of noteList)) of noteList
    repeat with n in noteList
        set t to name of n
        set d to (modification date of n) as string
        set f to name of container of n
        set output to output & t & "|||" & d & "|||" & f & linefeed
    end repeat
    return output
end tell
'''
    raw = _run_notes_script(script)
    notes = []
    for line in raw.splitlines():
        p = line.split("|||")
        if len(p) >= 3:
            notes.append({"title": p[0], "date": p[1], "folder": p[2]})
    return notes


def read_note(title_match: str) -> dict:
    safe = title_match.replace('"', '\\"')
    script = f'''
tell application "Notes"
    set matchedNote to first note whose name contains "{safe}"
    return name of matchedNote & "|||" & body of matchedNote
end tell
'''
    raw = _run_notes_script(script, timeout=20)
    if not raw:
        return {}
    p = raw.split("|||", 1)
    if len(p) < 2:
        return {}
    return {"title": p[0], "body": p[1][:3000]}


def search_notes_apple(query: str, count: int = 5) -> list[dict]:
    safe = query.replace('"', '\\"')
    script = f'''
tell application "Notes"
    set output to ""
    set matches to notes whose name contains "{safe}" or body contains "{safe}"
    set matches to items 1 thru (min of {count} and (count of matches)) of matches
    repeat with n in matches
        set output to output & (name of n) & "|||" & ((modification date of n) as string) & linefeed
    end repeat
    return output
end tell
'''
    raw = _run_notes_script(script)
    notes = []
    for line in raw.splitlines():
        p = line.split("|||")
        if len(p) >= 2:
            notes.append({"title": p[0], "date": p[1]})
    return notes


def _body_to_html(body: str) -> str:
    lines = body.split("\n")
    html_lines = []
    for line in lines:
        if not line.strip():
            html_lines.append("<br>")
        elif re.match(r"^- \[ \] ", line):
            text = line[6:]
            html_lines.append(f'<ul><li><input type="checkbox"> {text}</li></ul>')
        elif re.match(r"^- ", line):
            html_lines.append(f"<ul><li>{line[2:]}</li></ul>")
        elif re.match(r"^# ", line):
            html_lines.append(f"<h2>{line[2:]}</h2>")
        else:
            html_lines.append(f"<div>{line}</div>")
    return "".join(html_lines)


def create_apple_note(title: str, body: str, folder: str = "Notes") -> bool:
    html_body = _body_to_html(body)
    safe_title = title.replace('"', '\\"')
    safe_folder = folder.replace('"', '\\"')
    safe_body = html_body.replace('"', '\\"').replace("\n", "")
    script = f'''
tell application "Notes"
    tell folder "{safe_folder}"
        make new note with properties {{name:"{safe_title}", body:"{safe_body}"}}
    end tell
end tell
'''
    raw = _run_notes_script(script, timeout=15)
    return True


def get_note_folders() -> list[str]:
    script = '''
tell application "Notes"
    set output to ""
    repeat with f in folders
        set output to output & (name of f) & linefeed
    end repeat
    return output
end tell
'''
    raw = _run_notes_script(script)
    return [line.strip() for line in raw.splitlines() if line.strip()]
