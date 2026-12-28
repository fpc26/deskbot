# Contributing to Deskbot

## Release checklist

Every release must bump the version. Never republish an image under a version tag that already exists in GHCR. Umbrel shows its Update button only when the store app version changes, and a reused tag can leave a Pi on the old image.

1. Choose a new version. Do not reuse `0.3.1`, `0.3.2`, or any tag already published to `ghcr.io/fpc26/deskbot`.
2. Bump that version everywhere:
   - `deskbot-voice/umbrel-app.yml` `version` and `releaseNotes`
   - store files in this repository (`umbrel-app-store.yml` points at `deskbot-voice`)
   - image tag in `Dockerfile`, CI, Umbrel compose, standalone compose, and `install.sh`
   - `app/deskbot/__init__.py` and the README image name
3. Push `main`. CI fails if `ghcr.io/fpc26/deskbot:<version>` already exists, unless this commit only pins the digest of that already published tag.
4. After the image is published, pin `image: ghcr.io/fpc26/deskbot:<version>@sha256:<multi-arch-digest>` so the update is guaranteed to pull that build.
5. Confirm the app page shows the new version, and that Umbrel offers Update to users on the previous version.

See also `AGENTS.md`.
