#!/usr/bin/env python3
"""Validate NestOS store definitions and build deterministic signed-index payloads."""
from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

import yaml

from store_policy import evaluate as evaluate_policy

ROOT = Path(__file__).resolve().parent.parent
DIGEST_RE = re.compile(r"^[^\s@]+@sha256:([0-9a-f]{64})$")
VERSION_RE = re.compile(r"^[0-9]+(\.[0-9]+){1,3}([-.][A-Za-z0-9.-]+)?$")
APP_ID_RE = re.compile(r"^[A-Za-z0-9](?:[A-Za-z0-9._-]{0,62}[A-Za-z0-9])?$")


def load_yaml(path: Path):
    with path.open("r", encoding="utf-8") as fh:
        return yaml.safe_load(fh)


def fail(msg: str) -> None:
    raise ValueError(msg)


def valid_digest(image: str) -> bool:
    m = DIGEST_RE.match(image)
    if not m:
        return False
    hexpart = m.group(1)
    return not all(ch == hexpart[0] for ch in hexpart)


def image_identity(image: str) -> tuple[str, str]:
    """Return (repository-without-tag, digest) for `repo[:tag]@sha256:<hex>`."""
    repo, digest = image.rsplit("@sha256:", 1)
    last = repo.rsplit("/", 1)[-1]
    if ":" in last:
        repo = repo.rsplit(":", 1)[0]
    return repo, digest


def validate_app(app_dir: Path) -> dict:
    app_id = app_dir.name
    if not APP_ID_RE.match(app_id):
        fail(f"{app_id}: invalid app directory id")
    app_file = app_dir / "app.yaml"
    compose_file = app_dir / "compose.yaml"
    if not app_file.is_file() or not compose_file.is_file():
        fail(f"{app_id}: app.yaml and compose.yaml are required")

    app = load_yaml(app_file)
    if not isinstance(app, dict):
        fail(f"{app_id}: app.yaml must be a mapping")
    required = [
        "schema_version", "id", "version", "name", "description", "icon",
        "category", "developer", "repo_url", "source", "license",
        "architectures", "min_ram_mb", "port", "healthcheck_path", "featured",
        "provides", "requires", "image", "devices", "highlights",
    ]
    for key in required:
        if key not in app:
            fail(f"{app_id}: missing app.yaml field '{key}'")
    if app["schema_version"] != 1:
        fail(f"{app_id}: unsupported schema_version")
    if app["id"] != app_id:
        fail(f"{app_id}: id must match directory name")
    if not isinstance(app["version"], str) or not VERSION_RE.match(app["version"]):
        fail(f"{app_id}: invalid version '{app['version']}'")
    for loc in ("name", "description"):
        if not isinstance(app[loc], dict):
            fail(f"{app_id}: {loc} must contain ar/en")
        for lang in ("ar", "en"):
            if not isinstance(app[loc].get(lang), str) or not app[loc][lang].strip():
                fail(f"{app_id}: missing {loc}.{lang}")
    if not isinstance(app["repo_url"], str) or not app["repo_url"].startswith("https://"):
        fail(f"{app_id}: repo_url must be https")
    if not isinstance(app["source"], str) or not app["source"].startswith("https://"):
        fail(f"{app_id}: source must be https")
    if not isinstance(app["icon"], str) or not (app_dir / app["icon"]).is_file():
        fail(f"{app_id}: icon file is missing")
    if not isinstance(app["architectures"], list) or not app["architectures"]:
        fail(f"{app_id}: architectures must be a non-empty list")
    for arch in app["architectures"]:
        if arch not in ("amd64", "arm64", "armv7"):
            fail(f"{app_id}: unsupported architecture '{arch}'")
    if not isinstance(app["min_ram_mb"], int) or app["min_ram_mb"] < 64:
        fail(f"{app_id}: invalid min_ram_mb")
    if app["port"] is not None and (not isinstance(app["port"], int) or not (0 < app["port"] < 65536)):
        fail(f"{app_id}: invalid port")
    if not isinstance(app["healthcheck_path"], str):
        fail(f"{app_id}: invalid healthcheck_path")
    if not isinstance(app["featured"], bool):
        fail(f"{app_id}: featured must be boolean")
    for cap_key in ("provides", "requires"):
        if not isinstance(app[cap_key], list) or any(not isinstance(v, str) or not v for v in app[cap_key]):
            fail(f"{app_id}: {cap_key} must be a list of strings")
    if not isinstance(app["highlights"], list) or any(not isinstance(v, str) for v in app["highlights"]):
        fail(f"{app_id}: highlights must be a list of strings")
    if not valid_digest(app["image"]):
        fail(f"{app_id}: image must be pinned to a real @sha256 digest")

    devices = app["devices"]
    if not isinstance(devices, list):
        fail(f"{app_id}: devices must be a list")
    declared_devices = {}
    for dev in devices:
        if not isinstance(dev, dict) or not isinstance(dev.get("path"), str) or not dev["path"].startswith("/dev/"):
            fail(f"{app_id}: invalid device declaration")
        if not isinstance(dev.get("optional", False), bool):
            fail(f"{app_id}: device optional must be boolean")
        declared_devices[dev["path"]] = bool(dev.get("optional", False))

    compose_text = compose_file.read_text(encoding="utf-8")
    compose = yaml.safe_load(compose_text)
    if not isinstance(compose, dict):
        fail(f"{app_id}: compose.yaml must be a mapping")
    extra_top = set(compose) - {"name", "services", "volumes", "networks"}
    if extra_top:
        fail(f"{app_id}: unsupported top-level compose keys: {sorted(extra_top)}")
    services = compose.get("services")
    if not isinstance(services, dict) or not services:
        fail(f"{app_id}: compose.yaml must define services")
    images = set()
    for svc_name, svc in services.items():
        if not isinstance(svc, dict):
            fail(f"{app_id}: service {svc_name} must be a mapping")
        image = svc.get("image", "")
        if not isinstance(image, str) or not valid_digest(image):
            fail(f"{app_id}: service {svc_name} image must be pinned to a real @sha256 digest")
        images.add(image)
        for spec in svc.get("devices", []) or []:
            if not isinstance(spec, str):
                fail(f"{app_id}: device spec must be a string")
            host_path = spec.split(":", 1)[0]
            if host_path not in declared_devices:
                fail(f"{app_id}: compose device '{host_path}' is not declared in app.yaml devices")
    app_identity = image_identity(app["image"])
    if app_identity not in {image_identity(image) for image in images}:
        fail(f"{app_id}: app.yaml image (repository + digest) must match an image in compose.yaml")

    policy = evaluate_policy(
        compose,
        app_id=app_id,
        declared_devices=list(declared_devices),
    )
    if policy["decision"] == "denied":
        summary = "; ".join(v["message"] for v in policy["violations"])
        fail(f"{app_id}: compose rejected by store policy: {summary}")
    for perm in policy["permissions"]:
        if perm["kind"] in ("host_network", "user_directory_mount"):
            fail(f"{app_id}: store apps must not request {perm['kind']}: {perm['detail']}")

    return {
        "id": app_id,
        "app": app,
        "compose_yaml": compose_text,
    }


def load_store(root: Path, allow_candidate: bool = False) -> tuple[list[dict], dict]:
    apps_root = root / "apps"
    if not apps_root.is_dir():
        fail("apps/ directory is missing")
    validated = [validate_app(d) for d in sorted(apps_root.iterdir()) if d.is_dir()]
    if not validated:
        fail("no applications found")

    channels_file = root / "channels.json"
    if not channels_file.is_file():
        fail("channels.json is missing")
    channels = json.loads(channels_file.read_text(encoding="utf-8"))
    if channels.get("schema_version") != 1 or not isinstance(channels.get("apps"), dict):
        fail("channels.json has invalid shape")
    ids = {item["id"] for item in validated}
    if set(channels["apps"].keys()) != ids:
        fail("channels.json keys must exactly match apps/")
    for item in validated:
        app_id = item["id"]
        ch = channels["apps"][app_id]
        if not isinstance(ch, dict):
            fail(f"channels.{app_id}: must be an object")
        if not allow_candidate and ch.get("stable") != item["app"]["version"]:
            fail(f"channels.{app_id}: stable version must match app.yaml version")
        for key in ("testing", "unverified"):
            if not isinstance(ch.get(key), list):
                fail(f"channels.{app_id}: {key} must be a list")
            for entry in ch[key]:
                if isinstance(entry, str):
                    if not VERSION_RE.match(entry):
                        fail(f"channels.{app_id}.{key}: invalid version '{entry}'")
                elif isinstance(entry, dict):
                    version = entry.get("version")
                    if not isinstance(version, str) or not VERSION_RE.match(version):
                        fail(f"channels.{app_id}.{key}: entry requires a valid 'version'")
                    if key == "unverified" and not isinstance(entry.get("reason"), str):
                        fail(f"channels.{app_id}.unverified: 'reason' is required")
                    if "image" in entry and (
                        not isinstance(entry["image"], str) or not valid_digest(entry["image"])
                    ):
                        fail(f"channels.{app_id}.{key}: 'image' must be a digest-pinned image")
                    if "compose_yaml" in entry and not isinstance(entry["compose_yaml"], str):
                        fail(f"channels.{app_id}.{key}: 'compose_yaml' must be a string")
                    if "checked_at" in entry and not isinstance(entry["checked_at"], int):
                        fail(f"channels.{app_id}.{key}: 'checked_at' must be an integer")
                    for flag in ("security_fix", "promote_now"):
                        if flag in entry and not isinstance(entry[flag], bool):
                            fail(f"channels.{app_id}.{key}: '{flag}' must be boolean")
                else:
                    fail(f"channels.{app_id}.{key}: entries must be version strings or objects")
    return validated, channels


def payload_from(
    validated: list[dict],
    channels: dict,
    serial: int,
    issued_at: int,
    expires_at: int,
) -> dict:
    apps = []
    for item in validated:
        app = item["app"]
        apps.append({
            "id": item["id"],
            "name": app["name"]["ar"],
            "name_en": app["name"]["en"],
            "description": app["description"]["ar"],
            "description_en": app["description"]["en"],
            "version": app["version"],
            "image": app["image"],
            "min_ram_mb": app["min_ram_mb"],
            "devices": [
                {"path": d["path"], "optional": bool(d.get("optional", False))}
                for d in app["devices"]
            ],
            "provides": app["provides"],
            "requires": app["requires"],
            "compose_yaml": item["compose_yaml"],
            "healthcheck_path": app["healthcheck_path"],
            "category": app["category"],
            "developer": app["developer"],
            "repo_url": app["repo_url"],
            "port": app["port"],
            "highlights": app["highlights"],
            "featured": app["featured"],
        })
    return {
        "schema_version": 1,
        "serial": serial,
        "issued_at": issued_at,
        "expires_at": expires_at,
        "apps": apps,
        "channels": channels,
    }


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--root", type=Path, default=ROOT)
    sub = parser.add_subparsers(dest="cmd", required=True)
    validate_cmd = sub.add_parser("validate")
    validate_cmd.add_argument("--allow-candidate", action="store_true")
    build = sub.add_parser("build-payload")
    build.add_argument("--serial", type=int, required=True)
    build.add_argument("--issued-at", type=int, required=True)
    build.add_argument("--expires-at", type=int, required=True)
    build.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()

    validated, channels = load_store(
        args.root, allow_candidate=getattr(args, "allow_candidate", False)
    )
    if args.cmd == "validate":
        print(f"OK: {len(validated)} apps validated")
        return 0
    if args.serial <= 0 or args.expires_at <= args.issued_at:
        fail("serial must be > 0 and expires_at must be after issued_at")
    payload = payload_from(validated, channels, args.serial, args.issued_at, args.expires_at)
    data = json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode("utf-8")
    args.output.write_bytes(data)
    print(f"Wrote payload serial={args.serial} apps={len(validated)} bytes={len(data)}")
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except Exception as exc:  # noqa: BLE001
        print(f"ERROR: {exc}", file=sys.stderr)
        sys.exit(1)
