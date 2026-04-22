import { createOrb, type OrbState } from "./orb.ts";
import { createSocket } from "./ws.ts";
import { createVoiceInput, createAudioPlayer } from "./voice.ts";
import { initSettings, checkFirstTimeSetup } from "./settings.ts";

type AppState = "idle" | "listening" | "thinking" | "speaking";

const statusEl = document.getElementById("status-text")!;
const errorEl = document.getElementById("error-text")!;
const toastContainer = document.getElementById("toast-container")!;

const canvas = document.getElementById("orb-canvas") as HTMLCanvasElement;
const orb = createOrb(canvas);
const socket = createSocket();
const audioPlayer = createAudioPlayer();
const voiceInput = createVoiceInput();

audioPlayer.ensureUnlocked();
orb.setAnalyser(audioPlayer.getAnalyser());
initSettings();

let appState: AppState = "idle";
let isMuted = false;
let hasConnected = false;

function setState(next: AppState) {
  appState = next;
  orb.setState(next as OrbState);

  const labels: Record<AppState, string> = {
    idle: "listening...",
    listening: "listening...",
    thinking: "thinking...",
    speaking: "speaking...",
  };
  statusEl.textContent = labels[next];
}

function showToast(text: string, type: "info" | "error" = "info", duration = 4000) {
  const el = document.createElement("div");
  el.className = `toast${type === "error" ? " error" : ""}`;
  el.textContent = text;
  toastContainer.appendChild(el);
  setTimeout(() => el.remove(), duration);
}

function showError(text: string, duration = 5000) {
  errorEl.textContent = text;
  errorEl.classList.add("visible");
  setTimeout(() => errorEl.classList.remove("visible"), duration);
}

// Voice input
voiceInput.onTranscript((text) => {
  if (isMuted) return;
  audioPlayer.stop();
  socket.send({ type: "transcript", text, isFinal: true });
  setState("thinking");
});

voiceInput.onError((err) => showError(err));

// Audio player finished
audioPlayer.onFinished(() => {
  setTimeout(() => {
    setState("idle");
    if (!isMuted) voiceInput.resume();
  }, 800);
});

// WebSocket messages
socket.onMessage((msg) => {
  const type = msg.type as string;

  if (type === "audio") {
    if (msg.data) {
      setState("speaking");
      voiceInput.pause();
      audioPlayer.enqueue(msg.data as string);
    } else {
      setState("idle");
    }
  } else if (type === "status") {
    const state = msg.state as string;
    if (state === "thinking" || state === "working") {
      setState("thinking");
      voiceInput.pause();
      if (state === "working") statusEl.textContent = "working...";
    } else if (state === "idle") {
      if (appState !== "speaking") setState("idle");
    }
  } else if (type === "text") {
    if (msg.text) statusEl.textContent = msg.text as string;
  } else if (type === "task_complete") {
    showToast(`✓ ${msg.name} done`);
  } else if (type === "action_queued") {
    showToast(`→ ${msg.action}`);
  } else if (type === "tts_fallback") {
    showToast(msg.message as string);
  }
});

// WebSocket connection state
socket.onConnectionChange((connected) => {
  if (connected) {
    if (hasConnected) {
      showToast("✓ reconnected");
      setState("listening");
      if (!isMuted) voiceInput.resume();
    } else {
      hasConnected = true;
    }
  } else if (hasConnected) {
    showToast("reconnecting to JARVIS...");
    voiceInput.pause();
    setState("idle");
  }
});

// Controls
document.getElementById("btn-mute")?.addEventListener("click", (e) => {
  e.stopPropagation();
  isMuted = !isMuted;
  const btn = document.getElementById("btn-mute")!;
  btn.classList.toggle("muted", isMuted);
  if (isMuted) voiceInput.pause();
  else voiceInput.resume();
});

const menuDropdown = document.getElementById("menu-dropdown")!;
document.getElementById("btn-menu")?.addEventListener("click", (e) => {
  e.stopPropagation();
  menuDropdown.style.display = menuDropdown.style.display === "none" ? "block" : "none";
});

document.addEventListener("click", (e) => {
  if (!menuDropdown.contains(e.target as Node) &&
      (e.target as Element).id !== "btn-menu") {
    menuDropdown.style.display = "none";
  }
});

document.getElementById("btn-restart")?.addEventListener("click", async () => {
  menuDropdown.style.display = "none";
  showToast("Restarting server...");
  await fetch("/api/restart", { method: "POST" });
  setTimeout(() => location.reload(), 4000);
});

document.getElementById("btn-fix-self")?.addEventListener("click", () => {
  menuDropdown.style.display = "none";
  socket.send({ type: "fix_self" });
  showToast("Running self-diagnostics...");
});

// Startup
setTimeout(() => {
  voiceInput.start();
  setState("listening");
}, 1000);

setTimeout(() => {
  checkFirstTimeSetup();
}, 2000);
