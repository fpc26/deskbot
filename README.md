# Deskbot

Local-first desk voice assistant for a Raspberry Pi 4 with a USB speakerphone
(mic + speaker in one device, such as a Jabra). Speech-to-text and
text-to-speech stay on the device. Only the transcribed text is sent to the
brain.

The same container image runs in two ways:

1. **umbrelOS** — install from this Community App Store.
2. **Plain Raspberry Pi OS 64-bit / Debian arm64** — standalone Docker Compose
   plus a one-command install script.

umbrelOS itself is licensed under the PolyForm Noncommercial license. The Umbrel
package is for people who already run Umbrel.

This repository does not currently include an open-source license file. The
owner decides the license.

## What you need

- Raspberry Pi 4 (4 GB is enough if other apps leave headroom) with a 64-bit OS
- USB speakerphone plugged in
- A Grok Bot, or a local OpenAI-compatible model such as Ollama
- For Umbrel: an Umbrel owner account

## Image names

Compose files pull this prebuilt multi-arch image (Umbrel does not build images
on the device):

```text
ghcr.io/fpc26/deskbot:0.3.0
```

## 3-step setup

1. **Install** Deskbot (Umbrel or the standalone script below).
2. **Open** the setup page and tap **Connect my Grok Bot**. Copy the message
   into the bot chat, then paste the webhook URL and secret the bot sends back.
   Optional: **Use a local model** such as Ollama. An xAI API key is under
   **More**, not the first screen. The install output and container logs print
   a QR code for opening the page on another device. On the page, that QR is
   under **More**.
3. **Talk.** Say `hey deskbot`, or press Push to talk. Deskbot says `On it.`
   and later speaks the bot's reply.

Wake phrase, microphone, speaker, and volume start on automatic presets.

## Umbrel install

1. On umbrelOS, open the App Store, click the three-dot menu, choose
   **Community App Stores**, and paste:

   ```text
   https://github.com/fpc26/deskbot
   ```

2. Open the Deskbot store and install **Deskbot**. If 0.1.0 is already
   installed, use the app's **Update** button after this version is published.
3. Open Deskbot. Umbrel's app proxy asks for the Umbrel login. There is no
   second app password. Connect Grok Bot and start talking.

The Umbrel package mounts `${APP_DATA_DIR}/data` at `/data`, passes `/dev/snd`
through, and puts the UI behind `app_proxy` (`APP_HOST=deskbot-voice_server_1`,
`APP_PORT=8080`, host port `8747`). The Umbrel app id is `deskbot-voice` because
community store app ids must start with the store id `deskbot`.

## Standalone Raspberry Pi OS install

On a fresh Pi OS 64-bit machine:

```bash
curl -fsSL https://raw.githubusercontent.com/fpc26/deskbot/main/install.sh | sudo bash
```

Or from a checkout:

```bash
sudo ./install.sh
```

The script installs Docker if needed, copies the standalone Compose stack to
`/opt/deskbot`, detects the first USB capture/playback device, pulls the same
image the Umbrel package uses, enables `deskbot.service`, and prints the setup
URL plus a QR code.

To update a standalone install to this version:

```bash
curl -fsSL https://raw.githubusercontent.com/fpc26/deskbot/main/install.sh | sudo bash
```

Open the printed URL. Standalone mode does **not** ask for a password on first
run. An optional settings password is under **More**.

Standalone Compose has no Umbrel variables and no `app_proxy`. It publishes
port 8747 and keeps state in `./data`.

## How to talk to it

- **Push to talk** records from the USB mic until you stop speaking, then
  answers out the USB speaker.
- **Wake phrase** (default `hey deskbot`) uses on-device Vosk keyword spotting.
  openWakeWord pretrained models are not used.
- After the bot or a local model is saved, the device speaks a short confirmation.

When a bot is connected, every request goes to the bot. Deskbot says `On it.`
right away. Start a phrase with `quick question` (editable under **More**) to
use the fallback brain instead. `tell my bot` still works.

## Connect my Grok Bot

1. Tap **Connect my Grok Bot** and copy the message.
2. Paste that message into your Grok Bot chat.
3. Paste whatever the bot sends back into the one field. A URL alone is enough
   if there is no secret. A URL plus secret, an `Authorization: Bearer …` line,
   or a JSON/block containing both also works.

Grok Bot webhook routines expect `Authorization: Bearer <key>`. That is the
default header. The parser also accepts a custom header name.

**HMAC mode.** If the paste mentions HMAC, SHA-256, or a signature, Deskbot
stores the secret and later signs each POST body with
`X-Deskbot-Signature: sha256=<hex>`, where the hex is HMAC-SHA256 of the exact
JSON body using the shared secret. You can also switch **Webhook auth** to HMAC
under **More**.

The webhook POST body is `{"text":"...","reply_to":"https://ntfy.sh/<topic>"}`.
Grok Bot webhook routines only acknowledge that a run started, so the bot posts
its spoken answer to `reply_to`. Deskbot subscribes to that ntfy topic, strips
markdown, and speaks the text with Piper. If no reply arrives within 120 seconds
(editable under **More**), Deskbot says
`Your bot is still working; the answer will be on your phone.`

**Privacy.** The default relay is the public `ntfy.sh` server. Anyone who knows
the topic can read the reply text, and the ntfy.sh operator can see it too.
The topic is a long random secret stored on the device, masked in the UI, and
never logged in full. Use **Regenerate reply topic** if it leaks, then copy the
bot message again. For a private relay, set a self-hosted ntfy server URL under
**More**.

## More

Hidden under **More**:

- fallback brain endpoint, model, and optional xAI API key
- quick-question phrase
- ntfy server, masked reply topic, and regenerate
- reply timeout and chime
- system prompt
- wake phrase
- audio devices and volume
- setup QR for another device
- optional settings password (standalone only)
- clear the stored API key or webhook secret
- bot name, webhook URL, header, and HMAC mode

Leave the device dropdowns on **Auto** to pick the first USB ALSA device.

A local OpenAI-compatible server such as Ollama works from the first-run
**Use a local model** button or under **More**:
`http://<host>:11434/v1`, the model name, and an empty key if the server does
not need one.

## How to test without the Pi

```bash
python3 -m venv .venv
.venv/bin/pip install -r requirements-dev.txt
.venv/bin/pytest -q

docker build -t ghcr.io/fpc26/deskbot:0.3.0 .
docker run --rm ghcr.io/fpc26/deskbot:0.3.0 python -m deskbot.smoke
docker compose -f docker-compose.ci.yml up -d
curl -fsS http://127.0.0.1:8747/health
```

The smoke test feeds a WAV through Vosk, a mocked brain, and Piper, then checks
that a WAV comes out. CI runs that path on amd64 and also starts the standalone
Compose file in test mode (no USB audio device required).

## Third-party licenses

| Component | License |
| --- | --- |
| Vosk API and `vosk-model-small-en-us-0.15` | Apache 2.0 |
| Piper engine (`rhasspy/piper` 2023.11.14-2 binary) | MIT |
| Voice `en_US-kristin-medium` | Public domain dataset (LibriVox), trained from scratch |
| segno (QR codes) | BSD |

The kristin `MODEL_CARD` is copied into the image at
`/opt/models/KRISTIN_MODEL_CARD`.

The current PyPI package `piper-tts` is GPL-3.0. This image uses the older MIT
rhasspy Piper binary instead.

## Credits

Some audio, Vosk, and Piper handling was adapted from
[fpc26](https://github.com/fpc26)'s
[KosmoHub](https://github.com/fpc26/KosmoHub) project, which already runs Vosk
and Piper on a Raspberry Pi 4:

- Vosk small English model `vosk-model-small-en-us-0.15` and the WAV
  transcription loop from `kosmo_stt.py`
- Piper CLI flags (`--model`, `--output_file`) and playback timeout sized to
  the WAV length, from `kosmo_tts.py`
- 16 kHz mono capture, RMS silence threshold 300, 1.2 s hang, from
  `kosmo_audio_capture.py`
- Headless Pi ALSA notes: Jabra SPEAK 510 as USB audio, `plughw` on a Pi with
  no desktop audio server, from the KosmoHub voice systemd unit and Pi runbooks
- Mic test peak/RMS idea from `kosmo_audio_devices.py`

This app does not copy KosmoHub's GPIO button, openWakeWord path, llama server,
sensors, or displays. Wake spotting here is Vosk-only.

## Known Pi 4 risks

- 4 GB RAM is shared with umbrelOS and other apps. The container is capped at
  1 GB. If the Pi is already tight, stop unused apps before a conversation.
- `/dev/snd` passthrough needs exclusive access to the USB device. A desktop
  PipeWire session, or another voice service, can make `arecord`/`aplay` fail
  with "Device or resource busy". Stop the other listener first.
- If the container user cannot open `/dev/snd`, add the host `audio` group
  (GID 29) as this package already does, and confirm the Jabra is visible with
  `arecord -l`.
- First image pull is a few hundred MB because the Vosk model, Piper binary,
  and kristin voice are baked in.
