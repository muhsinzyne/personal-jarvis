const API = "/api";

export function initSettings() {
  const panel = createPanel();
  document.body.appendChild(panel);

  document.getElementById("btn-settings")?.addEventListener("click", () => {
    panel.classList.toggle("open");
    if (panel.classList.contains("open")) loadStatus();
  });

  document.addEventListener("click", (e) => {
    const target = e.target as Element;
    if (panel.classList.contains("open") &&
        !panel.contains(target) &&
        target.id !== "btn-settings") {
      panel.classList.remove("open");
    }
  });
}

export async function checkFirstTimeSetup() {
  try {
    const res = await fetch(`${API}/settings/status`);
    const data = await res.json();
    const needsSetup = data.brain === "anthropic" && !data.anthropic_key;
    if (needsSetup) {
      const panel = document.getElementById("settings-panel");
      if (panel) {
        panel.classList.add("open");
        loadStatus();
      }
    }
  } catch {}
}

function createPanel(): HTMLElement {
  const panel = document.createElement("div");
  panel.id = "settings-panel";
  panel.innerHTML = `
    <div class="settings-title">JARVIS — Configuration</div>

    <div class="settings-section">
      <h3>Brain</h3>
      <div class="settings-field">
        <label>Active Brain</label>
        <select id="brain-select">
          <option value="anthropic">Anthropic (Claude)</option>
          <option value="ollama">Ollama (Local)</option>
        </select>
      </div>
      <div id="ollama-config" style="display:none;margin-top:8px">
        <div class="settings-field">
          <label>Model</label>
          <input type="text" id="ollama-model" placeholder="llama3.2" />
        </div>
        <div class="settings-field" style="margin-top:8px">
          <label>Base URL</label>
          <input type="text" id="ollama-base-url" placeholder="http://localhost:11434" />
        </div>
        <div class="settings-field" style="margin-top:8px">
          <label>Vision Model (for screen)</label>
          <input type="text" id="ollama-vision-model" placeholder="llava" />
        </div>
      </div>
      <div style="margin-top:12px;display:flex;align-items:center;gap:8px">
        <button class="settings-btn" id="btn-save-brain">Apply Brain</button>
        <button class="settings-btn" id="btn-test-brain">Test</button>
        <span id="test-brain-result" style="font-size:11px;"></span>
      </div>
    </div>

    <div class="settings-section">
      <h3>API Keys</h3>
      <div class="settings-field">
        <label>Anthropic API Key</label>
        <input type="password" id="key-anthropic" placeholder="sk-ant-..." />
      </div>
      <button class="settings-btn" id="btn-save-anthropic">Save &amp; Test</button>
      <span id="test-anthropic-result" style="margin-left:8px;font-size:11px;"></span>

      <div class="settings-field" style="margin-top:12px">
        <label>Groq API Key</label>
        <input type="password" id="key-groq" placeholder="gsk_..." />
      </div>
      <button class="settings-btn" id="btn-save-groq">Save</button>

      <div class="settings-field" style="margin-top:12px">
        <label>ElevenLabs API Key</label>
        <input type="password" id="key-elevenlabs" placeholder="..." />
      </div>
      <button class="settings-btn" id="btn-save-elevenlabs">Save</button>

      <div class="settings-field" style="margin-top:12px">
        <label>Fish Audio Key (optional)</label>
        <input type="password" id="key-fish" placeholder="..." />
      </div>
      <button class="settings-btn" id="btn-save-fish">Save &amp; Test</button>
      <span id="test-fish-result" style="margin-left:8px;font-size:11px;"></span>
    </div>

    <div class="settings-section">
      <h3>Telegram</h3>
      <div class="settings-field">
        <label>Bot Token</label>
        <input type="password" id="key-telegram-token" placeholder="..." />
      </div>
      <div class="settings-field">
        <label>Chat ID</label>
        <input type="text" id="key-telegram-chat" placeholder="..." />
      </div>
      <button class="settings-btn" id="btn-save-telegram">Save</button>
    </div>

    <div class="settings-section">
      <h3>User Preferences</h3>
      <div class="settings-field">
        <label>Your Name</label>
        <input type="text" id="pref-name" placeholder="Roman" />
      </div>
      <div class="settings-field">
        <label>Calendar Accounts (comma-separated)</label>
        <input type="text" id="pref-calendars" placeholder="you@gmail.com" />
      </div>
      <button class="settings-btn" id="btn-save-prefs">Save Preferences</button>
    </div>

    <div class="settings-section">
      <h3>Connection Status</h3>
      <div id="status-rows"></div>
    </div>

    <div class="settings-section">
      <h3>System Info</h3>
      <div id="system-info" style="font-size:12px;color:rgba(14,165,233,0.4);line-height:1.8"></div>
    </div>
  `;

  const brainSelect = panel.querySelector("#brain-select") as HTMLSelectElement;
  const ollamaConfig = panel.querySelector("#ollama-config") as HTMLElement;

  brainSelect?.addEventListener("change", () => {
    ollamaConfig.style.display = brainSelect.value === "ollama" ? "block" : "none";
  });

  panel.querySelector("#btn-save-brain")?.addEventListener("click", async () => {
    const body: Record<string, string> = { brain: brainSelect.value };
    if (brainSelect.value === "ollama") {
      const model = (panel.querySelector("#ollama-model") as HTMLInputElement).value.trim();
      const baseUrl = (panel.querySelector("#ollama-base-url") as HTMLInputElement).value.trim();
      const visionModel = (panel.querySelector("#ollama-vision-model") as HTMLInputElement).value.trim();
      if (model) body.ollama_model = model;
      if (baseUrl) body.ollama_base_url = baseUrl;
      if (visionModel) body.ollama_vision_model = visionModel;
    }
    const res = await fetch(`${API}/settings/brain`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(body),
    });
    const data = await res.json();
    const el = panel.querySelector("#test-brain-result") as HTMLElement;
    el.textContent = data.status === "ok" ? `✓ Brain: ${data.brain}` : "✗ " + (data.message || "error");
    el.style.color = data.status === "ok" ? "rgba(34,197,94,0.8)" : "rgba(239,68,68,0.8)";
  });

  panel.querySelector("#btn-test-brain")?.addEventListener("click", async () => {
    const el = panel.querySelector("#test-brain-result") as HTMLElement;
    el.textContent = "testing...";
    el.style.color = "rgba(14,165,233,0.6)";
    const res = await fetch(`${API}/settings/test-brain`, { method: "POST" });
    const data = await res.json();
    if (data.status === "ok") {
      el.textContent = `✓ ${data.brain} · ${data.model}`;
      el.style.color = "rgba(34,197,94,0.8)";
    } else {
      el.textContent = `✗ ${data.message}`;
      el.style.color = "rgba(239,68,68,0.8)";
    }
  });

  panel.querySelector("#btn-save-anthropic")?.addEventListener("click", async () => {
    const val = (panel.querySelector("#key-anthropic") as HTMLInputElement).value.trim();
    if (!val) return;
    await saveKey("ANTHROPIC_API_KEY", val);
    const res = await fetch(`${API}/settings/test-anthropic`, { method: "POST" });
    const data = await res.json();
    const el = panel.querySelector("#test-anthropic-result") as HTMLElement;
    el.textContent = data.status === "ok" ? "✓ Connected" : "✗ " + data.message;
    el.style.color = data.status === "ok" ? "rgba(34,197,94,0.8)" : "rgba(239,68,68,0.8)";
  });

  panel.querySelector("#btn-save-groq")?.addEventListener("click", async () => {
    const val = (panel.querySelector("#key-groq") as HTMLInputElement).value.trim();
    if (val) await saveKey("GROQ_API_KEY", val);
  });

  panel.querySelector("#btn-save-elevenlabs")?.addEventListener("click", async () => {
    const val = (panel.querySelector("#key-elevenlabs") as HTMLInputElement).value.trim();
    if (val) await saveKey("ELEVENLABS_API_KEY", val);
  });

  panel.querySelector("#btn-save-fish")?.addEventListener("click", async () => {
    const val = (panel.querySelector("#key-fish") as HTMLInputElement).value.trim();
    if (!val) return;
    await saveKey("FISH_API_KEY", val);
    const res = await fetch(`${API}/settings/test-fish`, { method: "POST" });
    const data = await res.json();
    const el = panel.querySelector("#test-fish-result") as HTMLElement;
    el.textContent = data.status === "ok" ? "✓ OK" : "✗ " + data.message;
    el.style.color = data.status === "ok" ? "rgba(34,197,94,0.8)" : "rgba(239,68,68,0.8)";
  });

  panel.querySelector("#btn-save-telegram")?.addEventListener("click", async () => {
    const token = (panel.querySelector("#key-telegram-token") as HTMLInputElement).value.trim();
    const chat = (panel.querySelector("#key-telegram-chat") as HTMLInputElement).value.trim();
    if (token) await saveKey("TELEGRAM_BOT_TOKEN", token);
    if (chat) await saveKey("TELEGRAM_CHAT_ID", chat);
  });

  panel.querySelector("#btn-save-prefs")?.addEventListener("click", async () => {
    const name = (panel.querySelector("#pref-name") as HTMLInputElement).value.trim();
    const cals = (panel.querySelector("#pref-calendars") as HTMLInputElement).value.trim();
    await fetch(`${API}/settings/preferences`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ user_name: name, calendar_accounts: cals }),
    });
  });

  return panel;
}

async function saveKey(name: string, value: string) {
  await fetch(`${API}/settings/keys`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ key_name: name, key_value: value }),
  });
}

async function loadStatus() {
  try {
    const [statusRes, prefRes, brainRes] = await Promise.all([
      fetch(`${API}/settings/status`),
      fetch(`${API}/settings/preferences`),
      fetch(`${API}/settings/brain`),
    ]);
    const status = await statusRes.json();
    const prefs = await prefRes.json();
    const brainCfg = await brainRes.json();

    // Populate brain section
    const brainSelect = document.querySelector("#brain-select") as HTMLSelectElement;
    const ollamaConfig = document.querySelector("#ollama-config") as HTMLElement;
    if (brainSelect) {
      brainSelect.value = brainCfg.brain || "anthropic";
      if (ollamaConfig) ollamaConfig.style.display = brainCfg.brain === "ollama" ? "block" : "none";
    }
    const ollamaModel = document.querySelector("#ollama-model") as HTMLInputElement;
    const ollamaBaseUrl = document.querySelector("#ollama-base-url") as HTMLInputElement;
    const ollamaVisionModel = document.querySelector("#ollama-vision-model") as HTMLInputElement;
    if (ollamaModel && brainCfg.ollama_model) ollamaModel.value = brainCfg.ollama_model;
    if (ollamaBaseUrl && brainCfg.ollama_base_url) ollamaBaseUrl.value = brainCfg.ollama_base_url;
    if (ollamaVisionModel && brainCfg.ollama_vision_model) ollamaVisionModel.value = brainCfg.ollama_vision_model;

    const rows = document.getElementById("status-rows");
    if (rows) {
      const brainLabel = `Brain (${status.brain || "anthropic"})`;
      const items: [string, boolean | string][] = [
        [brainLabel, true],
        ["Anthropic Key", status.anthropic_key],
        ["Groq STT", status.groq],
        ["Telegram", status.telegram],
        ["Server", status.server],
        ["Calendar", status.calendar],
        ["Mail", status.mail],
      ];
      rows.innerHTML = items.map(([label, ok]) =>
        `<div class="status-row"><span class="status-dot ${ok ? "ok" : "err"}"></span>${label}</div>`
      ).join("");
    }

    const info = document.getElementById("system-info");
    if (info) {
      const uptime = Math.floor(status.uptime_seconds / 60);
      info.innerHTML = `
        Memory: ${status.memory_count} entries<br>
        Tasks: ${status.task_count} open<br>
        Port: ${status.port}<br>
        Uptime: ${uptime}m
      `;
    }

    if (prefs.user_name) {
      (document.querySelector("#pref-name") as HTMLInputElement).value = prefs.user_name;
    }
    if (prefs.calendar_accounts) {
      (document.querySelector("#pref-calendars") as HTMLInputElement).value = prefs.calendar_accounts;
    }
  } catch {}
}
