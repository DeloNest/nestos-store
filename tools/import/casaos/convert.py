#!/usr/bin/env python3
"""Convert a CasaOS-style app directory into a NestOS store app definition.

CasaOS AppStore format reference: https://github.com/IceWhaleTech/CasaOS-AppStore
See NOTICE in this directory for attribution and license information.
"""
from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path

import yaml

ALLOWED_TOP = {"name", "services", "volumes", "networks"}
DIGEST_RE = re.compile(r"^[^\s@]+@sha256:([0-9a-f]{64})$")


def _first_text(mapping, *keys, default=""):
    if not isinstance(mapping, dict):
        return default
    for key in keys:
        value = mapping.get(key)
        if isinstance(value, str) and value.strip():
            return value.strip()
        if isinstance(value, dict):
            for lang in ("ar", "en", "en_us", "ar_sa"):
                nested = value.get(lang)
                if isinstance(nested, str) and nested.strip():
                    return nested.strip()
    return default


def _sanitize_id(raw: str) -> str:
    cleaned = re.sub(r"[^A-Za-z0-9._-]+", "-", raw.strip().lower()).strip(".-_")
    return cleaned[:64] or "imported-app"


def _map_volumes(compose: dict, app_id: str) -> None:
    services = compose.get("services")
    if not isinstance(services, dict):
        return
    old_prefixes = (f"/DATA/AppData/{app_id}", "/DATA/AppData", "${AppData}")
    for service in services.values():
        if not isinstance(service, dict) or not isinstance(service.get("volumes"), list):
            continue
        rewritten = []
        for entry in service["volumes"]:
            if isinstance(entry, str):
                for prefix in old_prefixes:
                    if entry.startswith(prefix):
                        entry = "${APP_DATA}" + entry[len(prefix):]
                        break
            rewritten.append(entry)
        service["volumes"] = rewritten


def convert_app(source_dir: Path, output_dir: Path) -> dict:
    compose_file = None
    for name in ("docker-compose.yml", "docker-compose.yaml", "compose.yaml", "compose.yml"):
        candidate = source_dir / name
        if candidate.is_file():
            compose_file = candidate
            break
    if compose_file is None:
        raise ValueError(f"no compose file found in {source_dir}")
    compose = yaml.safe_load(compose_file.read_text(encoding="utf-8"))
    if not isinstance(compose, dict):
        raise ValueError("CasaOS compose must be a mapping")
    x_casaos = compose.pop("x-casaos", {}) or {}
    if not isinstance(x_casaos, dict):
        raise ValueError("x-casaos metadata must be a mapping")
    unknown = set(compose) - ALLOWED_TOP
    if unknown:
        raise ValueError(f"unsupported compose top-level keys: {sorted(unknown)}")

    raw_id = str(x_casaos.get("store_app_id") or source_dir.name)
    app_id = _sanitize_id(raw_id)
    _map_volumes(compose, app_id)

    services = compose.get("services")
    if not isinstance(services, dict) or not services:
        raise ValueError("compose has no services")
    images = []
    devices: dict[str, dict] = {}
    for service in services.values():
        if not isinstance(service, dict):
            raise ValueError("service must be a mapping")
        image = service.get("image", "")
        if not isinstance(image, str) or not DIGEST_RE.match(image):
            raise ValueError(
                f"image '{image}' must be pinned to @sha256:<64 hex> before import"
            )
        hexpart = image.rsplit("@sha256:", 1)[1]
        if all(ch == hexpart[0] for ch in hexpart):
            raise ValueError("placeholder image digests are not allowed")
        images.append(image)
        for dev in service.get("devices", []) or []:
            if not isinstance(dev, str):
                raise ValueError("device spec must be a string")
            path = dev.split(":", 1)[0]
            devices.setdefault(path, {"path": path, "optional": path == "/dev/dri"})

    english_name = _first_text(x_casaos, "title", "name") or _first_text(compose, "name") or app_id
    english_desc = _first_text(x_casaos, "description", "tagline") or english_name
    source = (
        _first_text(x_casaos, "source")
        or _first_text(x_casaos, "repo_url")
        or "https://github.com/IceWhaleTech/CasaOS-AppStore"
    )
    developer = _first_text(x_casaos, "developer", "author") or "CasaOS community"
    license_name = _first_text(x_casaos, "license") or "Unknown"
    architectures = x_casaos.get("architectures")
    if not isinstance(architectures, list) or not architectures:
        architectures = ["amd64"]
    architectures = [a for a in architectures if a in ("amd64", "arm64", "armv7")] or ["amd64"]
    port = x_casaos.get("port_map")
    try:
        port = int(port) if port is not None and str(port).strip() else None
    except ValueError:
        port = None
    version = str(x_casaos.get("version") or "1.0.0")
    if not re.match(r"^[0-9]+(\.[0-9]+){1,3}([-.][A-Za-z0-9.-]+)?$", version):
        version = "1.0.0"
    category = (_first_text(x_casaos, "category") or "tools").lower().replace(" ", "-")
    healthcheck = _first_text(x_casaos, "index") or "/"

    app = {
        "schema_version": 1,
        "id": app_id,
        "version": version,
        "name": {"ar": english_name, "en": english_name},
        "description": {"ar": english_desc, "en": english_desc},
        "icon": "icon.svg",
        "category": category,
        "developer": developer,
        "repo_url": source,
        "source": source,
        "license": license_name,
        "architectures": architectures,
        "min_ram_mb": int(x_casaos.get("min_ram_mb") or 256),
        "port": port,
        "healthcheck_path": healthcheck,
        "featured": False,
        "provides": [],
        "requires": [],
        "image": images[0],
        "devices": list(devices.values()),
        "highlights": [],
    }

    output_dir.mkdir(parents=True, exist_ok=True)
    (output_dir / "compose.yaml").write_text(
        yaml.safe_dump(compose, sort_keys=False, allow_unicode=True), encoding="utf-8"
    )
    (output_dir / "app.yaml").write_text(
        yaml.safe_dump(app, sort_keys=False, allow_unicode=True), encoding="utf-8"
    )
    (output_dir / "icon.svg").write_text(
        '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 64 64">'
        '<rect width="64" height="64" rx="16" fill="#006A6A"/>'
        '<text x="32" y="39" text-anchor="middle" font-size="24" fill="#fff">'
        f'{app_id[:2].upper()}</text></svg>\n',
        encoding="utf-8",
    )
    return app


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("source", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    app = convert_app(args.source, args.output)
    print(f"Converted CasaOS app '{app['id']}' -> {args.output}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
