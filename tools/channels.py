#!/usr/bin/env python3
"""Channel state machine for the NestOS store.

- `publish-testing`: copy candidate versions from the `testing` tree into
  `channels.json` -> `testing` entries (with image, compose, checked_at).
- `record-unverified`: record a failed candidate under `unverified` with its
  reason while leaving `stable` and `apps/` untouched.
- `promote`: promote `testing` entries that are older than `--min-age-days`
  (or forced / marked `security_fix`/`promote_now`) into stable by copying the
  candidate app files and updating `channels.json`.
"""
from __future__ import annotations

import argparse
import json
import shutil
import sys
import time
from pathlib import Path

import yaml

from validate_store import load_yaml


def read_channels(root: Path) -> dict:
    path = root / "channels.json"
    data = json.loads(path.read_text(encoding="utf-8"))
    if data.get("schema_version") != 1 or not isinstance(data.get("apps"), dict):
        raise ValueError("channels.json has invalid shape")
    return data


def write_channels(root: Path, channels: dict) -> None:
    path = root / "channels.json"
    path.write_text(
        json.dumps(channels, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )


def candidate_app(testing_root: Path, app_id: str) -> tuple[dict, str] | None:
    app_dir = testing_root / "apps" / app_id
    app_file = app_dir / "app.yaml"
    compose_file = app_dir / "compose.yaml"
    if not app_file.is_file() or not compose_file.is_file():
        return None
    app = load_yaml(app_file)
    return app, compose_file.read_text(encoding="utf-8")


def new_entry(app: dict, compose: str, now: int, previous: dict | None = None) -> dict:
    entry = {
        "version": app["version"],
        "image": app["image"],
        "compose_yaml": compose,
        "checked_at": now,
        "security_fix": False,
        "promote_now": False,
    }
    if previous and previous.get("version") == app["version"]:
        entry["checked_at"] = previous.get("checked_at", now)
        entry["security_fix"] = bool(previous.get("security_fix", False))
        entry["promote_now"] = bool(previous.get("promote_now", False))
    return entry


def publish_testing(main_root: Path, testing_root: Path, now: int) -> bool:
    channels = read_channels(main_root)
    changed = False
    for app_id, ch in channels["apps"].items():
        candidate = candidate_app(testing_root, app_id)
        if candidate is None:
            continue
        app, compose = candidate
        version = app["version"]
        if version == ch.get("stable"):
            if ch.get("testing"):
                ch["testing"] = []
                changed = True
        else:
            previous = next(
                (e for e in ch.get("testing", []) if isinstance(e, dict) and e.get("version") == version),
                None,
            )
            entry = new_entry(app, compose, now, previous)
            if ch.get("testing") != [entry]:
                ch["testing"] = [entry]
                changed = True
        unverified = ch.get("unverified", [])
        filtered = [
            e for e in unverified
            if not (isinstance(e, dict) and e.get("version") == version)
        ]
        if filtered != unverified:
            ch["unverified"] = filtered
            changed = True
    if changed:
        write_channels(main_root, channels)
    return changed


def record_unverified(
    main_root: Path,
    candidate_root: Path,
    app_id: str,
    reason: str,
    now: int,
) -> bool:
    channels = read_channels(main_root)
    if app_id not in channels["apps"]:
        raise ValueError(f"app '{app_id}' is not present on the stable main branch")
    candidate = candidate_app(candidate_root, app_id)
    if candidate is None:
        raise ValueError(f"candidate app '{app_id}' is missing app.yaml/compose.yaml")
    app, compose = candidate
    ch = channels["apps"][app_id]
    if app["version"] == ch.get("stable"):
        return False
    entry = {
        "version": app["version"],
        "image": app["image"],
        "compose_yaml": compose,
        "reason": reason,
        "checked_at": now,
    }
    existing = ch.get("unverified", [])
    filtered = [
        e for e in existing
        if not (isinstance(e, dict) and e.get("version") == entry["version"])
    ]
    ch["unverified"] = filtered + [entry]
    ch["testing"] = [
        e for e in ch.get("testing", [])
        if not (isinstance(e, dict) and e.get("version") == entry["version"])
    ]
    write_channels(main_root, channels)
    return True


def copy_candidate_to_main(main_root: Path, testing_root: Path, app_id: str) -> None:
    src = testing_root / "apps" / app_id
    dst = main_root / "apps" / app_id
    if not src.is_dir():
        raise ValueError(f"candidate app directory is missing: {src}")
    if dst.exists():
        shutil.rmtree(dst)
    shutil.copytree(src, dst)


def promote(
    main_root: Path,
    testing_root: Path,
    *,
    now: int,
    min_age_days: int,
    force_apps: set[str],
) -> list[str]:
    publish_testing(main_root, testing_root, now)
    channels = read_channels(main_root)
    promoted: list[str] = []
    for app_id, ch in channels["apps"].items():
        entries = [e for e in ch.get("testing", []) if isinstance(e, dict)]
        candidate = candidate_app(testing_root, app_id)
        if candidate is None or not entries:
            continue
        app, _compose = candidate
        version = app["version"]
        entry = next((e for e in entries if e.get("version") == version), None)
        if entry is None:
            continue
        age = now - int(entry.get("checked_at", now))
        immediate = bool(entry.get("security_fix")) or bool(entry.get("promote_now")) or app_id in force_apps
        if not immediate and age < min_age_days * 86400:
            continue
        copy_candidate_to_main(main_root, testing_root, app_id)
        ch["stable"] = version
        ch["testing"] = []
        ch["unverified"] = [
            e for e in ch.get("unverified", [])
            if not (isinstance(e, dict) and e.get("version") == version)
        ]
        promoted.append(app_id)
    write_channels(main_root, channels)
    return promoted


def main() -> int:
    parser = argparse.ArgumentParser()
    sub = parser.add_subparsers(dest="cmd", required=True)

    publish = sub.add_parser("publish-testing")
    publish.add_argument("--root", type=Path, required=True)
    publish.add_argument("--testing-root", type=Path, required=True)
    publish.add_argument("--now", type=int, default=int(time.time()))

    record = sub.add_parser("record-unverified")
    record.add_argument("--root", type=Path, required=True)
    record.add_argument("--candidate-root", type=Path, required=True)
    record.add_argument("--app", required=True)
    record.add_argument("--reason", required=True)
    record.add_argument("--now", type=int, default=int(time.time()))

    promote_cmd = sub.add_parser("promote")
    promote_cmd.add_argument("--root", type=Path, required=True)
    promote_cmd.add_argument("--testing-root", type=Path, required=True)
    promote_cmd.add_argument("--min-age-days", type=int, default=3)
    promote_cmd.add_argument("--now", type=int, default=int(time.time()))
    promote_cmd.add_argument("--force-app", action="append", default=[])

    args = parser.parse_args()
    if args.cmd == "publish-testing":
        changed = publish_testing(args.root, args.testing_root, args.now)
        print(json.dumps({"changed": changed}))
        return 0
    if args.cmd == "record-unverified":
        changed = record_unverified(
            args.root, args.candidate_root, args.app, args.reason, args.now
        )
        print(json.dumps({"changed": changed}))
        return 0
    if args.cmd == "promote":
        promoted = promote(
            args.root,
            args.testing_root,
            now=args.now,
            min_age_days=args.min_age_days,
            force_apps=set(args.force_app),
        )
        print(json.dumps({"promoted": promoted}))
        return 0
    return 2


if __name__ == "__main__":
    sys.exit(main())
