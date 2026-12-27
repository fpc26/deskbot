# Deskbot

Local-first desk voice assistant for a Raspberry Pi 4 with a USB speakerphone
(mic + speaker in one device, such as a Jabra). Speech-to-text and
text-to-speech stay on the device. Only the transcribed text is sent to the
brain you choose.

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
- Network access for the brain (xAI's Grok API, another OpenAI-compatible
  server, Grok Bot via webhook, or another webhook)
- For Umbrel: an Umbrel owner account

## Image names

Compose files pull this prebuilt multi-arch image (Umbrel does not build images
on the device):

```text
ghcr.io/fpc26/deskbot:0.1.0
```

Assumptions:

- GitHub owner is `fpc26`
- GitHub repository name is `deskbot`
- GitHub Actions publishes `linux/amd64` and `linux/arm64` to GHCR
- After the first publish, make the GHCR package **public**, otherwise Umbrel
  and a fresh Pi cannot pull it

## Umbrel install

1. Confirm `ghcr.io/fpc26/deskbot:0.1.0` is public and multi-arch.
2. On umbrelOS, open the App Store, click the three-dot menu, choose
   **Community App Stores**, and paste the store URL:

   ```text
   https://github.com/fpc26/deskbot
   ```

3. Open the Deskbot store, install **Deskbot**, then open the app.
   Umbrel's app proxy asks for the Umbrel login. There is no second app password.
4. In settings:
   - leave the brain on **OpenAI-compatible endpoint**
   - keep base URL `https://api.x.ai/v1` for xAI's Grok API, or point it at a
     local server such as `http://127.0.0.1:11434/v1`
   - type the model name
   - paste the API key if the endpoint needs one (Ollama usually does not)
   - or switch the brain to **Webhook** and point it at a Grok Bot webhook or
     any other URL that accepts `{"text":"..."}`
   - save, then use **Test mic**, **Test speaker**, and **Push to talk**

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
image the Umbrel package uses, and enables `deskbot.service` so the stack
starts on boot.

Open `http://<pi-ip>:8747`. The first visit asks you to set a settings password
(at least 8 characters). The password is stored hashed in the data directory.

Standalone Compose has no Umbrel variables and no `app_proxy`. It publishes
port 8747 and keeps state in `./data`.

## How to talk to it

- **Push to talk** on the settings page records from the USB mic until you stop
  speaking, then answers out the USB speaker.
- **Wake phrase** (default `hey deskbot`) uses on-device Vosk keyword spotting.
  Change the phrase in settings. openWakeWord pretrained models are not used.
- **Test mic** records 3 seconds and plays the clip back.
- **Test speaker** makes Piper say a short sentence.

Leave the device dropdowns on **Auto** to pick the first USB ALSA device. Override
them if the Pi has more than one USB sound card.

## Brains

**OpenAI-compatible chat**

- Base URL, optional API key, editable model name
- Default base URL: `https://api.x.ai/v1` (xAI's Grok API)
- Works with a local Ollama server, for example `http://127.0.0.1:11434/v1`
  and an empty key

**Webhook**

- `POST` JSON `{"text":"..."}` to your URL
- Optional shared-secret header (default name `X-Deskbot-Secret`)
- Works with a Grok Bot webhook or any other service that returns speakable text
- The app speaks the response text, or a JSON field named `text`, `reply`,
  `message`, `response`, `output`, or `content`

The API key and webhook secret are stored in `DATA_DIR`, never logged, and shown
masked in the UI.

## How to test without the Pi

```bash
python3 -m venv .venv
.venv/bin/pip install -r requirements-dev.txt
.venv/bin/pytest -q

docker build -t ghcr.io/fpc26/deskbot:0.1.0 .
docker run --rm ghcr.io/fpc26/deskbot:0.1.0 python -m deskbot.smoke
docker compose -f docker-compose.ci.yml up -d
curl -fsS http://127.0.0.1:8747/health
```

The smoke test feeds a WAV through Vosk, a mocked brain, and Piper, then checks
that a WAV comes out. CI runs that path on amd64 and also starts the standalone
Compose file in test mode (no USB audio device required).

On the Pi, after install:

1. Open settings and confirm the Jabra (or other USB device) is selected.
2. Click **Test mic**, speak, and confirm you hear the playback.
3. Click **Test speaker** and confirm Piper's sentence plays.
4. Save a brain, then **Push to talk**.

## Third-party licenses

| Component | License |
| --- | --- |
| Vosk API and `vosk-model-small-en-us-0.15` | Apache 2.0 |
| Piper engine (`rhasspy/piper` 2023.11.14-2 binary) | MIT |
| Voice `en_US-kristin-medium` | Public domain dataset (LibriVox), trained from scratch |

The kristin `MODEL_CARD` is copied into the image at
`/opt/models/KRISTIN_MODEL_CARD`.

The current PyPI package `piper-tts` is GPL-3.0. This image uses the older MIT
rhasspy Piper binary instead.

## Credits

Some audio, Vosk, and Piper handling was adapted from the owner's
`fpc26/KosmoHub` project, which already runs Vosk and Piper on a Raspberry Pi 4:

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
- GHCR packages are private until you change visibility. Umbrel cannot pull a
  private image.

## Manual steps after this repo exists

1. Let GitHub Actions build and push `ghcr.io/fpc26/deskbot:0.1.0`.
2. Make that GHCR package public.
3. Paste `https://github.com/fpc26/deskbot` into Umbrel Community App Stores.
4. On the Pi, plug in the speakerphone and run the mic/speaker tests.
