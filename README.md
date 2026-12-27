# Kosmo Desk Voice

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

## What you need

- Raspberry Pi 4 (4 GB is enough if other apps leave headroom) with a 64-bit OS
- USB speakerphone plugged in
- Network access for the brain (xAI, another OpenAI-compatible server, or a webhook)
- For Umbrel: an Umbrel owner account

## Image names

Compose files pull this prebuilt multi-arch image (Umbrel does not build images
on the device):

```text
ghcr.io/fpc26/kosmo-desk-voice:0.1.0
```

Assumptions:

- GitHub owner is `fpc26`
- GitHub repository name is `kosmo-desk-voice`
- GitHub Actions publishes `linux/amd64` and `linux/arm64` to GHCR
- After the first publish, make the GHCR package **public**, otherwise Umbrel
  and a fresh Pi cannot pull it

If you publish under a different GitHub repo name, update the image tags, the
icon URLs in `kosmo-desk-voice/umbrel-app.yml`, and the raw URLs in `install.sh`.

## Umbrel install

1. Mirror this repository to a public GitHub repo, for example
   `https://github.com/fpc26/kosmo-desk-voice`.
2. Confirm `ghcr.io/fpc26/kosmo-desk-voice:0.1.0` is public and multi-arch.
3. On umbrelOS, open the App Store, click the three-dot menu, choose
   **Community App Stores**, and paste the store URL:

   ```text
   https://github.com/fpc26/kosmo-desk-voice
   ```

4. Open the Kosmo store, install **Kosmo Desk Voice**, then open the app.
   Umbrel's app proxy asks for the Umbrel login. There is no second app password.
5. In settings:
   - leave the brain on **OpenAI-compatible endpoint**
   - keep base URL `https://api.x.ai/v1` or point it at a local server such as
     `http://kosmoforge00.tailc8c831.ts.net:11434/v1`
   - type the model name
   - paste the API key if the endpoint needs one (Ollama usually does not)
   - save, then use **Test mic**, **Test speaker**, and **Push to talk**

The Umbrel package mounts `${APP_DATA_DIR}/data` at `/data`, passes `/dev/snd`
through, and puts the UI behind `app_proxy` (`APP_HOST=kosmo-desk-voice_server_1`,
`APP_PORT=8080`, host port `8747`).

## Standalone Raspberry Pi OS install

On a fresh Pi OS 64-bit machine:

```bash
curl -fsSL https://raw.githubusercontent.com/fpc26/kosmo-desk-voice/main/install.sh | sudo bash
```

Or from a checkout:

```bash
sudo ./install.sh
```

The script installs Docker if needed, copies the standalone Compose stack to
`/opt/kosmo-desk-voice`, detects the first USB capture/playback device, pulls
the same image the Umbrel package uses, and enables `kosmo-desk-voice.service`
so the stack starts on boot.

Open `http://<pi-ip>:8747`. The first visit asks you to set a settings password
(at least 8 characters). The password is stored hashed in the data directory.

Standalone Compose has no Umbrel variables and no `app_proxy`. It publishes
port 8747 and keeps state in `./data`.

## How to talk to it

- **Push to talk** on the settings page records from the USB mic until you stop
  speaking, then answers out the USB speaker.
- **Wake phrase** (default `hey kosmo`) uses on-device Vosk keyword spotting.
  Change the phrase in settings. openWakeWord pretrained models are not used.
- **Test mic** records 3 seconds and plays the clip back.
- **Test speaker** makes Piper say a short sentence.

Leave the device dropdowns on **Auto** to pick the first USB ALSA device. Override
them if the Pi has more than one USB sound card.

## Brains

**OpenAI-compatible chat**

- Base URL, optional API key, editable model name
- Default base URL: `https://api.x.ai/v1`
- Works with a local Ollama server, for example
  `http://kosmoforge00.tailc8c831.ts.net:11434/v1` and an empty key

**Webhook**

- `POST` JSON `{"text":"..."}` to your URL
- Optional shared-secret header (default name `X-Kosmo-Secret`)
- The app speaks the response text, or a JSON field named `text`, `reply`,
  `message`, `response`, `output`, or `content`

The API key and webhook secret are stored in `DATA_DIR`, never logged, and shown
masked in the UI.

## How to test without the Pi

```bash
python3 -m venv .venv
.venv/bin/pip install -r requirements-dev.txt
.venv/bin/pytest -q

docker build -t ghcr.io/fpc26/kosmo-desk-voice:0.1.0 .
docker run --rm ghcr.io/fpc26/kosmo-desk-voice:0.1.0 python -m kosmo_desk_voice.smoke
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

## Licenses

| Component | License |
| --- | --- |
| This app | MIT |
| Vosk API and `vosk-model-small-en-us-0.15` | Apache 2.0 |
| Piper engine (`rhasspy/piper` 2023.11.14-2 binary) | MIT |
| Voice `en_US-kristin-medium` | Public domain dataset (LibriVox), trained from scratch |

The kristin `MODEL_CARD` is copied into the image at
`/opt/models/KRISTIN_MODEL_CARD`. KosmoHub already uses this same Vosk model and
kristin voice on the target Pi.

The current PyPI package `piper-tts` is GPL-3.0. This image uses the older MIT
rhasspy Piper binary instead, so customer devices are not pulled onto GPL for
the TTS engine.

## What came from KosmoHub

Read-only reuse from the owner's `fpc26/KosmoHub` project, which already runs
Vosk and Piper on the same class of Pi:

- Vosk small English model `vosk-model-small-en-us-0.15` and the WAV
  transcription loop from `kosmo_stt.py`
- Piper CLI flags (`--model`, `--output_file`) and playback timeout sized to
  the WAV length, from `kosmo_tts.py`
- 16 kHz mono capture, RMS silence threshold 300, 1.2 s hang, from
  `kosmo_audio_capture.py`
- Headless Pi ALSA notes: Jabra SPEAK 510 as USB audio, `plughw` on a Pi with
  no desktop audio server, from the KosmoHub voice systemd unit and Pi runbooks
- Mic test peak/RMS idea from `kosmo_audio_devices.py`

This app does **not** copy KosmoHub's GPIO button, openWakeWord path, llama
server, sensors, or displays. Wake spotting here is Vosk-only, as required.

## Known Pi 4 risks

- 4 GB RAM is shared with umbrelOS and other apps. The container is capped at
  1 GB. If the Pi is already tight, stop unused apps before a conversation.
- `/dev/snd` passthrough needs exclusive access to the USB device. A desktop
  PipeWire session, or KosmoHub's own voice service, can make `arecord`/`aplay`
  fail with "Device or resource busy". Stop the other listener first.
- If the container user cannot open `/dev/snd`, add the host `audio` group
  (GID 29) as this package already does, and confirm the Jabra is visible with
  `arecord -l`.
- First image pull is a few hundred MB because the Vosk model, Piper binary,
  and kristin voice are baked in.
- GHCR packages are private until you change visibility. Umbrel cannot pull a
  private image.

## Manual steps after this repo exists

1. Mirror or publish the repository to public GitHub under `fpc26`.
2. Let GitHub Actions build and push `ghcr.io/fpc26/kosmo-desk-voice:0.1.0`.
3. Make that GHCR package public.
4. Paste `https://github.com/fpc26/kosmo-desk-voice` into Umbrel Community App
   Stores.
5. On the Pi, plug in the speakerphone and run the mic/speaker tests.
