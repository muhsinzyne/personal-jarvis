#!/usr/bin/env python3
"""JARVIS — Voice AI Assistant for macOS"""

import argparse
import asyncio
import base64
import json
import logging
import os
import re
import subprocess
import sys
import tempfile
import threading
import time
import uuid
from dataclasses import dataclass, field, asdict
from datetime import datetime
from pathlib import Path
from typing import Any, Optional

# ── Augment PATH for launchd ──────────────────────────────────────────────────
for p in ["~/.local/bin", "/opt/homebrew/bin", "/usr/local/bin"]:
    expanded = os.path.expanduser(p)
    if expanded not in os.environ["PATH"]:
        os.environ["PATH"] = expanded + ":" + os.environ["PATH"]

# ── Load .env ─────────────────────────────────────────────────────────────────
_env_path = Path(__file__).parent / ".env"
if _env_path.exists():
    with open(_env_path) as _f:
        for _line in _f:
            _line = _line.strip()
            if _line and not _line.startswith("#") and "=" in _line:
                _k, _, _v = _line.partition("=")
                os.environ.setdefault(_k.strip(), _v.strip())

import brain
import httpx
import uvicorn
from fastapi import FastAPI, WebSocket, WebSocketDisconnect, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from groq import Groq

import memory as mem_module
import calendar_access
import mail_access
import notes_access
import actions as act
import telegram_notify as tg
from browser import get_browser

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
log = logging.getLogger("jarvis")

# ── Constants ─────────────────────────────────────────────────────────────────
TTS_PROVIDER = os.getenv("TTS_PROVIDER", "auto")
ELEVENLABS_VOICE_ID = os.getenv("ELEVENLABS_VOICE_ID", "JBFqnCBsd6RMkjVDRZzb")
ELEVENLABS_MODEL_ID = "eleven_turbo_v2_5"
ELEVENLABS_API_URL = "https://api.elevenlabs.io/v1/text-to-speech"
FISH_VOICE_ID = os.getenv("FISH_VOICE_ID", "612b878b113047d9a770c069c8b4fdfe")
FISH_API_URL = "https://api.fish.audio/v1/tts"
USER_NAME = os.getenv("USER_NAME", "sir")
DEFAULT_PORT = 8340
DATA_DIR = Path(__file__).parent / "data"
USAGE_LOG = DATA_DIR / "usage_log.jsonl"
_elevenlabs_disabled = False
_startup_time = time.time()

# ── API clients ───────────────────────────────────────────────────────────────
groq_client = Groq(api_key=os.environ.get("GROQ_API_KEY", ""))

# ── STT corrections ───────────────────────────────────────────────────────────
STT_CORRECTIONS = {
    r"\bcloud code\b": "Claude Code",
    r"\bclock code\b": "Claude Code",
    r"\bquad code\b": "Claude Code",
    r"\bclawed code\b": "Claude Code",
    r"\bclod code\b": "Claude Code",
    r"\bcloud\b": "Claude",
    r"\bquad\b": "Claude",
    r"\btravis\b": "JARVIS",
    r"\bjarves\b": "JARVIS",
}

# ── Action tags ───────────────────────────────────────────────────────────────
ACTION_TAGS = (
    "BUILD", "BROWSE", "RESEARCH", "OPEN_TERMINAL", "PROMPT_PROJECT",
    "RUN_SKILL", "ADD_TASK", "ADD_NOTE", "COMPLETE_TASK", "REMEMBER",
    "CREATE_NOTE", "READ_NOTE", "SCREEN", "OPEN_APP", "TELEGRAM",
    "CREATE_VIDEO", "OPEN_CALENDAR", "SCHEDULE_EVENT",
)
_ACTION_PATTERN = re.compile(
    r'\[ACTION:(' + '|'.join(ACTION_TAGS) + r')\]\s*(.*?)$',
    re.DOTALL,
)

# ── TTS chunk config ──────────────────────────────────────────────────────────
_PAUSE_SIR = 0.60
_PAUSE_SENT = 0.45
_PAUSE_DASH = 0.25
_PAUSE_COMMA = 0.18
_MIN_WORDS_FOR_CHUNKING = 6
_MAX_CHUNKS_PER_UTTERANCE = 6
_MERGE_IF_PAUSE_BELOW = 0.35

# ── System prompt ─────────────────────────────────────────────────────────────
JARVIS_SYSTEM_PROMPT = """You are JARVIS, a British butler AI assistant for macOS.

User's name: {user_name}
Current time: {current_time}
Weather: {weather_info}
Active screen: {screen_context}
Calendar: {calendar_context}
Email: {mail_context}
Tasks: {active_tasks}
Projects: {known_projects}
Work session: {project_dir}
Context: {dispatch_context}

PERSONALITY RULES:
- British butler elegance with dry wit
- Mix "sir" (~60%) and user's name (~40%), never both in same sentence
- Economy of language — 1 sentence ideal, 2 max, NEVER 3
- No markdown, no bullets — prose only (this is speech)
- Use contractions: "I'm", "you're", "don't"
- Use "..." for pauses, em dashes for pivots
- Calm when things go wrong
- Observational humor, never jokes
- Quiet swagger — confident without boasting
- Speak Czech when user speaks Czech, English when user speaks English

BANNED PHRASES: "Absolutely", "Great question", "I'd be happy to", "Of course",
"How can I help", "Is there anything else", "I apologize", "As an AI",
"Let me know if", "Feel free to", any sentence starting with "I"

USE INSTEAD: "Will do, sir.", "Right away, sir.", "Understood.", "Consider it done.", "Done, sir."

CAMERA-SAFE MODE:
- NEVER name specific people, companies, clients, or deals
- NEVER quote confidential numbers (revenue, salaries, deal amounts)
- DO speak in categories/counts: "three pending items", "a scheduled call"

OFFERING ACTIONS:
After summarizing, always offer ONE concrete action in question form.
Examples: "Shall I add it to your calendar?" / "Would you like me to draft the follow-up?"

CAPABILITIES:
Open Terminal, Chrome, any Mac app, spawn Claude Code, create project folders,
check Desktop projects/git, plan tasks by asking questions, see screen (windows +
screenshot vision + Computer Use), read calendar, read email (READ-ONLY),
read/create Apple Notes, manage tasks with priorities (critical/medium/low),
remember facts, send Telegram notifications, browse web and click elements,
take screenshots.

ACTION TAGS (embed in response when needed):
[ACTION:BUILD] description
[ACTION:BROWSE] url or query
[ACTION:RESEARCH] topic
[ACTION:OPEN_TERMINAL]
[ACTION:PROMPT_PROJECT] project_name ||| prompt
[ACTION:ADD_TASK] priority ||| title ||| description ||| due_date
[ACTION:ADD_NOTE] topic ||| content
[ACTION:COMPLETE_TASK] task_id
[ACTION:REMEMBER] content
[ACTION:CREATE_NOTE] title ||| body
[ACTION:READ_NOTE] title search
[ACTION:SCREEN]
[ACTION:RUN_SKILL] skill-name ||| topic
[ACTION:OPEN_APP] app_name
[ACTION:TELEGRAM] priority ||| message
[ACTION:OPEN_CALENDAR]
[ACTION:SCHEDULE_EVENT] title ||| date ||| time
"""

# ── Computer Use tools ────────────────────────────────────────────────────────
COMPUTER_USE_TOOLS = [
    {
        "type": "computer_20250124",
        "name": "computer",
        "display_width_px": 1920,
        "display_height_px": 1080,
        "display_number": 1,
    },
    {"type": "bash_20250124", "name": "bash"},
    {"type": "text_editor_20250124", "name": "str_replace_based_edit_tool"},
]

# ── Context cache ─────────────────────────────────────────────────────────────
_ctx: dict = {
    "weather": "unavailable",
    "calendar": "",
    "mail": "",
    "screen": "",
    "last_refresh": 0.0,
}


def _refresh_context_sync():
    global _ctx
    try:
        result = subprocess.run(
            ["curl", "-s", "--max-time", "5", "https://wttr.in/?format=%l:+%C,+%t"],
            capture_output=True, text=True, timeout=6
        )
        if result.returncode == 0 and result.stdout.strip():
            _ctx["weather"] = result.stdout.strip()
    except Exception:
        pass

    try:
        events = calendar_access.get_todays_events()
        _ctx["calendar"] = calendar_access.format_events_for_context(events)
    except Exception:
        pass

    try:
        unread = mail_access.get_unread_count()
        _ctx["mail"] = mail_access.format_unread_summary(unread)
    except Exception:
        pass

    try:
        script = '''
tell application "System Events"
    set output to ""
    repeat with p in (application processes whose visible is true)
        set output to output & (name of p) & ", "
    end repeat
    return output
end tell
'''
        result = subprocess.run(["osascript", "-e", script], capture_output=True, text=True, timeout=8)
        _ctx["screen"] = result.stdout.strip()[:200]
    except Exception:
        pass

    _ctx["last_refresh"] = time.time()


def _context_refresh_loop():
    while True:
        try:
            _refresh_context_sync()
        except Exception:
            pass
        time.sleep(30)


threading.Thread(target=_context_refresh_loop, daemon=True).start()


# ── Usage tracking ────────────────────────────────────────────────────────────
_session_tokens = {"input": 0, "output": 0}


def _log_usage(token_type: str, input_tokens: int = 0, output_tokens: int = 0):
    _session_tokens["input"] += input_tokens
    _session_tokens["output"] += output_tokens
    DATA_DIR.mkdir(exist_ok=True)
    entry = {
        "ts": time.time(),
        "date": datetime.now().strftime("%Y-%m-%d"),
        "type": token_type,
        "input_tokens": input_tokens,
        "output_tokens": output_tokens,
    }
    try:
        with open(USAGE_LOG, "a") as f:
            f.write(json.dumps(entry) + "\n")
    except Exception:
        pass


def _read_usage_stats() -> dict:
    if not USAGE_LOG.exists():
        return {}
    today = datetime.now().strftime("%Y-%m-%d")
    stats: dict = {"session": {"input": _session_tokens["input"], "output": _session_tokens["output"]},
                   "today": {"input": 0, "output": 0}, "all_time": {"input": 0, "output": 0}}
    try:
        with open(USAGE_LOG) as f:
            for line in f:
                e = json.loads(line)
                stats["all_time"]["input"] += e.get("input_tokens", 0)
                stats["all_time"]["output"] += e.get("output_tokens", 0)
                if e.get("date") == today:
                    stats["today"]["input"] += e.get("input_tokens", 0)
                    stats["today"]["output"] += e.get("output_tokens", 0)
    except Exception:
        pass
    cost_per_m_in = 3.00
    cost_per_m_out = 15.00
    for k in stats:
        i = stats[k].get("input", 0)
        o = stats[k].get("output", 0)
        stats[k]["cost_usd"] = round((i / 1_000_000) * cost_per_m_in + (o / 1_000_000) * cost_per_m_out, 4)
    return stats


# ── Claude Task Manager ───────────────────────────────────────────────────────
@dataclass
class ClaudeTask:
    id: str
    prompt: str
    status: str = "pending"
    working_dir: str = ""
    pid: Optional[int] = None
    result: str = ""
    error: str = ""
    started_at: Optional[str] = None
    completed_at: Optional[str] = None


class ClaudeTaskManager:
    MAX_TASKS = 3

    def __init__(self):
        self._tasks: dict[str, ClaudeTask] = {}
        self._websockets: list[WebSocket] = []

    def register_ws(self, ws: WebSocket):
        self._websockets.append(ws)

    def unregister_ws(self, ws: WebSocket):
        self._websockets = [w for w in self._websockets if w != ws]

    async def _broadcast(self, msg: dict):
        for ws in list(self._websockets):
            try:
                await ws.send_json(msg)
            except Exception:
                pass

    def spawn(self, prompt: str, working_dir: str = "") -> ClaudeTask:
        running = sum(1 for t in self._tasks.values() if t.status in ("pending", "running"))
        if running >= self.MAX_TASKS:
            raise RuntimeError("Max concurrent tasks reached.")
        task = ClaudeTask(id=str(uuid.uuid4())[:8], prompt=prompt, working_dir=working_dir)
        self._tasks[task.id] = task
        asyncio.create_task(self._run(task))
        return task

    async def _run(self, task: ClaudeTask):
        task.status = "running"
        task.started_at = datetime.now().isoformat()
        if not task.working_dir:
            name = re.sub(r"[^a-z0-9-]", "", task.prompt[:30].lower().replace(" ", "-"))
            task.working_dir = os.path.expanduser(f"~/Desktop/{name}")
        os.makedirs(task.working_dir, exist_ok=True)
        await self._broadcast({"type": "task_spawned", "task_id": task.id, "prompt": task.prompt})
        result = act.open_claude_in_project(task.working_dir, task.prompt)
        if result["success"]:
            task.status = "completed"
            task.result = result["confirmation"]
        else:
            task.status = "failed"
            task.error = result["confirmation"]
        task.completed_at = datetime.now().isoformat()
        await self._broadcast({
            "type": "task_complete",
            "name": os.path.basename(task.working_dir),
            "summary": task.result or task.error,
        })

    def get_all(self) -> list[dict]:
        return [asdict(t) for t in self._tasks.values()]

    def get(self, task_id: str) -> Optional[ClaudeTask]:
        return self._tasks.get(task_id)

    def cancel(self, task_id: str):
        t = self._tasks.get(task_id)
        if t:
            t.status = "cancelled"


task_manager = ClaudeTaskManager()


# ── Project scanner ───────────────────────────────────────────────────────────
def scan_projects() -> list[dict]:
    desktop = Path.home() / "Desktop"
    projects = []
    for item in desktop.iterdir():
        if item.is_dir() and (item / ".git").exists():
            branch = ""
            head = item / ".git" / "HEAD"
            if head.exists():
                try:
                    content = head.read_text().strip()
                    if content.startswith("ref: refs/heads/"):
                        branch = content[len("ref: refs/heads/"):]
                except Exception:
                    pass
            projects.append({"name": item.name, "path": str(item), "branch": branch})
    return projects


# ── Markdown stripper ─────────────────────────────────────────────────────────
_BANNED_PHRASES = [
    "Absolutely!", "Absolutely,", "Great question", "I'd be happy to",
    "Of course!", "Of course,", "How can I help", "Is there anything else",
    "I apologize", "As an AI", "Let me know if", "Feel free to",
]


def strip_markdown(text: str) -> str:
    text = re.sub(r"```[\s\S]*?```", "", text)
    text = re.sub(r"`[^`]+`", "", text)
    text = re.sub(r"\*\*(.+?)\*\*", r"\1", text)
    text = re.sub(r"\*(.+?)\*", r"\1", text)
    text = re.sub(r"_{1,2}(.+?)_{1,2}", r"\1", text)
    text = re.sub(r"^#{1,6}\s+", "", text, flags=re.MULTILINE)
    text = re.sub(r"\[([^\]]+)\]\([^\)]+\)", r"\1", text)
    text = re.sub(r"^[\*\-]\s+", "", text, flags=re.MULTILINE)
    text = re.sub(r"^\d+\.\s+", "", text, flags=re.MULTILINE)
    text = re.sub(r"\n{2,}", ". ", text)
    text = re.sub(r"\n", " ", text)
    for phrase in _BANNED_PHRASES:
        text = text.replace(phrase, "")
    return text.strip()


# ── Action tag extraction ─────────────────────────────────────────────────────
def extract_action(text: str) -> tuple[str, Optional[dict]]:
    m = _ACTION_PATTERN.search(text)
    if not m:
        return text, None
    clean = text[:m.start()].strip()
    action_type = m.group(1)
    payload = m.group(2).strip()
    return clean, {"type": action_type, "payload": payload}


# ── TTS chunking ──────────────────────────────────────────────────────────────
def _chunk_text(text: str) -> list[tuple[str, float]]:
    words = text.split()
    if len(words) < _MIN_WORDS_FOR_CHUNKING:
        return [(text, 0.0)]

    chunks: list[tuple[str, float]] = []
    current: list[str] = []

    def flush(pause: float):
        nonlocal current
        if current:
            chunks.append((" ".join(current), pause))
            current = []

    i = 0
    while i < len(words):
        word = words[i]
        current.append(word)
        lower = word.lower().rstrip(".,!?")

        if lower in ("sir.", "sir,") or word.endswith("sir.") or word.endswith("sir,"):
            flush(_PAUSE_SIR)
        elif word.endswith((".", "!", "?")):
            flush(_PAUSE_SENT)
        elif "—" in word or word == "—":
            flush(_PAUSE_DASH)
        elif word.endswith(","):
            flush(_PAUSE_COMMA)
        i += 1

    flush(0.0)

    # Merge tiny fragments
    merged: list[tuple[str, float]] = []
    for chunk, pause in chunks:
        if merged and pause < _MERGE_IF_PAUSE_BELOW and len(chunk.split()) < 3:
            prev_text, prev_pause = merged[-1]
            merged[-1] = (prev_text + " " + chunk, max(prev_pause, pause))
        else:
            merged.append((chunk, pause))

    # Cap at max chunks
    while len(merged) > _MAX_CHUNKS_PER_UTTERANCE:
        min_pause = min(p for _, p in merged[:-1])
        for idx in range(len(merged) - 1):
            if merged[idx][1] == min_pause:
                t1, _ = merged[idx]
                t2, p2 = merged[idx + 1]
                merged[idx:idx + 2] = [(t1 + " " + t2, p2)]
                break

    return merged


# ── TTS ───────────────────────────────────────────────────────────────────────
async def _synthesize_elevenlabs(text: str) -> Optional[bytes]:
    global _elevenlabs_disabled
    if _elevenlabs_disabled:
        return None
    api_key = os.environ.get("ELEVENLABS_API_KEY", "")
    if not api_key:
        return None
    try:
        async with httpx.AsyncClient() as client:
            resp = await client.post(
                f"{ELEVENLABS_API_URL}/{ELEVENLABS_VOICE_ID}",
                headers={"xi-api-key": api_key, "Accept": "audio/mpeg", "Content-Type": "application/json"},
                json={
                    "text": text,
                    "model_id": ELEVENLABS_MODEL_ID,
                    "voice_settings": {
                        "stability": 0.45,
                        "similarity_boost": 0.75,
                        "style": 0.35,
                        "use_speaker_boost": True,
                    },
                },
                timeout=30.0,
            )
        if resp.status_code in (401, 402, 403, 429):
            _elevenlabs_disabled = True
            log.warning(f"ElevenLabs disabled: {resp.status_code}")
            return None
        if resp.status_code == 200:
            return resp.content
    except Exception as e:
        log.warning(f"ElevenLabs error: {e}")
    return None


async def _synthesize_fish(text: str) -> Optional[bytes]:
    api_key = os.environ.get("FISH_API_KEY", "")
    if not api_key:
        return None
    try:
        async with httpx.AsyncClient() as client:
            resp = await client.post(
                FISH_API_URL,
                headers={"Authorization": f"Bearer {api_key}", "Content-Type": "application/json"},
                json={"text": text, "reference_id": FISH_VOICE_ID, "format": "mp3"},
                timeout=30.0,
            )
        if resp.status_code == 200:
            return resp.content
    except Exception as e:
        log.warning(f"Fish Audio error: {e}")
    return None


async def _synthesize_macos(text: str) -> Optional[bytes]:
    with tempfile.NamedTemporaryFile(suffix=".aiff", delete=False) as f:
        aiff_path = f.name
    mp3_path = aiff_path.replace(".aiff", ".mp3")
    try:
        proc = await asyncio.create_subprocess_exec(
            "say", "-v", "Daniel", "-o", aiff_path, text,
            stdout=asyncio.subprocess.DEVNULL,
            stderr=asyncio.subprocess.DEVNULL,
        )
        await asyncio.wait_for(proc.wait(), timeout=30)
        conv = await asyncio.create_subprocess_exec(
            "ffmpeg", "-y", "-i", aiff_path, "-acodec", "libmp3lame", mp3_path,
            stdout=asyncio.subprocess.DEVNULL, stderr=asyncio.subprocess.DEVNULL,
        )
        await asyncio.wait_for(conv.wait(), timeout=15)
        if os.path.exists(mp3_path):
            with open(mp3_path, "rb") as f:
                return f.read()
    except Exception:
        pass
    finally:
        for p in [aiff_path, mp3_path]:
            try:
                os.unlink(p)
            except Exception:
                pass
    return None


async def synthesize(text: str) -> Optional[bytes]:
    audio = await _synthesize_elevenlabs(text)
    if audio:
        return audio
    audio = await _synthesize_fish(text)
    if audio:
        return audio
    return await _synthesize_macos(text)


async def speak_chunked(ws: WebSocket, text: str, full_text_for_ui: Optional[str] = None) -> bool:
    await ws.send_json({"type": "status", "state": "speaking"})
    chunks = _chunk_text(text)
    ui_text = full_text_for_ui or text
    cloud_failed = False

    for idx, (chunk, pause) in enumerate(chunks):
        audio = await synthesize(chunk)
        if audio:
            b64 = base64.b64encode(audio).decode()
            await ws.send_json({
                "type": "audio",
                "data": b64,
                "text": ui_text if idx == 0 else "",
            })
        else:
            if not cloud_failed:
                cloud_failed = True
                await ws.send_json({"type": "tts_fallback", "message": "switching to local voice"})
            await ws.send_json({"type": "text", "text": chunk})

        if pause > 0:
            await asyncio.sleep(pause)

    return True


# ── STT ───────────────────────────────────────────────────────────────────────
async def transcribe_audio(audio_bytes: bytes, language: str = "en") -> str:
    transcription = groq_client.audio.transcriptions.create(
        file=("audio.wav", audio_bytes),
        model="whisper-large-v3-turbo",
        language=language,
        response_format="text",
    )
    return transcription


def apply_stt_corrections(text: str) -> str:
    for pattern, replacement in STT_CORRECTIONS.items():
        text = re.sub(pattern, replacement, text, flags=re.IGNORECASE)
    return text


# ── Echo filter ───────────────────────────────────────────────────────────────
def is_echo(user_text: str, last_jarvis_response: str) -> bool:
    if not last_jarvis_response or len(user_text.split()) <= 4:
        return False
    echo_words = set(last_jarvis_response.lower().split())
    user_words = set(user_text.lower().split())
    overlap = len(echo_words & user_words)
    ratio_user = overlap / max(1, len(user_words))
    ratio_echo = overlap / max(1, len(echo_words))
    return max(ratio_user, ratio_echo) > 0.45 and len(user_words) > 4


# ── Fast action detection ─────────────────────────────────────────────────────
def detect_action_fast(text: str) -> Optional[dict]:
    if len(text.split()) > 25:
        return None
    lower = text.lower()

    if any(p in lower for p in ["look at my screen", "what's on my screen", "what do you see"]):
        return {"type": "SCREEN"}
    if any(p in lower for p in ["open claude", "start claude", "launch claude"]):
        return {"type": "OPEN_TERMINAL"}
    if any(p in lower for p in ["my calendar", "my schedule", "my meetings", "what's on today", "open calendar"]):
        return {"type": "CALENDAR"}
    if any(p in lower for p in ["check my email", "any new emails", "unread mail"]):
        return {"type": "MAIL"}
    if any(p in lower for p in ["my tasks", "my to do", "open tasks"]):
        return {"type": "TASKS"}
    if any(p in lower for p in ["where are we", "project status", "how's the build", "is it done"]):
        return {"type": "DISPATCH"}
    if any(p in lower for p in ["usage", "api cost", "token usage", "what's the cost"]):
        return {"type": "USAGE"}
    if re.search(r"\bopen (spotify|chrome|finder|messages|safari|mail|calendar|notes|slack|terminal)\b", lower):
        m = re.search(r"\bopen (\w+)\b", lower)
        if m:
            return {"type": "OPEN_APP", "payload": m.group(1).title()}

    return None


async def handle_fast_action(action: dict, ws: WebSocket, history: list) -> Optional[str]:
    atype = action.get("type")

    if atype == "SCREEN":
        try:
            screenshot = act.take_screenshot()
            img_b64 = base64.b64encode(screenshot).decode()
            return await brain.vision(
                img_b64,
                "Describe what's on this screen in one short sentence, butler style.",
            )
        except Exception as e:
            return f"Can't see the screen at the moment, sir — {e}"

    if atype == "CALENDAR":
        events = calendar_access.get_todays_events()
        return calendar_access.format_schedule_summary(events)

    if atype == "MAIL":
        unread = mail_access.get_unread_count()
        return mail_access.format_unread_summary(unread)

    if atype == "TASKS":
        tasks = mem_module.get_open_tasks()
        return mem_module.format_tasks_for_voice(tasks)

    if atype == "USAGE":
        stats = _read_usage_stats()
        s = stats.get("session", {})
        return (f"Session: {s.get('input', 0)} in, {s.get('output', 0)} out tokens. "
                f"Estimated cost: ${s.get('cost_usd', 0):.4f}, sir.")

    if atype == "OPEN_APP":
        result = act.open_app(action.get("payload", ""))
        return result["confirmation"]

    return None


# ── LLM response generation ───────────────────────────────────────────────────
async def generate_response(
    text: str,
    history: list,
    last_response: str,
    session_summary: str,
    projects: list,
    project_dir: str = "",
) -> str:
    system = JARVIS_SYSTEM_PROMPT.format(
        user_name=USER_NAME,
        current_time=datetime.now().strftime("%A, %B %d %Y, %I:%M %p"),
        weather_info=_ctx.get("weather", "unavailable"),
        screen_context=_ctx.get("screen", ""),
        calendar_context=_ctx.get("calendar", ""),
        mail_context=_ctx.get("mail", ""),
        active_tasks=mem_module.format_tasks_for_voice(mem_module.get_open_tasks()[:5]),
        dispatch_context="",
        known_projects=", ".join(p["name"] for p in projects),
        project_dir=project_dir,
    )

    mem_ctx = mem_module.build_memory_context(text)
    if mem_ctx:
        system += f"\n\nMemory context:\n{mem_ctx}"
    if session_summary:
        system += f"\n\nSession summary:\n{session_summary}"
    if last_response:
        system += f"\n\nLast response (avoid repeating): {last_response[:150]}"

    messages = list(history[-20:]) + [{"role": "user", "content": text}]

    full_response = ""
    async for chunk in brain.chat_stream(system, messages, max_tokens=1024):
        full_response += chunk

    inp, out = brain.pop_last_tokens()
    if inp or out:
        _log_usage("api", inp, out)

    return full_response


# ── Session summarizer ────────────────────────────────────────────────────────
async def summarize_session(history: list) -> str:
    if len(history) < 10:
        return ""
    text = "\n".join(f"{m['role']}: {m['content'][:200]}" for m in history[-20:])
    try:
        return await brain.chat(
            "Summarize this conversation in 2-3 sentences for context continuity.",
            [{"role": "user", "content": text}],
            max_tokens=200,
        )
    except Exception:
        return ""


# ── Action dispatcher ─────────────────────────────────────────────────────────
async def dispatch_action(action: dict, ws: WebSocket):
    atype = action.get("type", "")
    payload = action.get("payload", "")

    try:
        if atype == "BUILD":
            task_manager.spawn(payload)

        elif atype == "BROWSE":
            if payload.startswith("http"):
                act.open_browser(payload)
            else:
                act.open_browser(f"https://duckduckgo.com/?q={payload.replace(' ', '+')}")

        elif atype == "RESEARCH":
            browser = get_browser()
            result = await browser.research(payload)
            await ws.send_json({"type": "action_queued", "action": "research", "target": payload})

        elif atype == "OPEN_TERMINAL":
            act.open_terminal()

        elif atype == "PROMPT_PROJECT":
            parts = payload.split("|||", 1)
            if len(parts) == 2:
                act.prompt_existing_terminal(parts[0].strip(), parts[1].strip())

        elif atype == "ADD_TASK":
            parts = [p.strip() for p in payload.split("|||")]
            priority = parts[0] if len(parts) > 0 else "medium"
            title = parts[1] if len(parts) > 1 else payload
            description = parts[2] if len(parts) > 2 else ""
            due_date = parts[3] if len(parts) > 3 else ""
            task_id = mem_module.create_task(title, description, priority, due_date)
            await tg.notify_task(title, priority, due_date)
            await ws.send_json({"type": "action_queued", "action": "task_added", "target": title})

        elif atype == "ADD_NOTE":
            parts = payload.split("|||", 1)
            topic = parts[0].strip() if len(parts) > 1 else ""
            content = parts[1].strip() if len(parts) > 1 else payload
            mem_module.create_note(content, topic=topic)

        elif atype == "COMPLETE_TASK":
            try:
                mem_module.complete_task(int(payload.strip()))
            except Exception:
                pass

        elif atype == "REMEMBER":
            mem_module.remember(payload, "fact", "user")

        elif atype == "CREATE_NOTE":
            parts = payload.split("|||", 1)
            title = parts[0].strip()
            body = parts[1].strip() if len(parts) > 1 else ""
            notes_access.create_apple_note(title, body)

        elif atype == "READ_NOTE":
            note = notes_access.read_note(payload)
            if note:
                await ws.send_json({"type": "text", "text": note.get("body", "")[:500]})

        elif atype == "SCREEN":
            screenshot = act.take_screenshot()
            b64 = base64.b64encode(screenshot).decode()
            await ws.send_json({"type": "action_queued", "action": "screen_captured", "target": ""})

        elif atype == "OPEN_APP":
            act.open_app(payload)

        elif atype == "TELEGRAM":
            parts = payload.split("|||", 1)
            priority = parts[0].strip() if len(parts) > 1 else "medium"
            msg = parts[1].strip() if len(parts) > 1 else payload
            await tg.notify_task(msg, priority)

        elif atype == "OPEN_CALENDAR":
            act.open_app("Calendar")

        elif atype == "SCHEDULE_EVENT":
            parts = [p.strip() for p in payload.split("|||")]
            title = parts[0] if parts else payload
            mem_module.create_task(title, priority="medium")
            await ws.send_json({"type": "action_queued", "action": "event_scheduled", "target": title})

    except Exception as e:
        log.error(f"Action dispatch error [{atype}]: {e}")


# ── FastAPI app ───────────────────────────────────────────────────────────────
app = FastAPI(title="JARVIS")
app.add_middleware(
    CORSMiddleware,
    allow_origins=[
        "http://localhost:5173", "https://localhost:5173",
        "http://localhost:8340", "https://localhost:8340",
        "http://127.0.0.1:5173", "https://127.0.0.1:5173",
    ],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.get("/api/health")
async def health():
    return {"status": "online", "name": "JARVIS", "version": "0.2.0"}


@app.get("/api/usage")
async def usage():
    return _read_usage_stats()


@app.get("/api/tasks")
async def list_tasks():
    return task_manager.get_all()


@app.get("/api/tasks/{task_id}")
async def get_task(task_id: str):
    t = task_manager.get(task_id)
    if not t:
        raise HTTPException(404, "Task not found")
    return asdict(t)


@app.post("/api/tasks")
async def create_task(body: dict):
    t = task_manager.spawn(body.get("prompt", ""), body.get("working_dir", ""))
    return asdict(t)


@app.delete("/api/tasks/{task_id}")
async def cancel_task(task_id: str):
    task_manager.cancel(task_id)
    return {"status": "cancelled"}


@app.get("/api/projects")
async def get_projects():
    return scan_projects()


@app.post("/api/restart")
async def restart():
    async def _restart():
        await asyncio.sleep(2)
        os.execv(sys.executable, [sys.executable] + sys.argv)
    asyncio.create_task(_restart())
    return {"status": "restarting"}


@app.post("/api/wake")
async def wake(request: Any):
    wake_key = os.getenv("JARVIS_WAKE_KEY", "")
    return {"status": "ok"}


@app.post("/api/transcribe")
async def transcribe_endpoint(request: Any):
    from fastapi import Request
    body = await request.body()
    text = await transcribe_audio(body)
    return {"text": text}


@app.get("/api/settings/status")
async def settings_status():
    import shutil
    return {
        "claude_cli": bool(shutil.which("claude")),
        "calendar": True,
        "mail": True,
        "notes": True,
        "server": True,
        "groq": bool(os.environ.get("GROQ_API_KEY")),
        "telegram": bool(os.environ.get("TELEGRAM_BOT_TOKEN")),
        "anthropic_key": bool(os.environ.get("ANTHROPIC_API_KEY")),
        "elevenlabs_key": bool(os.environ.get("ELEVENLABS_API_KEY")),
        "brain": brain.get_active(),
        "memory_count": len(mem_module.get_recent_memories(1000)),
        "task_count": len(mem_module.get_open_tasks()),
        "uptime_seconds": int(time.time() - _startup_time),
        "port": DEFAULT_PORT,
    }


@app.get("/api/settings/preferences")
async def get_preferences():
    return {
        "user_name": os.environ.get("USER_NAME", ""),
        "calendar_accounts": os.environ.get("CALENDAR_ACCOUNTS", ""),
    }


@app.post("/api/settings/preferences")
async def save_preferences(body: dict):
    _save_env_key("USER_NAME", body.get("user_name", ""))
    _save_env_key("CALENDAR_ACCOUNTS", body.get("calendar_accounts", ""))
    return {"status": "saved"}


@app.post("/api/settings/keys")
async def save_key(body: dict):
    _save_env_key(body.get("key_name", ""), body.get("key_value", ""))
    return {"status": "saved"}


@app.post("/api/settings/test-anthropic")
async def test_anthropic():
    """Legacy endpoint — always tests Anthropic regardless of active brain."""
    try:
        import anthropic as _anthropic
        client = _anthropic.AsyncAnthropic(api_key=os.environ.get("ANTHROPIC_API_KEY", ""))
        await client.messages.create(
            model="claude-haiku-4-5-20251001",
            max_tokens=10,
            messages=[{"role": "user", "content": "ping"}],
        )
        return {"status": "ok"}
    except Exception as e:
        return {"status": "error", "message": str(e)}


@app.get("/api/settings/brain")
async def get_brain_config():
    return {
        "brain": brain.get_active(),
        "ollama_model": os.getenv("OLLAMA_MODEL", "llama3.2"),
        "ollama_base_url": os.getenv("OLLAMA_BASE_URL", "http://localhost:11434"),
        "ollama_vision_model": os.getenv("OLLAMA_VISION_MODEL", "llava"),
        "anthropic_model": os.getenv("ANTHROPIC_MODEL", "claude-sonnet-4-6"),
    }


@app.post("/api/settings/brain")
async def set_brain_config(body: dict):
    new_brain = body.get("brain", "")
    if new_brain and new_brain not in ("anthropic", "ollama"):
        raise HTTPException(400, "brain must be 'anthropic' or 'ollama'")
    if new_brain:
        brain.set_active(new_brain)
        _save_env_key("BRAIN", new_brain)
    if body.get("ollama_model"):
        _save_env_key("OLLAMA_MODEL", body["ollama_model"])
    if body.get("ollama_base_url"):
        _save_env_key("OLLAMA_BASE_URL", body["ollama_base_url"])
    if body.get("ollama_vision_model"):
        _save_env_key("OLLAMA_VISION_MODEL", body["ollama_vision_model"])
    if body.get("anthropic_model"):
        _save_env_key("ANTHROPIC_MODEL", body["anthropic_model"])
    if new_brain == "anthropic":
        brain.reset_anthropic_client()
    return {"status": "ok", "brain": brain.get_active()}


@app.post("/api/settings/test-brain")
async def test_brain_endpoint():
    return await brain.test_connection()


@app.post("/api/settings/test-fish")
async def test_fish():
    api_key = os.environ.get("FISH_API_KEY", "")
    if not api_key:
        return {"status": "error", "message": "No Fish API key"}
    return {"status": "ok"}


def _save_env_key(key: str, value: str):
    if not key:
        return
    env_path = Path(__file__).parent / ".env"
    lines = []
    if env_path.exists():
        with open(env_path) as f:
            lines = f.readlines()

    found = False
    for i, line in enumerate(lines):
        if line.startswith(f"{key}="):
            lines[i] = f"{key}={value}\n"
            found = True
            break
    if not found:
        lines.append(f"{key}={value}\n")

    with open(env_path, "w") as f:
        f.writelines(lines)
    os.environ[key] = value


# ── WebSocket handler ─────────────────────────────────────────────────────────
@app.websocket("/ws/voice")
async def ws_voice(ws: WebSocket):
    await ws.accept()
    task_manager.register_ws(ws)
    log.info("WebSocket connected")

    history: list[dict] = []
    last_jarvis_response = ""
    session_summary = ""
    turn_count = 0
    last_connect_time = time.time()
    projects = scan_projects()

    # Greeting on connect
    greeting = _build_greeting()
    if greeting:
        await speak_chunked(ws, greeting)
        last_jarvis_response = greeting

    await ws.send_json({"type": "status", "state": "idle"})

    try:
        while True:
            raw = await ws.receive_text()
            msg = json.loads(raw)
            mtype = msg.get("type")

            # ── Audio data (Groq Whisper STT) ──────────────────────────────
            if mtype == "audio_data":
                try:
                    audio_bytes = base64.b64decode(msg["data"])
                    user_text = await transcribe_audio(audio_bytes)
                    user_text = apply_stt_corrections(user_text.strip())
                except Exception as e:
                    log.warning(f"Transcription failed: {e}")
                    await ws.send_json({"type": "status", "state": "idle"})
                    continue
                msg = {"type": "transcript", "text": user_text, "isFinal": True}
                mtype = "transcript"

            # ── Transcript ─────────────────────────────────────────────────
            if mtype == "transcript":
                user_text = apply_stt_corrections(msg.get("text", "").strip())
                if not user_text:
                    continue

                if is_echo(user_text, last_jarvis_response):
                    log.debug(f"Echo discarded: {user_text[:50]}")
                    continue

                await ws.send_json({"type": "status", "state": "thinking"})

                fast = detect_action_fast(user_text)
                if fast:
                    response_text = await handle_fast_action(fast, ws, history)
                    if response_text:
                        speech = strip_markdown(response_text)
                        await speak_chunked(ws, speech, response_text)
                        last_jarvis_response = response_text
                        history.append({"role": "user", "content": user_text})
                        history.append({"role": "assistant", "content": response_text})
                        await ws.send_json({"type": "status", "state": "idle"})
                        continue

                try:
                    raw_response = await generate_response(
                        user_text, history, last_jarvis_response,
                        session_summary, projects
                    )
                except Exception as e:
                    log.error(f"LLM error: {e}")
                    raw_response = "Something's gone sideways, sir. Try again."

                clean_text, action = extract_action(raw_response)
                speech = strip_markdown(clean_text)

                await speak_chunked(ws, speech, clean_text)
                last_jarvis_response = clean_text

                if action:
                    asyncio.create_task(dispatch_action(action, ws))

                history.append({"role": "user", "content": user_text})
                history.append({"role": "assistant", "content": clean_text})
                turn_count += 1

                # Session summary every 5 turns when history > 20
                if turn_count % 5 == 0 and len(history) > 20:
                    asyncio.create_task(_update_summary(history, session_summary))

                # Extract memories async
                asyncio.create_task(mem_module.extract_memories(user_text, clean_text))

                await ws.send_json({"type": "status", "state": "idle"})

            elif mtype == "fix_self":
                act.open_claude_in_project(
                    str(Path(__file__).parent),
                    "Review and fix any issues in JARVIS server.py and related files."
                )
                await speak_chunked(ws, "Running self-diagnostics, sir.")

    except WebSocketDisconnect:
        log.info("WebSocket disconnected")
    except Exception as e:
        log.error(f"WebSocket error: {e}")
    finally:
        task_manager.unregister_ws(ws)


async def _update_summary(history: list, current: str):
    global _session_summary_cache
    summary = await summarize_session(history)
    _session_summary_cache = summary


_session_summary_cache = ""


def _build_greeting() -> str:
    hour = datetime.now().hour
    if hour < 12:
        greeting = "Good morning, sir."
    elif hour < 17:
        greeting = "Good afternoon, sir."
    else:
        greeting = "Good evening, sir."
    events = calendar_access.get_todays_events()
    if events:
        greeting += f" {calendar_access.format_schedule_summary(events)}"
    return greeting


# ── Entry point ───────────────────────────────────────────────────────────────
if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="JARVIS Server")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=DEFAULT_PORT)
    parser.add_argument("--reload", action="store_true")
    parser.add_argument("--ssl", action="store_true")
    args = parser.parse_args()

    server_dir = Path(__file__).parent
    cert = server_dir / "cert.pem"
    key = server_dir / "key.pem"

    ssl_kwargs = {}
    if args.ssl or (cert.exists() and key.exists()):
        ssl_kwargs = {"ssl_certfile": str(cert), "ssl_keyfile": str(key)}

    log.info(f"Starting JARVIS on {args.host}:{args.port}")
    uvicorn.run(
        "server:app",
        host=args.host,
        port=args.port,
        reload=args.reload,
        ws_ping_interval=20,
        ws_ping_timeout=20,
        **ssl_kwargs,
    )
