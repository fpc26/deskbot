# Deskbot agent notes

## Release checklist

Every release must bump the version. Never republish an image under a version tag that already exists in GHCR. Umbrel shows Update only when `deskbot-voice/umbrel-app.yml` `version` changes, and Docker will keep a tag it already pulled unless the compose file pins a new digest.

Before pushing a release to `main`:

1. Bump the version in all of these places, to the same new value:
   - `deskbot-voice/umbrel-app.yml` (`version` and `releaseNotes`)
   - `app/deskbot/__init__.py`
   - `Dockerfile` (`org.opencontainers.image.version`)
   - `.github/workflows/ci.yml` (image tag)
   - `deskbot-voice/docker-compose.yml`
   - `docker-compose.yml`
   - `docker-compose.ci.yml`
   - `install.sh`
   - `README.md`
   - `tests/test_umbrel_manifest.py`
2. Confirm `ghcr.io/fpc26/deskbot:<new-version>` does not already exist.
3. Push `main` and wait until CI publishes that new tag.
4. Pin the published multi-arch digest in the Umbrel compose file, the standalone compose file, and `install.sh`, as `ghcr.io/fpc26/deskbot:<version>@sha256:<digest>`. Set `DESKBOT_IMAGE_DIGEST` to the short digest.
5. Push the digest pin. Do not rebuild or republish that same version tag. CI allows this follow-up only when the tag already exists and the compose files pin the digest that GHCR currently serves for it.
6. Confirm Umbrel will offer Update to installs still on the previous version.

A later code change needs another version bump. Do not move an existing version tag to a new image.
