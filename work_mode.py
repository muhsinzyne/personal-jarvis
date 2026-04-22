import asyncio
import json
import os
import shutil
import time
from dataclasses import dataclass, asdict
from typing import Optional

SESSION_FILE = os.path.join(os.path.dirname(__file__), "data", "active_session.json")

CASUAL_PHRASES = [
    "hello", "hi", "hey", "good morning", "good evening", "how are you",
    "what time", "what's the time", "what's the weather", "thanks", "thank you",
    "ok", "okay", "cool", "great", "got it", "sure", "yep", "nope",
]


@dataclass
class WorkSession:
    working_dir: str = ""
    project_name: str = ""
    message_count: int = 0
    started_at: float = 0.0

    def save(self):
        os.makedirs(os.path.dirname(SESSION_FILE), exist_ok=True)
        with open(SESSION_FILE, "w") as f:
            json.dump(asdict(self), f)

    @classmethod
    def load(cls) -> Optional["WorkSession"]:
        if not os.path.exists(SESSION_FILE):
            return None
        try:
            with open(SESSION_FILE) as f:
                data = json.load(f)
            return cls(**data)
        except Exception:
            return None

    def clear(self):
        if os.path.exists(SESSION_FILE):
            os.unlink(SESSION_FILE)

    def start(self, working_dir: str, project_name: str):
        self.working_dir = working_dir
        self.project_name = project_name
        self.message_count = 0
        self.started_at = time.time()
        self.save()

    async def send(self, user_text: str) -> str:
        claude_path = shutil.which("claude") or os.path.expanduser("~/.local/bin/claude")
        cmd = [claude_path, "-p", "--output-format", "text", "--dangerously-skip-permissions"]
        if self.message_count > 0:
            cmd.append("--continue")

        try:
            proc = await asyncio.create_subprocess_exec(
                *cmd,
                stdin=asyncio.subprocess.PIPE,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE,
                cwd=self.working_dir,
            )
            stdout, _ = await asyncio.wait_for(
                proc.communicate(input=user_text.encode()),
                timeout=300
            )
            self.message_count += 1
            self.save()
            return stdout.decode().strip()
        except asyncio.TimeoutError:
            return "The operation timed out, sir."
        except Exception as e:
            return f"Error: {e}"

    def stop(self):
        self.clear()

    def restore(self) -> bool:
        session = WorkSession.load()
        if session and os.path.isdir(session.working_dir):
            self.working_dir = session.working_dir
            self.project_name = session.project_name
            self.message_count = session.message_count
            self.started_at = session.started_at
            return True
        return False


def is_casual_question(text: str) -> bool:
    lower = text.lower().strip()
    if len(lower.split()) <= 4:
        return True
    for phrase in CASUAL_PHRASES:
        if lower.startswith(phrase) or lower == phrase:
            return True
    return False
