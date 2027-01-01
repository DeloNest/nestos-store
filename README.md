# NestOS App Store definitions

Public catalog of curated Compose applications for NestOS.

- `apps/<id>/app.yaml` — metadata, localized name/description, devices, architecture, source and license.
- `apps/<id>/compose.yaml` — exact Compose manifest submitted to the NestOS policy engine. Images are pinned to real registry digests.
- `channels.json` — stable, testing, and unverified versions per application.
- `tools/import/casaos/` — CasaOS AppStore format adapter with attribution in `NOTICE`.
- `.github/workflows/` — validation and Ed25519 index signing/publishing (all Actions pinned by commit SHA).

The signed index is published on the `index` branch as `index.json`. The private signing key exists only in the GitHub `signing` environment secret restricted to `main`; the public key is embedded in NestOS.
