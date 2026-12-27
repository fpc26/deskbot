const $ = (id) => document.getElementById(id);

async function api(path, options) {
  const response = await fetch(path, {
    credentials: "same-origin",
    headers: { "Content-Type": "application/json" },
    ...options,
  });
  const data = await response.json().catch(() => ({}));
  if (!response.ok) {
    throw new Error(data.detail || response.statusText);
  }
  return data;
}

function show(id, on) {
  $(id).classList.toggle("hidden", !on);
}

function fillDevices(select, devices, selected, autoId) {
  select.innerHTML = "";
  const auto = document.createElement("option");
  auto.value = "";
  auto.textContent = autoId ? `Auto (${autoId})` : "Auto (first USB device)";
  select.appendChild(auto);
  for (const device of devices) {
    const option = document.createElement("option");
    option.value = device.id;
    option.textContent = device.name;
    select.appendChild(option);
  }
  select.value = selected || "";
}

function renderTranscript(items) {
  const list = $("transcript");
  list.innerHTML = "";
  if (!items.length) {
    const empty = document.createElement("li");
    empty.textContent = "No exchanges yet.";
    list.appendChild(empty);
    return;
  }
  for (const item of items.slice().reverse()) {
    const li = document.createElement("li");
    li.textContent = `You: ${item.user || "(none)"} — Deskbot: ${item.assistant || ""}`;
    list.appendChild(li);
  }
}

async function refreshStatus() {
  const status = await api("/api/status");
  $("status-line").textContent = status.last_error
    ? `${status.status}: ${status.last_error}`
    : status.status;
  renderTranscript(status.transcript || []);
}

async function loadApp() {
  const settings = await api("/api/settings");
  const devices = await api("/api/devices");
  $("brain").value = settings.brain;
  $("openai_base_url").value = settings.openai_base_url || "";
  $("openai_model").value = settings.openai_model || "";
  $("webhook_url").value = settings.webhook_url || "";
  $("webhook_header_name").value = settings.webhook_header_name || "X-Deskbot-Secret";
  $("system_prompt").value = settings.system_prompt || "";
  $("wake_enabled").checked = !!settings.wake_enabled;
  $("wake_phrase").value = settings.wake_phrase || "hey deskbot";
  $("volume").value = settings.volume;
  $("key-mask").textContent = settings.openai_api_key_set
    ? `Stored key: ${settings.openai_api_key_masked}`
    : "No API key stored. Leave blank for a local server such as Ollama.";
  $("webhook-mask").textContent = settings.webhook_secret_set
    ? `Stored secret: ${settings.webhook_secret_masked}`
    : "No webhook secret stored.";
  fillDevices($("capture_device"), devices.capture, settings.capture_device, devices.auto_capture);
  fillDevices($("playback_device"), devices.playback, settings.playback_device, devices.auto_playback);
  toggleBrain();
  await refreshStatus();
}

function toggleBrain() {
  const openai = $("brain").value === "openai";
  $("openai-fields").classList.toggle("hidden", !openai);
  $("webhook-fields").classList.toggle("hidden", openai);
}

async function boot() {
  const session = await api("/api/session");
  if (session.authenticated) {
    show("gate", false);
    show("app", true);
    await loadApp();
    return;
  }
  show("app", false);
  show("gate", true);
  if (session.needs_setup) {
    $("gate-title").textContent = "Set a password";
    $("gate-help").textContent = "First run: choose a password for this settings page. It is stored hashed on the device.";
    $("gate-btn").textContent = "Save password";
  }
}

$("gate-btn").onclick = async () => {
  $("gate-error").textContent = "";
  const session = await api("/api/session");
  const path = session.needs_setup ? "/api/setup" : "/api/login";
  try {
    await api(path, { method: "POST", body: JSON.stringify({ password: $("password").value }) });
    await boot();
  } catch (err) {
    $("gate-error").textContent = err.message;
  }
};

$("brain").onchange = toggleBrain;

$("save").onclick = async () => {
  $("save-msg").textContent = "Saving…";
  try {
    await api("/api/settings", {
      method: "POST",
      body: JSON.stringify({
        brain: $("brain").value,
        openai_base_url: $("openai_base_url").value,
        openai_model: $("openai_model").value,
        openai_api_key: $("openai_api_key").value,
        webhook_url: $("webhook_url").value,
        webhook_header_name: $("webhook_header_name").value,
        webhook_secret: $("webhook_secret").value,
        system_prompt: $("system_prompt").value,
        wake_enabled: $("wake_enabled").checked,
        wake_phrase: $("wake_phrase").value,
        capture_device: $("capture_device").value,
        playback_device: $("playback_device").value,
        volume: Number($("volume").value),
        clear_openai_api_key: $("clear_openai_api_key").checked,
        clear_webhook_secret: $("clear_webhook_secret").checked,
      }),
    });
    $("openai_api_key").value = "";
    $("webhook_secret").value = "";
    $("clear_openai_api_key").checked = false;
    $("clear_webhook_secret").checked = false;
    $("save-msg").textContent = "Saved.";
    await loadApp();
  } catch (err) {
    $("save-msg").textContent = err.message;
  }
};

$("talk").onclick = async () => {
  $("status-line").textContent = "Listening…";
  try {
    await api("/api/talk", { method: "POST", body: "{}" });
    await refreshStatus();
  } catch (err) {
    $("status-line").textContent = err.message;
  }
};

$("test-mic").onclick = async () => {
  $("status-line").textContent = "Testing mic…";
  try {
    const result = await api("/api/test-mic", { method: "POST", body: "{}" });
    $("status-line").textContent = `Mic peak ${result.peak}, RMS ${result.rms}`;
  } catch (err) {
    $("status-line").textContent = err.message;
  }
};

$("test-speaker").onclick = async () => {
  $("status-line").textContent = "Testing speaker…";
  try {
    await api("/api/test-speaker", { method: "POST", body: "{}" });
    $("status-line").textContent = "Speaker test finished.";
  } catch (err) {
    $("status-line").textContent = err.message;
  }
};

boot().catch((err) => {
  $("gate-error").textContent = err.message;
  show("gate", true);
});
setInterval(() => {
  if (!$("app").classList.contains("hidden")) {
    refreshStatus().catch(() => {});
  }
}, 4000);
