import json
import os
import re
from typing import Optional

BYPASS_PHRASES = [
    "just do it", "figure it out", "just go", "skip planning",
    "don't ask", "stop asking", "wing it", "surprise me", "do your thing"
]

TASK_TYPES = ["build", "fix", "research", "refactor"]

QUESTIONS = {
    "build": [
        {"key": "project", "question": "What should I name this project?", "default": ""},
        {"key": "tech_stack", "question": "What tech stack? React + Tailwind by default.", "default": "React + Tailwind"},
        {"key": "details", "question": "Any specific details or requirements?", "default": ""},
    ],
    "fix": [
        {"key": "project", "question": "Which project needs fixing?", "default": ""},
        {"key": "error", "question": "What's the error or issue?", "default": ""},
        {"key": "expected", "question": "What should it do instead?", "default": ""},
    ],
    "research": [
        {"key": "depth", "question": "Quick overview or comprehensive deep-dive?", "default": "quick overview"},
        {"key": "sources", "question": "Any specific sources or sites to check?", "default": ""},
        {"key": "output", "question": "How do you want the output — summary, bullets, or full report?", "default": "summary"},
    ],
    "refactor": [
        {"key": "project", "question": "Which project?", "default": ""},
        {"key": "target", "question": "Which file or module?", "default": ""},
        {"key": "goal", "question": "Goal — readability, performance, or something else?", "default": "readability"},
    ],
}

PROMPTS = {
    "build": "Build a {tech_stack} project called '{project}'. {details}",
    "fix": "Fix the following issue in {project}: {error}. Expected behavior: {expected}.",
    "research": "Research: {topic}. Depth: {depth}. Sources: {sources}. Output: {output}.",
    "refactor": "Refactor {target} in {project} for {goal}.",
}


class TaskPlanner:
    def __init__(self, anthropic_client=None):
        self._client = anthropic_client
        self._task_type: Optional[str] = None
        self._original_request: str = ""
        self._answers: dict = {}
        self._question_list: list = []
        self._current_q: int = 0
        self._active: bool = False

    def is_active(self) -> bool:
        return self._active

    def _should_bypass(self, text: str) -> bool:
        lower = text.lower()
        return any(phrase in lower for phrase in BYPASS_PHRASES)

    async def _classify(self, text: str) -> str:
        lower = text.lower()
        if any(w in lower for w in ["build", "create", "make", "develop", "generate"]):
            return "build"
        if any(w in lower for w in ["fix", "debug", "error", "bug", "broken", "issue"]):
            return "fix"
        if any(w in lower for w in ["research", "find", "search", "look up", "what is", "how does"]):
            return "research"
        if any(w in lower for w in ["refactor", "clean", "improve", "optimize", "restructure"]):
            return "refactor"
        if not self._client:
            return "build"
        try:
            msg = await self._client.messages.create(
                model="claude-haiku-4-5-20251001",
                max_tokens=50,
                system="Classify this request as exactly one of: build, fix, research, refactor. Reply with just the word.",
                messages=[{"role": "user", "content": text}]
            )
            task_type = msg.content[0].text.strip().lower()
            return task_type if task_type in TASK_TYPES else "build"
        except Exception:
            return "build"

    async def start_planning(self, request: str) -> str:
        if self._should_bypass(request):
            return ""
        self._original_request = request
        self._task_type = await self._classify(request)
        self._question_list = QUESTIONS.get(self._task_type, [])
        self._answers = {"topic": request}
        self._current_q = 0
        self._active = True
        return self._next_question()

    def _next_question(self) -> str:
        if self._current_q >= len(self._question_list):
            return ""
        q = self._question_list[self._current_q]
        default = q.get("default", "")
        if default:
            return f"{q['question']} (default: {default})"
        return q["question"]

    def process_answer(self, answer: str) -> str:
        if not self._active or self._current_q >= len(self._question_list):
            return ""
        q = self._question_list[self._current_q]
        value = answer.strip() if answer.strip() else q.get("default", "")
        self._answers[q["key"]] = value
        self._current_q += 1
        if self._current_q >= len(self._question_list):
            prompt = self.build_prompt()
            return f"Right, here's the plan:\n{prompt}\n\nShall I proceed, sir?"
        return self._next_question()

    def handle_confirmation(self, answer: str) -> Optional[str]:
        lower = answer.lower().strip()
        if any(w in lower for w in ["yes", "yeah", "yep", "go", "do it", "proceed", "correct"]):
            self._active = False
            return self.build_prompt()
        elif any(w in lower for w in ["no", "nope", "cancel", "stop", "never mind"]):
            self._active = False
            return None
        elif "modify" in lower or "change" in lower:
            self._current_q = 0
            return self._next_question()
        return None

    def build_prompt(self) -> str:
        template = PROMPTS.get(self._task_type, "{topic}")
        try:
            return template.format(**self._answers)
        except KeyError:
            return self._original_request

    def reset(self):
        self._task_type = None
        self._original_request = ""
        self._answers = {}
        self._question_list = []
        self._current_q = 0
        self._active = False
