<p align="center">
  <img src="assets/deskbot-header.png" alt="Deskbot" width="160" />
</p>

# Deskbot

A Raspberry Pi 4 way to talk to your own Grok Bot. Speech-to-text and
text-to-speech stay on the device. Only the transcribed text goes to the bot.
There is no xAI API key, credit card, or extra account.

The same container image runs in two ways:

1. **umbrelOS** — install from this Community App Store.
2. **Plain Raspberry Pi OS 64-bit / Debian arm64** — standalone Docker Compose
   plus a one-command install script.

umbrelOS itself is licensed under the PolyForm Noncommercial license. The Umbrel
package is for people who already run Umbrel.

## What you need

- Raspberry Pi 4 (4 GB is enough if other apps leave headroom) with a 64-bit OS
- USB speakerphone plugged in
- Your own Grok Bot
- For Umbrel: an Umbrel owner account

Deskbot works with any Grok Bot that can create a webhook routine and POST a
reply with curl.

## Image names

Compose files pull this prebuilt multi-arch image (Umbrel does not build images
on the device):

```text
ghcr.io/fpc26/deskbot:0.3.5@sha256:6c016656001c7e390fa6a91c26598e91c958609a9b7d0510fe5028d2e050f808
```

## 3-step setup

1. **Install** Deskbot (Umbrel or the standalone script below).
2. **Connect.** Open the page and tap **Connect my Grok Bot**. Copy the message
   into your Grok Bot chat. The message does not contain the signing key.
3. **Key and URL.** When the bot shows a secure key card, tap **Copy key** and
   paste the key only into that card, never into the chat. Then paste the
   webhook URL the bot sends back. Deskbot sends a signed test request and
   speaks the reply when it arrives. Copied keys stay in the clipboard; use
   **Clear clipboard** after a successful test.

On a phone, the page is usually opened over plain HTTP, so the browser copy
API is unavailable. Copy message and Copy key still copy when the browser
allows it. If copying fails, the text is selected and the page says
**Long-press to copy**. Tap **Show** to see the signing key; it stays hidden
until then.

Then say `hey deskbot`, or press Push to talk. Deskbot says `On it.` and later
speaks the bot's answer.

The install output and container logs print a QR code for opening the page on
another device. On the page, that QR is under **More**. There is no password on
first run.

## Umbrel install

1. On umbrelOS, open the App Store, click the three-dot menu, choose
   **Community App Stores**, and paste:

   ```text
   https://github.com/fpc26/deskbot
   ```

2. Open the Deskbot store and install **Deskbot**. If an earlier version is
   already installed, use the app's **Update** button after this version is
   published.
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
`/opt/deskbot`, detects a Jabra or other USB capture/playback device, pulls the same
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
- **Wake phrase** (default `hey deskbot`, on) uses on-device Vosk keyword
  spotting. The small English model has no `deskbot` word, so nearby hearings
  such as `hey desk bot`, `a desk bot`, and `hey desk but` also wake the device.
  A bare `desk bot` or `desk got` does not. openWakeWord pretrained models are
  not used.
- On startup Deskbot unmutes the chosen mic card and raises capture controls.
  After the wake phrase, the same microphone stream keeps recording, including
  a short pre-roll, so the start of the question is not dropped. Quiet
  recordings are boosted before Vosk. If a turn comes back empty, the main card
  shows the mic peak and asks you to check the mute on the puck.
- Every utterance goes to your Grok Bot. Deskbot says `On it.` right away.

## Connect my Grok Bot

On Connect, the device creates a signing secret and a reply topic. The copyable
message asks the bot to request the signing key with a secure secret card and
save it as `DESKBOT_SIGNING_SECRET`. The key is shown masked on the Connect
screen, with Show and Copy key. Paste that key only into the secure card, never
into the chat. The bot then creates a routine named Deskbot with a webhook
trigger. Each request is signed in `X-Deskbot-Signature` as
`t=<unix seconds>,v1=<hex HMAC-SHA256 of "<t>.<raw body>">`.
The body is compact JSON. It always includes `text` and `prompt_id`. The reply
fields depend on the delivery method chosen under **More**.

Grok Bot webhook routines only acknowledge that a run started, so the bot posts
its spoken answer back to Deskbot. Under **More**, choose one reply delivery
method:

- **Direct HTTP.** The bot POSTs JSON to `/api/reply` on a URL that can reach
  this Deskbot: a LAN address, a VPN, Tailscale, WireGuard, or a reverse proxy.
  The POST uses the same `X-Deskbot-Signature` header as the outbound webhook.
  Optional **Deskbot reply URL** is included as `reply_to` when you set it.
  Leave it blank if the bot routine already knows the Deskbot address.

  On Umbrel, send that POST to the app port `8747`, path `/api/reply`. Do not
  send an Umbrel browser cookie. Umbrel's app gateway leaves only `/api/reply`
  outside the Umbrel login, and Deskbot still requires a valid signature.
  The web UI and the other `/api` routes stay behind the Umbrel login.

  ```bash
  curl -sS -X POST "http://<umbrel-host>:8747/api/reply" \
    -H "Content-Type: application/json" \
    -H "X-Deskbot-Signature: t=<unix seconds>,v1=<hex HMAC-SHA256 of \"<t>.<raw body>\">" \
    --data '{"text":"It is noon.","prompt_id":"<prompt_id from the request>"}'
  ```
- **ntfy relay.** The bot POSTs plain text to `reply_to`. Deskbot subscribes to
  that topic. This works when the device is behind NAT and you do not want to
  expose it. The default public server is `ntfy.sh`; you can use a server you
  host.

Deskbot strips markdown and links, then speaks the text with Piper after a short
chime. The reply is stored with the question that prompted it. If no reply
arrives within 120 seconds (editable under **More**), Deskbot says
`Your bot is still working. The answer will be on your phone.` A late reply is
still spoken if it arrives within 10 minutes.

The paste field accepts the bot's reply and extracts the first https URL. A
typical Grok Bot webhook looks like
`https://api2.cursor.sh/automations/webhook/<uuid>`. Any https URL is accepted;
Deskbot warns if it does not match that pattern, then sends a signed test
request: `This is a Deskbot connection test. Reply: Deskbot connected.`

**Privacy.** Direct HTTP keeps the reply on the path between the bot and this
Deskbot. The ntfy relay can use the public `ntfy.sh` server, and anyone who
knows the topic can see that reply text. The topic and signing secret are long
random values stored on the device and never logged in full.

## More

Hidden under **More**:

- wake phrase
- microphone and speaker (Auto picks capture from `arecord -l`, preferring a Jabra or other USB mic, and picks playback from `aplay -l`)
- the chosen mic and speaker names, last capture peak/RMS, and the last error
- volume
- Test mic (records 3 seconds, then shows peak, RMS, and what Vosk heard) and Test speaker
- reply delivery: Direct HTTP or ntfy relay
- optional Deskbot reply URL for Direct HTTP
- reply timeout
- optional settings password (standalone only)
- ntfy server, when ntfy relay is selected
- Clear history, on the Recent exchanges card
- Show setup QR

## How to test without the Pi

```bash
python3 -m venv .venv
.venv/bin/pip install -r requirements-dev.txt
.venv/bin/pytest -q

docker build -t ghcr.io/fpc26/deskbot:0.3.5 .
docker run --rm ghcr.io/fpc26/deskbot:0.3.5 python -m deskbot.smoke
docker compose -f docker-compose.ci.yml up -d
curl -fsS http://127.0.0.1:8747/health
```

The smoke test feeds a WAV through Vosk, a mocked brain, and Piper, then checks
that a WAV comes out. CI runs that path on amd64 and also starts the standalone
Compose file in test mode (no USB audio device required).

## License

Deskbot is released under the MIT License. See [LICENSE](LICENSE).
Copyright (c) 2026 fpc26.

## Third-party licenses

Bundled components and the upstream sources used to check each license are
listed in [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md).

| Component | License |
| --- | --- |
| Vosk API 0.3.45 | Apache 2.0 |
| `vosk-model-small-en-us-0.15` | Apache 2.0 |
| Piper engine (`rhasspy/piper` 2023.11.14-2 binary) | MIT |
| eSpeak NG, linked by that Piper binary | GPL-3.0-or-later |
| Voice `en_US-kristin-medium` | Model card names the LibriVox dataset as public domain; the trainer lists the voice as public domain. The model card does not name a separate license for the weights. |
| segno (QR codes) | BSD |

The kristin `MODEL_CARD` is copied into the image at
`/opt/models/KRISTIN_MODEL_CARD`.

The current PyPI package `piper-tts` is GPL-3.0. This image uses the older MIT
rhasspy Piper binary instead. That binary still ships eSpeak NG, which is
GPL-3.0-or-later.

## Credits

Some audio, Vosk, and Piper handling was adapted from
[fpc26](https://github.com/fpc26)'s
[KosmoHub](https://github.com/fpc26/KosmoHub) project, which already runs Vosk
and Piper on a Raspberry Pi 4:

- Vosk small English model `vosk-model-small-en-us-0.15` and the WAV
  transcription loop from `kosmo_stt.py`
- Piper CLI flags (`--model`, `--output_file`) and playback timeout sized to
  the WAV length, from `kosmo_tts.py`
- 16 kHz mono capture and 1.2 s hang, from `kosmo_audio_capture.py`. The old
  fixed RMS threshold of 300 is replaced by a noise-floor threshold measured
  in the first 300 ms.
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
- If Push to talk or the wake phrase returns no text, open **More**, run
  **Test mic**, and check the peak. A peak near 0 usually means the puck mic
  is muted or the capture card is wrong. The chosen capture device is listed
  under More.
- First image pull is a few hundred MB because the Vosk model, Piper binary,
  and kristin voice are baked in.
