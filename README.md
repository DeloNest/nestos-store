# NestOS App Store definitions

Public catalog of curated Compose applications for NestOS.

- `apps/<id>/app.yaml` — metadata, localized name/description, devices, architecture, source and license.
- `apps/<id>/compose.yaml` — exact Compose manifest submitted to the NestOS policy engine. Images are pinned to real registry digests.
- `channels.json` — stable, testing, and unverified versions per application.
- `tools/import/casaos/` — CasaOS AppStore format adapter with attribution in `NOTICE`.
- `.github/workflows/` — validation and Ed25519 index signing/publishing (all Actions pinned by commit SHA).

The signed index is published on the `index` branch as `index.json`. The private signing key exists only in the GitHub `signing` environment secret restricted to `main`; the public key is embedded in NestOS.

## nest-check

`python3 tools/nest_check.py --app <id>` runs the store acceptance gates: structure/policy,
clean install, upgrade from a previous Compose with data preservation, a stability window,
the app-specific `apps/<id>/test.sh`, and Grype (no new critical vulnerabilities versus the
previous image). It writes a JSON report with `decision: testing` or `unverified` plus the
reason. Point `NESTOS_POLICY_CHECK_BIN` at NestOS's `nestos-policy-check` binary to use the
authoritative policy engine; otherwise the store-side mirror in `tools/store_policy.py` is used.

The target workflow is: Renovate opens a PR with a new stable tag + digest → `nest-check`
runs → passing candidates move to `testing` and, after three days without a blocker, to
`stable`; failed candidates keep `stable` unchanged and are recorded under `unverified` with
the nest-check reason. `build-payload` includes the `channels` object in the signed index so
NestOS can consume it in the store UI phase.

The automation is split as follows:

- `renovate.json` targets the `testing` branch and updates `app.yaml` (version + digest) and
  `compose.yaml` (tag + digest).
- `nest-check.yml` runs the acceptance gates on the PR; `record-candidate.yml` then merges a
  passing Renovate PR into `testing`, or records a failed candidate under `unverified` on
  `main` (stable stays untouched).
- `promote-channels.yml` publishes `testing` entries on `main` when `testing` changes and
  promotes entries that are at least three days old (or were forced manually) by copying the
  candidate app files and updating `channels.json`.
- The `testing` branch must exist (created from `main`) and be part of the repository before
  Renovate can target it. `tools/test_channels.py` verifies the lifecycle logic locally.
