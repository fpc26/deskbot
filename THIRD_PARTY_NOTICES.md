# Third-party notices

Deskbot itself is MIT-licensed. See `LICENSE`.

The published image also contains the components below. Licenses were checked
against the upstream sources named here. This file is a notice, not a
relicense of those components.

## Speech recognition

### Vosk API 0.3.45

- Upstream: https://github.com/alphacep/vosk-api
- Package: https://pypi.org/project/vosk/0.3.45/
- License: Apache License 2.0
- Evidence: `COPYING` in alphacep/vosk-api is the Apache License 2.0 text.
  The PyPI classifier for 0.3.45 is `License :: OSI Approved :: Apache Software License`.

### vosk-model-small-en-us-0.15

- Upstream: https://alphacephei.com/vosk/models/vosk-model-small-en-us-0.15.zip
- License: Apache License 2.0
- Evidence: the official Vosk model list at https://alphacephei.com/vosk/models
  lists `vosk-model-small-en-us-0.15` as Apache 2.0. The archive `README`
  states `Copyright 2020 Alpha Cephei Inc` and does not include a separate
  license file.

## Speech synthesis

### rhasspy/piper 2023.11.14-2

- Upstream: https://github.com/rhasspy/piper/releases/tag/2023.11.14-2
- License: MIT
- Evidence: https://github.com/rhasspy/piper/blob/2023.11.14-2/LICENSE.md
  is the MIT License, `Copyright (c) 2022 Michael Hansen`.

The Linux release tarball used by the image also contains these libraries:

| Bundled file | Component | License | Evidence |
| --- | --- | --- | --- |
| `libpiper_phonemize.so.1.2.0` | piper-phonemize | MIT | https://github.com/rhasspy/piper-phonemize/blob/master/LICENSE.md, `Copyright (c) 2023 Michael Hansen` |
| `libonnxruntime.so.1.14.1` | ONNX Runtime 1.14.1 | MIT | https://github.com/microsoft/onnxruntime/blob/v1.14.1/LICENSE |
| `libespeak-ng.so.1.52.0.1`, `espeak-ng`, `espeak-ng-data/` | eSpeak NG 1.52 | GPL-3.0-or-later | https://github.com/espeak-ng/espeak-ng/blob/1.52.0/README.md and `COPYING` (GNU GPL version 3) |
| `libtashkeel_model.ort` | libtashkeel model | MIT | https://github.com/mush42/libtashkeel, `Copyright (c) 2023 Musharraf` |

eSpeak NG is GPL-3.0-or-later. The Piper binary links it. Redistributing the
Deskbot image therefore also redistributes GPL-covered eSpeak NG binaries.
Corresponding source is the upstream eSpeak NG 1.52.0 tree:
https://github.com/espeak-ng/espeak-ng/tree/1.52.0

The current PyPI package `piper-tts` is GPL-3.0. This image uses the older
MIT rhasspy Piper binary release instead. That choice does not remove the
eSpeak NG GPL terms for the libraries inside that binary release.

### Piper voice en_US-kristin-medium

- Files shipped: `en_US-kristin-medium.onnx`, `en_US-kristin-medium.onnx.json`,
  and `MODEL_CARD`
- Upstream: https://huggingface.co/rhasspy/piper-voices/tree/v1.0.0/en/en_US/kristin/medium
- Model card: https://huggingface.co/rhasspy/piper-voices/raw/v1.0.0/en/en_US/kristin/medium/MODEL_CARD

What the upstream texts actually say:

- The model card does **not** name a license for the trained ONNX weights.
  Its dataset section says URL `https://librivox.org` and `License: public domain`.
  Training notes say the voice was trained from scratch on about 11.5 hours of
  LibriVox recordings.
- The trainer's page, https://brycebeattie.com/files/tts/, lists Kristin as
  `License: public domain` and says the voices may be used and uploaded.
- The `rhasspy/piper-voices` repository card at tag `v1.0.0` sets
  `license: mit` for the collection. That repository-level tag does not replace
  a per-voice model card.
- LibriVox states that its recordings are public domain in the USA, and that
  public-domain status is not guaranteed in every other country:
  https://librivox.org/pages/public-domain/

Redistribution: the dataset and the trainer both describe this voice as public
domain, and the Hugging Face collection is tagged MIT. The model card itself
does not grant a separate software license for the weights. Deskbot ships the
voice unchanged and keeps the model card in the image at
`/opt/models/KRISTIN_MODEL_CARD`. Anyone redistributing the voice outside the
USA should check local copyright status of the underlying LibriVox recordings.

## Python packages installed in the image

| Package | Version | License | Evidence |
| --- | --- | --- | --- |
| fastapi | 0.115.6 | MIT | PyPI classifier and https://github.com/fastapi/fastapi/blob/0.115.6/LICENSE |
| uvicorn | 0.34.0 | BSD-3-Clause | PyPI `license` field and https://github.com/encode/uvicorn/blob/0.34.0/LICENSE.md |
| httpx | 0.28.1 | BSD-3-Clause | PyPI `license` field and https://github.com/encode/httpx/blob/0.28.1/LICENSE.md |
| segno | 1.6.6 | BSD-3-Clause | PyPI classifier and https://github.com/heuer/segno/blob/1.6.6/LICENSE |

Transitive Python dependencies and Debian packages from the
`python:3.12.8-slim-bookworm` base image keep their own upstream licenses.

## umbrelOS

umbrelOS is licensed under the PolyForm Noncommercial license. Deskbot's Umbrel
package is for people who already run Umbrel. umbrelOS is not bundled in this
repository.
