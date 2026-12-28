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

async function loadSetupInfo() {
  try {
    const info = await api("/api/setup-info");
    if ($("setup-url")) {
      $("setup-url").textContent = info.setup_url || window.location.origin;
    }
  } catch (_err) {
    if ($("setup-url")) {
      $("setup-url").textContent = window.location.origin;
    }
  }
}

async function loadBotMessage() {
  const info = await api("/api/bot-message");
  const message = info.bot_connect_message || "";
  if ($("bot-message")) $("bot-message").value = message;
  if ($("app-bot-message")) $("app-bot-message").value = message;
  fitMessageBox("bot-message");
  fitMessageBox("app-bot-message");
}

function fitMessageBox(id) {
  const box = $(id);
  if (!box) return;
  box.style.height = "auto";
  box.style.height = `${box.scrollHeight}px`;
}

async function showSetupQr() {
  $("setup-qr").src = `/setup-qr.svg?ts=${Date.now()}`;
  await loadSetupInfo();
  show("qr-panel", true);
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
  $("webhook_header_name").value = settings.webhook_header_name || "Authorization";
  $("webhook_auth_mode").value = settings.webhook_auth_mode || "header";
  $("bot_name").value = settings.bot_name || "my bot";
  $("local_phrase").value = settings.local_phrase || "quick question";
  $("local_brain_enabled").checked = !!settings.local_brain_enabled;
  $("ntfy_server").value = settings.ntfy_server || "https://ntfy.sh";
  $("reply_timeout_seconds").value = settings.reply_timeout_seconds || 120;
  $("reply_chime").checked = !!settings.reply_chime;
  $("system_prompt").value = settings.system_prompt || "";
  $("wake_enabled").checked = !!settings.wake_enabled;
  $("wake_phrase").value = settings.wake_phrase || "hey deskbot";
  $("volume").value = settings.volume;
  $("key-status").textContent = settings.openai_api_key_set
    ? "An API key is saved. It is never shown here."
    : "No API key stored.";
  $("webhook-status").textContent = settings.webhook_secret_set
    ? "A webhook secret is saved. It is never shown here."
    : "No webhook secret stored.";
  $("topic-status").textContent = settings.ntfy_topic_set
    ? `Reply topic: ${settings.ntfy_topic_masked}`
    : "No reply topic yet.";
  const botText = settings.bot_connected
    ? "Bot connected. Deskbot says On it, then speaks the reply."
    : "Bot not connected yet.";
  $("bot-status").textContent = botText;
  $("app-bot-status").textContent = botText;
  fillDevices($("capture_device"), devices.capture, settings.capture_device, devices.auto_capture);
  fillDevices($("playback_device"), devices.playback, settings.playback_device, devices.auto_playback);
  await loadBotMessage();
  await refreshStatus();
}

async function boot() {
  await loadSetupInfo();
  const session = await api("/api/session");
  show("password-more", session.auth_mode === "standalone");
  if (!session.authenticated) {
    show("gate", true);
    show("setup", false);
    show("app", false);
    show("app-extra", false);
    show("more-card", false);
    return;
  }
  show("gate", false);
  show("more-card", true);
  await loadBotMessage();
  if (!session.ready) {
    show("setup", true);
    show("app", false);
    show("app-extra", false);
    show("more-settings", true);
    await loadApp();
    return;
  }
  show("setup", false);
  show("app", true);
  show("app-extra", true);
  show("more-settings", true);
  await loadApp();
}

async function copyMessage(sourceId, statusId) {
  const text = $(sourceId).value;
  try {
    await navigator.clipboard.writeText(text);
    $(statusId).textContent = "Copied. Paste it into your Grok Bot chat.";
  } catch (_err) {
    $(sourceId).select();
    $(statusId).textContent = "Select the message and copy it.";
  }
}

async function saveBot(pasteId, statusId) {
  $(statusId).textContent = "Saving…";
  try {
    await api("/api/connect-bot", {
      method: "POST",
      body: JSON.stringify({ paste: $(pasteId).value }),
    });
    $(pasteId).value = "";
    $(statusId).textContent = "Bot connected.";
    await boot();
  } catch (err) {
    $(statusId).textContent = err.message;
  }
}

$("gate-btn").onclick = async () => {
  $("gate-error").textContent = "";
  try {
    await api("/api/login", { method: "POST", body: JSON.stringify({ password: $("password").value }) });
    $("password").value = "";
    await boot();
  } catch (err) {
    $("gate-error").textContent = err.message;
  }
};

$("copy-bot").onclick = () => copyMessage("bot-message", "bot-status");
$("app-copy-bot").onclick = () => copyMessage("app-bot-message", "app-bot-status");
$("save-bot").onclick = () => saveBot("bot-paste", "bot-status");
$("app-save-bot").onclick = () => saveBot("app-bot-paste", "app-bot-status");

$("save-local").onclick = async () => {
  $("local-status").textContent = "Saving…";
  try {
    await api("/api/setup-local", {
      method: "POST",
      body: JSON.stringify({
        openai_base_url: $("local_base_url").value,
        openai_model: $("local_model").value,
        openai_api_key: $("local_key").value || null,
      }),
    });
    $("local_key").value = "";
    await boot();
  } catch (err) {
    $("local-status").textContent = err.message;
  }
};

$("more-toggle").onclick = () => {
  const open = $("more").classList.contains("hidden");
  show("more", open);
  $("more-toggle").textContent = open ? "Hide more" : "More";
};

$("show-qr").onclick = async () => {
  const open = $("qr-panel").classList.contains("hidden");
  if (open) {
    await showSetupQr();
    $("show-qr").textContent = "Hide setup QR";
  } else {
    show("qr-panel", false);
    $("show-qr").textContent = "Show setup QR (for another device)";
  }
};

$("regen-topic").onclick = async () => {
  $("save-msg").textContent = "Regenerating…";
  try {
    await api("/api/ntfy/regenerate", { method: "POST", body: "{}" });
    await loadBotMessage();
    await loadApp();
    $("save-msg").textContent = "New reply topic saved. Copy the bot message again.";
  } catch (err) {
    $("save-msg").textContent = err.message;
  }
};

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
        local_brain_enabled: $("local_brain_enabled").checked,
        local_phrase: $("local_phrase").value,
        webhook_url: $("webhook_url").value,
        webhook_header_name: $("webhook_header_name").value,
        webhook_auth_mode: $("webhook_auth_mode").value,
        webhook_secret: $("webhook_secret").value,
        bot_name: $("bot_name").value,
        ntfy_server: $("ntfy_server").value,
        reply_timeout_seconds: Number($("reply_timeout_seconds").value),
        reply_chime: $("reply_chime").checked,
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
    await boot();
  } catch (err) {
    $("save-msg").textContent = err.message;
  }
};

$("save-password").onclick = async () => {
  $("save-msg").textContent = "";
  try {
    await api("/api/password", {
      method: "POST",
      body: JSON.stringify({ password: $("new-password").value }),
    });
    $("new-password").value = "";
    $("save-msg").textContent = "Settings password saved.";
  } catch (err) {
    $("save-msg").textContent = err.message;
  }
};

$("clear-password").onclick = async () => {
  try {
    await api("/api/password/clear", { method: "POST", body: "{}" });
    $("save-msg").textContent = "Settings password removed.";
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
