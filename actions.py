import asyncio
import os
import re
import subprocess
import tempfile
import time


def open_browser(url: str, browser: str = "chrome") -> dict:
    app = "Google Chrome" if browser == "chrome" else "Firefox"
    safe_url = url.replace('"', '\\"')
    script = f'''
tell application "{app}"
    activate
    open location "{safe_url}"
end tell
'''
    try:
        subprocess.run(["osascript", "-e", script], capture_output=True, timeout=15)
        return {"success": True, "confirmation": f"Opened {url} in {app}."}
    except Exception as e:
        return {"success": False, "confirmation": str(e)}


def open_terminal(command: str = "") -> dict:
    if command:
        safe_cmd = command.replace('"', '\\"').replace("\\", "\\\\")
        script = f'''
tell application "Terminal"
    activate
    do script "{safe_cmd}"
end tell
'''
    else:
        script = '''
tell application "Terminal"
    activate
    do script ""
end tell
'''
    try:
        subprocess.run(["osascript", "-e", script], capture_output=True, timeout=15)
        return {"success": True, "confirmation": "Terminal opened."}
    except Exception as e:
        return {"success": False, "confirmation": str(e)}


def open_claude_in_project(project_dir: str, prompt: str) -> dict:
    try:
        os.makedirs(project_dir, exist_ok=True)
        prompt_file = os.path.join(project_dir, ".jarvis_prompt.md")
        with open(prompt_file, "w") as f:
            f.write(prompt)
        safe_dir = project_dir.replace('"', '\\"')
        script = f'''
tell application "Terminal"
    activate
    do script "cd \\"{safe_dir}\\" && cat .jarvis_prompt.md | claude -p --dangerously-skip-permissions | tee .jarvis_output.txt"
end tell
'''
        subprocess.run(["osascript", "-e", script], capture_output=True, timeout=15)
        return {"success": True, "confirmation": f"Claude Code started in {project_dir}."}
    except Exception as e:
        return {"success": False, "confirmation": str(e)}


def prompt_existing_terminal(project_name: str, prompt: str) -> dict:
    safe_prompt = prompt.replace('"', '\\"').replace("\n", " ")
    script = f'''
tell application "Terminal"
    activate
    set targetWindow to missing value
    repeat with w in windows
        if (name of w) contains "{project_name}" then
            set targetWindow to w
            exit repeat
        end if
    end repeat
    if targetWindow is missing value then
        set targetWindow to front window
    end if
    tell application "System Events"
        tell process "Terminal"
            keystroke "{safe_prompt}"
            key code 36
        end tell
    end tell
end tell
'''
    try:
        subprocess.run(["osascript", "-e", script], capture_output=True, timeout=15)
        return {"success": True, "confirmation": f"Prompt sent to {project_name}."}
    except Exception as e:
        return {"success": False, "confirmation": str(e)}


def get_chrome_tab_info() -> dict:
    script = '''
tell application "Google Chrome"
    set t to title of active tab of front window
    set u to URL of active tab of front window
    return t & "|||" & u
end tell
'''
    try:
        result = subprocess.run(
            ["osascript", "-e", script], capture_output=True, text=True, timeout=10
        )
        raw = result.stdout.strip()
        p = raw.split("|||")
        if len(p) >= 2:
            return {"title": p[0], "url": p[1]}
    except Exception:
        pass
    return {"title": "", "url": ""}


async def monitor_build(project_dir: str, ws, synthesize_fn) -> None:
    output_file = os.path.join(project_dir, ".jarvis_output.txt")
    start = time.time()
    while time.time() - start < 600:
        if os.path.exists(output_file):
            with open(output_file) as f:
                content = f.read()
            if "JARVIS_DONE" in content or len(content) > 100:
                await ws.send_json({"type": "task_complete", "name": os.path.basename(project_dir), "summary": content[-500:]})
                return
        await asyncio.sleep(5)


def _generate_project_name(prompt: str) -> str:
    words = re.findall(r"[a-zA-Z]+", prompt.lower())
    stop = {"a", "an", "the", "for", "and", "or", "but", "with", "that", "this", "to", "of", "in", "on", "me", "build", "make", "create"}
    meaningful = [w for w in words if w not in stop and len(w) > 2][:4]
    return "-".join(meaningful) if meaningful else "project"


def execute_action(intent: dict, projects: list) -> dict:
    action = intent.get("action", "")
    target = intent.get("target", "")

    if action == "BUILD":
        name = _generate_project_name(target)
        project_dir = os.path.expanduser(f"~/Desktop/{name}")
        return {**open_claude_in_project(project_dir, target), "project_dir": project_dir}
    elif action == "BROWSE":
        if target.startswith("http"):
            return open_browser(target)
        return open_browser(f"https://duckduckgo.com/?q={target}")
    elif action == "OPEN_TERMINAL":
        return open_terminal()
    elif action == "OPEN_APP":
        return open_app(target)
    return {"success": False, "confirmation": "Unknown action."}


def open_app(app_name: str) -> dict:
    safe = app_name.replace('"', '\\"')
    script = f'tell application "{safe}" to activate'
    try:
        subprocess.run(["osascript", "-e", script], capture_output=True, timeout=15)
        return {"success": True, "confirmation": f"Opened {app_name}."}
    except Exception as e:
        return {"success": False, "confirmation": str(e)}


def take_screenshot() -> bytes:
    with tempfile.NamedTemporaryFile(suffix=".png", delete=False) as f:
        path = f.name
    try:
        subprocess.run(["screencapture", "-x", path], check=True, timeout=10)
        with open(path, "rb") as f:
            data = f.read()
        return data
    finally:
        try:
            os.unlink(path)
        except Exception:
            pass
