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

function fillDevices(select, devices, selected, autoId, autoName) {
  select.innerHTML = "";
  const auto = document.createElement("option");
  auto.value = "";
  const label = autoName || autoId;
  auto.textContent = label ? `Auto (${label})` : "Auto (Jabra or USB capture)";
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
    empty.style.listStyle = "none";
    empty.style.marginLeft = "-18px";
    list.appendChild(empty);
    return;
  }
  for (const item of items.slice().reverse()) {
    const li = document.createElement("li");
    li.textContent = `You: ${item.user || "(none)"} — Deskbot: ${item.assistant || ""}`;
    list.appendChild(li);
  }
}

let signingKey = "";
let keyShown = false;
let toastTimer = 0;

function showToast(message) {
  const toast = $("toast");
  toast.textContent = message;
  show("toast", true);
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => show("toast", false), 1800);
}

function renderSigningKey() {
  const field = $("signing-key");
  field.value = keyShown ? signingKey : "•".repeat(signingKey.length);
}

function selectField(field) {
  field.focus();
  field.select();
  field.setSelectionRange(0, field.value.length);
}

async function copyFromField(text, field) {
  const result = await DeskbotCopy.copyText(text, window);
  if (result === "copied") {
    showToast("Copied");
    return;
  }
  if (field === $("signing-key") && !keyShown) {
    keyShown = true;
    $("toggle-key").textContent = "Hide";
    renderSigningKey();
  }
  selectField(field);
  $("bot-status").textContent = "Long-press to copy";
}

function fitMessageBox() {
  const box = $("bot-message");
  if (!box) return;
  box.style.height = "auto";
  box.style.height = `${box.scrollHeight}px`;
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

async function showSetupQr() {
  $("setup-qr").src = `/setup-qr.svg?ts=${Date.now()}`;
  await loadSetupInfo();
  show("qr-panel", true);
}

function renderConnect(settings, status) {
  const connecting = !$("connect-flow").classList.contains("hidden");
  if (settings.bot_connected) {
    show("connect-idle", false);
    show("connect-flow", false);
    show("connect-done", true);
    const test = (status && status.connect_test) || {};
    if (test.state === "waiting") {
      $("connected-label").textContent = "Connected. Waiting for your bot to reply.";
    } else if (test.state === "ok") {
      $("connected-label").textContent = test.detail || "Connected";
    } else if (test.warning) {
      $("connected-label").textContent = `Connected. ${test.warning}`;
    } else {
      $("connected-label").textContent = "Connected";
    }
    const showClipboard = test.state === "ok" || test.state === "waiting";
    show("clipboard-note", showClipboard);
    show("clear-clipboard", showClipboard);
    return;
  }
  show("connect-done", false);
  if (!connecting) {
    show("connect-idle", true);
    show("connect-flow", false);
  }
}

function renderMicDiagnostics(status) {
  const capture = status.last_capture || {};
  const peak = capture.peak;
  const micName = status.capture_name || status.capture_device || "unknown";
  const speakerName = status.playback_name || status.playback_device || "unknown";
  if ($("device-status")) {
    $("device-status").textContent = `Mic: ${micName}. Speaker: ${speakerName}.`;
  }
  if ($("capture-diag")) {
    const level = peak == null ? "no capture yet" : `peak ${peak}, RMS ${capture.rms}`;
    const device = capture.device_name || capture.device || micName;
    const err = status.last_error || "none";
    $("capture-diag").textContent = `Last capture: ${level}. Device: ${device}. Last error: ${err}.`;
    $("capture-diag").scrollTop = $("capture-diag").scrollHeight;
    show("capture-diag", true);
    show("device-status", true);
  }
  if ($("build-footer")) {
    const digest = status.image_digest ? ` · ${status.image_digest}` : "";
    $("build-footer").textContent = `Deskbot ${status.version || ""}${digest}`;
  }
  if ($("test-speaker")) {
    $("test-speaker").textContent = status.speaker_playing ? "Stop" : "Test speaker";
  }
  const hint = $("mic-hint");
  if (!hint) return;
  if (status.last_turn_empty) {
    hint.textContent = `Mic level was very low (peak ${peak ?? 0}). Check the mic mute on the puck.`;
    show("mic-hint", true);
  } else {
    show("mic-hint", false);
  }
}

async function refreshStatus() {
  const status = await api("/api/status");
  const lastLine = (status.last_error || "").trim().split("\n").filter(Boolean).pop();
  $("status-line").textContent = lastLine ? `${status.status}: ${lastLine}` : status.status;
  renderTranscript(status.transcript || []);
  renderMicDiagnostics(status);
  const settings = await api("/api/settings");
  renderConnect(settings, status);
  return status;
}

function renderReplyTransport(settings) {
  const transport = settings.reply_transport === "direct" ? "direct" : "ntfy";
  if ($("reply_transport")) $("reply_transport").value = transport;
  if ($("reply_base_url")) $("reply_base_url").value = settings.reply_base_url || "";
  const direct = transport === "direct";
  show("reply-base-wrap", direct);
  show("ntfy-wrap", !direct);
  if ($("reply-help")) {
    $("reply-help").textContent = direct
      ? "Direct HTTP: your bot POSTs a signed JSON reply to this Deskbot at /api/reply. Use this on a LAN, VPN, Tailscale, WireGuard, or a reverse proxy. Leave the reply URL blank if the bot routine already knows how to reach this device."
      : "ntfy relay: your bot POSTs the spoken answer to the reply_to URL. Use this when Deskbot is behind NAT and you do not want to expose it. The default public server is ntfy.sh; you can point this at a server you host.";
  }
}

async function loadApp() {
  const settings = await api("/api/settings");
  const devices = await api("/api/devices");
  $("wake_phrase").value = settings.wake_phrase || "hey deskbot";
  $("volume").value = settings.volume;
  $("reply_timeout_seconds").value = settings.reply_timeout_seconds || 120;
  $("ntfy_server").value = settings.ntfy_server || "https://ntfy.sh";
  renderReplyTransport(settings);
  fillDevices(
    $("capture_device"),
    devices.capture,
    settings.capture_device,
    devices.auto_capture,
    devices.auto_capture_name,
  );
  fillDevices(
    $("playback_device"),
    devices.playback,
    settings.playback_device,
    devices.auto_playback,
    devices.auto_playback_name,
  );
  const status = await refreshStatus();
  renderConnect(settings, status);
}

async function boot() {
  await loadSetupInfo();
  const session = await api("/api/session");
  show("password-more", session.auth_mode === "standalone");
  if (!session.authenticated) {
    show("gate", true);
    show("app", false);
    show("more-card", false);
    return;
  }
  show("gate", false);
  show("app", true);
  show("more-card", true);
  await loadApp();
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

$("connect-btn").onclick = async () => {
  $("bot-status").textContent = "";
  try {
    const info = await api("/api/connect-start", { method: "POST", body: "{}" });
    $("bot-message").value = info.bot_connect_message || "";
    signingKey = info.signing_key || "";
    keyShown = false;
    $("toggle-key").textContent = "Show";
    renderSigningKey();
    show("connect-idle", false);
    show("connect-done", false);
    show("connect-flow", true);
    fitMessageBox();
  } catch (err) {
    $("bot-status").textContent = err.message;
    show("connect-flow", true);
  }
};

$("copy-bot").onclick = async () => {
  await copyFromField($("bot-message").value, $("bot-message"));
};

$("copy-key").onclick = async () => {
  await copyFromField(signingKey, $("signing-key"));
};

$("toggle-key").onclick = () => {
  keyShown = !keyShown;
  $("toggle-key").textContent = keyShown ? "Hide" : "Show";
  renderSigningKey();
};

$("clear-clipboard").onclick = async () => {
  const result = await DeskbotCopy.copyText("", window);
  $("clipboard-note").textContent = result === "copied"
    ? "Clipboard cleared."
    : "Could not clear the clipboard. Clear it yourself.";
};

$("save-bot").onclick = async () => {
  $("bot-status").textContent = "Saving…";
  try {
    const result = await api("/api/connect-bot", {
      method: "POST",
      body: JSON.stringify({ paste: $("bot-paste").value }),
    });
    $("bot-paste").value = "";
    $("bot-status").textContent = result.warning
      ? `${result.warning} Waiting for your bot to reply.`
      : "Waiting for your bot to reply.";
    show("connect-flow", false);
    await loadApp();
  } catch (err) {
    $("bot-status").textContent = err.message;
  }
};

$("disconnect-btn").onclick = async () => {
  await api("/api/disconnect-bot", { method: "POST", body: "{}" });
  show("connect-flow", false);
  await loadApp();
};

$("reply_transport").onchange = () => {
  renderReplyTransport({
    reply_transport: $("reply_transport").value,
    reply_base_url: $("reply_base_url").value,
  });
};

$("clear-history").onclick = async () => {
  try {
    const result = await api("/api/clear-history", { method: "POST", body: "{}" });
    renderTranscript(result.transcript || []);
    await refreshStatus();
  } catch (err) {
    $("status-line").textContent = err.message;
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
    $("show-qr").textContent = "Show setup QR";
  }
};

$("save").onclick = async () => {
  $("save-msg").textContent = "Saving…";
  try {
    const saved = await api("/api/settings", {
      method: "POST",
      body: JSON.stringify({
        wake_phrase: $("wake_phrase").value,
        capture_device: $("capture_device").value,
        playback_device: $("playback_device").value,
        volume: Number($("volume").value),
        reply_timeout_seconds: Number($("reply_timeout_seconds").value),
        reply_transport: $("reply_transport").value,
        reply_base_url: $("reply_base_url").value,
        ntfy_server: $("ntfy_server").value,
      }),
    });
    renderReplyTransport(saved);
    $("save-msg").textContent = "Saved.";
    await boot();
    renderReplyTransport(await api("/api/settings"));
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
  if ($("mic-test-result")) $("mic-test-result").textContent = "Recording 3 seconds…";
  try {
    const result = await api("/api/test-mic", { method: "POST", body: "{}" });
    const heard = result.heard ? result.heard : "(nothing)";
    const line = `Mic peak ${result.peak}, RMS ${result.rms}. Heard: ${heard}`;
    $("status-line").textContent = line;
    if ($("mic-test-result")) $("mic-test-result").textContent = line;
    await refreshStatus();
    if ($("mic-test-result")) $("mic-test-result").textContent = line;
  } catch (err) {
    const line = err.message || "Microphone test failed";
    $("status-line").textContent = line;
    if ($("mic-test-result")) {
      $("mic-test-result").textContent = line;
      $("mic-test-result").scrollTop = $("mic-test-result").scrollHeight;
    }
    await refreshStatus().catch(() => {});
    if ($("mic-test-result")) {
      $("mic-test-result").textContent = line;
      $("mic-test-result").scrollTop = $("mic-test-result").scrollHeight;
    }
  }
};

let speakerRequest = null;
$("test-speaker").onclick = async () => {
  if (speakerRequest) {
    $("test-speaker").textContent = "Test speaker";
    try {
      await api("/api/stop-audio", { method: "POST", body: "{}" });
      $("status-line").textContent = "Speaker test stopped.";
    } catch (err) {
      $("status-line").textContent = err.message;
    }
    return;
  }
  $("status-line").textContent = "Testing speaker…";
  $("test-speaker").textContent = "Stop";
  speakerRequest = api("/api/test-speaker", { method: "POST", body: "{}" });
  try {
    const result = await speakerRequest;
    $("status-line").textContent = result.stopped ? "Speaker test stopped." : "Speaker test finished.";
  } catch (err) {
    const line = err.message || "Speaker test failed";
    $("status-line").textContent = line;
    if ($("mic-test-result")) $("mic-test-result").textContent = line;
  } finally {
    speakerRequest = null;
    $("test-speaker").textContent = "Test speaker";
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
}, 2000);
