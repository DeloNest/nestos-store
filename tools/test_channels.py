#!/usr/bin/env python3
"""Tests for the store channel state machine."""
from __future__ import annotations

import json
import re
import shutil
import sys
import tempfile
import unittest
from pathlib import Path

import yaml

sys.path.insert(0, str(Path(__file__).resolve().parent))

from channels import promote, publish_testing, record_unverified
from validate_store import ROOT, load_store

DIGEST = "1111111111111111111111111111111111111111111111111111111111111112"


def make_candidate(root: Path, app_id: str, version: str) -> None:
    app_dir = root / "apps" / app_id
    app_file = app_dir / "app.yaml"
    app_text = app_file.read_text(encoding="utf-8")
    app_text = re.sub(r"^version: .*$", f'version: "{version}"', app_text, flags=re.M)
    app_text = re.sub(
        r"^image: .*$",
        f'image: "louislam/uptime-kuma@sha256:{DIGEST}"',
        app_text,
        flags=re.M,
    )
    app_file.write_text(app_text, encoding="utf-8")
    compose_file = app_dir / "compose.yaml"
    compose = compose_file.read_text(encoding="utf-8")
    compose = re.sub(
        r"image: .*",
        f"image: louislam/uptime-kuma:{version}@sha256:{DIGEST}",
        compose,
    )
    compose_file.write_text(compose, encoding="utf-8")


class ChannelLifecycleTest(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = Path(tempfile.mkdtemp(prefix="nestos-channels-test-"))
        self.main = self.tmp / "main"
        self.testing = self.tmp / "testing"
        self.failed = self.tmp / "failed"
        ignore = shutil.ignore_patterns(".git", "__pycache__", "*.pyc")
        shutil.copytree(ROOT, self.main, ignore=ignore)
        shutil.copytree(ROOT, self.testing, ignore=ignore)
        shutil.copytree(ROOT, self.failed, ignore=ignore)
        make_candidate(self.testing, "uptime-kuma", "2.5.15")
        make_candidate(self.failed, "uptime-kuma", "2.5.16")

    def tearDown(self) -> None:
        shutil.rmtree(self.tmp, ignore_errors=True)

    def channels(self) -> dict:
        return json.loads((self.main / "channels.json").read_text(encoding="utf-8"))

    def test_good_candidate_promotes_after_window_and_bad_stays_unverified(self) -> None:
        now = 1_000_000
        self.assertTrue(publish_testing(self.main, self.testing, now))
        ch = self.channels()["apps"]["uptime-kuma"]
        self.assertEqual(ch["stable"], "2.5.14")
        self.assertEqual(ch["testing"][0]["version"], "2.5.15")
        self.assertEqual(ch["testing"][0]["checked_at"], now)
        load_store(self.main)  # strict stable validation still passes

        self.assertEqual(
            promote(
                self.main,
                self.testing,
                now=now + 86400,
                min_age_days=3,
                force_apps=set(),
            ),
            [],
            "candidate must not promote before the 3-day window",
        )
        self.assertEqual(
            promote(
                self.main,
                self.testing,
                now=now + 3 * 86400,
                min_age_days=3,
                force_apps=set(),
            ),
            ["uptime-kuma"],
        )
        ch = self.channels()["apps"]["uptime-kuma"]
        self.assertEqual(ch["stable"], "2.5.15")
        self.assertEqual(ch["testing"], [])
        installed = yaml.safe_load(
            (self.main / "apps/uptime-kuma/app.yaml").read_text(encoding="utf-8")
        )
        self.assertEqual(installed["version"], "2.5.15")
        load_store(self.main)

        self.assertTrue(
            record_unverified(
                self.main,
                self.failed,
                "uptime-kuma",
                "simulated nest-check failure",
                now + 3 * 86400 + 10,
            )
        )
        ch = self.channels()["apps"]["uptime-kuma"]
        self.assertEqual(ch["stable"], "2.5.15")
        self.assertEqual([e["version"] for e in ch["unverified"]], ["2.5.16"])
        self.assertEqual(ch["unverified"][0]["reason"], "simulated nest-check failure")
        load_store(self.main)

    def test_forced_promotion_ignores_window(self) -> None:
        now = 2_000_000
        publish_testing(self.main, self.testing, now)
        self.assertEqual(
            promote(
                self.main,
                self.testing,
                now=now + 1,
                min_age_days=3,
                force_apps={"uptime-kuma"},
            ),
            ["uptime-kuma"],
        )
        self.assertEqual(self.channels()["apps"]["uptime-kuma"]["stable"], "2.5.15")


if __name__ == "__main__":
    unittest.main(verbosity=2)
