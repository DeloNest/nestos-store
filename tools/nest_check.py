#!/usr/bin/env python3
"""NestOS store `nest-check`: policy, clean install, upgrade, stability, tests, Grype.

Run from the nestos-store repository root:

    python3 tools/nest_check.py --app uptime-kuma --report report.json

The policy step uses the real NestOS policy engine when `--policy-check-cmd` or
`NESTOS_POLICY_CHECK_BIN` points at `nestos-policy-check`. Otherwise it falls
back to the store-side mirror in `tools/store_policy.py` and records that
source in the report.
"""
from __future__ import annotations

import argparse
import json
import os
import shlex
import shutil
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request
import uuid
from pathlib import Path

import yaml

from store_policy import evaluate as evaluate_policy_mirror
from validate_store import ROOT, fail, load_store, validate_app

DEFAULT_STABILITY_SECONDS = 30


def run(cmd: list[str], *, env: dict[str, str] | None = None, timeout: int = 600) -> subprocess.CompletedProcess:
    return subprocess.run(
        cmd,
        env=env,
        timeout=timeout,
        text=True,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
    )


def docker_out(args: list[str]) -> str:
    proc = run(["docker", *args], timeout=120)
    if proc.returncode != 0:
        raise RuntimeError(f"docker {' '.join(args)} failed: {proc.stdout.strip()}")
    return proc.stdout


def project_containers(project: str) -> list[str]:
    out = docker_out([
        "ps", "-aq", "--filter", f"label=com.docker.compose.project={project}",
    ])
    return [line.strip() for line in out.splitlines() if line.strip()]


def container_states(ids: list[str]) -> list[dict]:
    if not ids:
        return []
    out = docker_out([
        "inspect", "--format",
        "{{.State.Status}}|{{if .State.Health}}{{.State.Health.Status}}{{end}}|{{.RestartCount}}",
        *ids,
    ])
    states = []
    for line in out.splitlines():
        parts = line.strip().split("|")
        if len(parts) != 3:
            continue
        states.append({
            "status": parts[0],
            "health": parts[1],
            "restarts": int(parts[2] or 0),
        })
    return states


def http_ok(url: str, timeout: float = 5.0) -> bool:
    try:
        with urllib.request.urlopen(url, timeout=timeout) as response:
            return 200 <= response.status < 400
    except urllib.error.HTTPError as exc:
        return 200 <= exc.code < 400
    except Exception:
        return False


def wait_healthy(project: str, health_url: str | None, timeout: int) -> None:
    deadline = time.time() + timeout
    last = "no containers"
    while time.time() < deadline:
        ids = project_containers(project)
        states = container_states(ids)
        last = f"containers={states}"
        if states and all(s["status"] == "running" for s in states):
            if all(s["health"] in ("", "healthy") for s in states):
                if health_url is None or http_ok(health_url):
                    return
                last = f"HTTP endpoint not ready: {health_url}"
            else:
                last = f"container health not ready: {states}"
        time.sleep(3)
    raise RuntimeError(f"health check timed out: {last}")


def compose_env(app_id: str, data_dir: Path, extra_env: dict[str, str]) -> dict[str, str]:
    env = dict(os.environ)
    env["APP_DATA"] = str(data_dir)
    env.update(extra_env)
    return env


def load_extra_env(app_dir: Path) -> dict[str, str]:
    env_file = app_dir / "test" / "env"
    out: dict[str, str] = {}
    if env_file.is_file():
        for line in env_file.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            key, value = line.split("=", 1)
            out[key.strip()] = value.strip()
    return out


def compose_up(project: str, compose: Path, env: dict[str, str]) -> None:
    proc = run(["docker", "compose", "-p", project, "-f", str(compose), "up", "-d", "--remove-orphans"],
               env=env, timeout=900)
    if proc.returncode != 0:
        raise RuntimeError(f"compose up failed: {proc.stdout.strip()[-1500:]}")


def compose_down(project: str, compose: Path, env: dict[str, str]) -> None:
    subprocess.run(
        ["docker", "compose", "-p", project, "-f", str(compose), "down", "-v", "--remove-orphans"],
        env=env, text=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=300,
    )


def run_app_test(app_dir: Path, base_url: str, data_dir: Path, project: str, app: dict) -> None:
    script = app_dir / "test.sh"
    if not script.is_file():
        return
    env = dict(os.environ)
    env.update({
        "BASE_URL": base_url,
        "DATA_DIR": str(data_dir),
        "PROJECT": project,
        "APP_ID": app["id"],
        "APP_VERSION": app["version"],
    })
    proc = run(["bash", str(script)], env=env, timeout=300)
    if proc.returncode != 0:
        raise RuntimeError(f"app test failed: {proc.stdout.strip()[-1500:]}")


def check_docker(
    app_id: str,
    app: dict,
    app_dir: Path,
    compose: Path,
    *,
    previous_compose: Path | None,
    timeout: int,
    stability_seconds: int,
    report: dict,
) -> None:
    extra_env = load_extra_env(app_dir)
    port = app.get("port")
    health_path = app.get("healthcheck_path") or "/"
    base_url = f"http://127.0.0.1:{port}" if port else ""
    health_url = f"{base_url}{health_path}" if port else None
    data_root = Path(tempfile.mkdtemp(prefix=f"nest-check-{app_id}-"))

    try:
        # Clean install on an empty data directory.
        clean_dir = data_root / "clean"
        clean_dir.mkdir(parents=True)
        proj = f"nestcheck-{app_id}-{uuid.uuid4().hex[:8]}"
        env = compose_env(app_id, clean_dir, extra_env)
        proc = run(["docker", "compose", "-p", proj, "-f", str(compose), "pull"], env=env, timeout=900)
        if proc.returncode != 0:
            raise RuntimeError(f"image pull failed: {proc.stdout.strip()[-1500:]}")
        compose_up(proj, compose, env)
        wait_healthy(proj, health_url, timeout)
        run_app_test(app_dir, base_url, clean_dir, proj, app)
        report["checks"]["clean_install"] = {"ok": True, "project": proj}
        compose_down(proj, compose, env)

        # Upgrade from the previous stable Compose, if supplied.
        if previous_compose:
            upgrade_dir = data_root / "upgrade"
            upgrade_dir.mkdir(parents=True)
            proj = f"nestcheck-{app_id}-upgrade-{uuid.uuid4().hex[:8]}"
            env = compose_env(app_id, upgrade_dir, extra_env)
            compose_up(proj, previous_compose, env)
            wait_healthy(proj, health_url, timeout)
            marker = upgrade_dir / ".nest-check-upgrade-marker"
            marker.write_text(f"{app_id}:{app['version']}", encoding="utf-8")
            compose_up(proj, compose, env)
            wait_healthy(proj, health_url, timeout)
            if not marker.is_file() or marker.read_text(encoding="utf-8") != f"{app_id}:{app['version']}":
                raise RuntimeError("upgrade lost test data in the app data directory")
            run_app_test(app_dir, base_url, upgrade_dir, proj, app)
            report["checks"]["upgrade"] = {"ok": True, "project": proj, "data_preserved": True}
            compose_down(proj, compose, env)
        else:
            report["checks"]["upgrade"] = {"ok": True, "skipped": True, "reason": "no previous compose provided"}

        # Stability: run clean install for a period with no restarts/health flaps.
        stable_dir = data_root / "stable"
        stable_dir.mkdir(parents=True)
        proj = f"nestcheck-{app_id}-stable-{uuid.uuid4().hex[:8]}"
        env = compose_env(app_id, stable_dir, extra_env)
        compose_up(proj, compose, env)
        wait_healthy(proj, health_url, timeout)
        before = container_states(project_containers(proj))
        time.sleep(stability_seconds)
        after = container_states(project_containers(proj))
        if not after or any(s["status"] != "running" for s in after):
            raise RuntimeError(f"container not running after stability window: {after}")
        if any(s["health"] not in ("", "healthy") for s in after):
            raise RuntimeError(f"container became unhealthy during stability window: {after}")
        restarts_before = sum(s["restarts"] for s in before)
        restarts_after = sum(s["restarts"] for s in after)
        if restarts_after > restarts_before:
            raise RuntimeError(f"container restarted {restarts_after - restarts_before} time(s) during stability window")
        if health_url and not http_ok(health_url):
            raise RuntimeError("published port stopped responding after stability window")
        report["checks"]["stability"] = {
            "ok": True,
            "seconds": stability_seconds,
            "restarts": restarts_after,
        }
        compose_down(proj, compose, env)
    finally:
        shutil.rmtree(data_root, ignore_errors=True)


def check_grype(
    images: list[str],
    *,
    previous_images: list[str],
    report: dict,
    require_grype: bool,
) -> None:
    if shutil.which("grype") is None:
        report["checks"]["grype"] = {"ok": not require_grype, "skipped": True}
        if require_grype:
            raise RuntimeError("grype is required but not installed")
        return

    def critical(image: str) -> set[str]:
        proc = run(["grype", image, "-o", "json", "--fail-on", "never"], timeout=900)
        if proc.returncode != 0:
            raise RuntimeError(f"grype failed for {image}: {proc.stdout[-1000:]}")
        data = json.loads(proc.stdout)
        matches = data.get("matches", [])
        out = set()
        for match in matches:
            vuln = match.get("vulnerability", {})
            if str(vuln.get("severity", "")).lower() == "critical":
                out.add(str(vuln.get("id", "")))
        return out

    current_criticals: set[str] = set()
    for image in images:
        current_criticals |= critical(image)
    baseline: set[str] = set()
    for prev in previous_images:
        baseline |= critical(prev)
    new_criticals = current_criticals - baseline if previous_images else current_criticals
    fixed = baseline - current_criticals if previous_images else set()
    if new_criticals:
        raise RuntimeError(f"new critical vulnerabilities: {', '.join(sorted(new_criticals))}")
    report["security_fix"] = bool(fixed)
    report["checks"]["grype"] = {
        "ok": True,
        "new_critical": 0,
        "critical_fixed": sorted(fixed),
    }


def check_policy(
    app_id: str,
    app: dict,
    compose: Path,
    report: dict,
    policy_cmd: str | None,
) -> None:
    if policy_cmd:
        cmd = shlex.split(policy_cmd) + [
            "--app-id", app_id,
            "--compose", str(compose),
            "--require-image-digest",
        ]
        proc = run(cmd, timeout=120)
        if proc.returncode != 0:
            raise RuntimeError(f"policy checker failed: {proc.stdout.strip()[-1000:]}")
        try:
            result = json.loads(proc.stdout)
        except json.JSONDecodeError as exc:
            raise RuntimeError(f"policy checker returned invalid JSON: {exc}") from exc
        source = "nestos-policy"
    else:
        result = evaluate_policy_mirror(
            yaml.safe_load(compose.read_text(encoding="utf-8")),
            app_id=app_id,
            declared_devices=[d["path"] for d in app.get("devices", [])],
        )
        source = "store-mirror"
    decision = result.get("decision")
    if decision == "denied":
        raise RuntimeError("policy denied: " + "; ".join(v["message"] for v in result.get("violations", [])))
    if decision == "requires_owner_approval":
        raise RuntimeError("policy requires Owner approval (host network)" )
    for perm in result.get("permissions", []):
        if perm.get("kind") in ("host_network", "user_directory_mount"):
            raise RuntimeError(f"app requests new permission requiring approval: {perm['kind']}: {perm['detail']}")
    report["checks"]["policy"] = {"ok": True, "source": source, "decision": decision}


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--root", type=Path, default=ROOT)
    parser.add_argument("--app", required=True)
    parser.add_argument("--report", type=Path)
    parser.add_argument("--policy-check-cmd", default=os.environ.get("NESTOS_POLICY_CHECK_BIN"))
    parser.add_argument("--previous-compose", type=Path)
    parser.add_argument("--timeout", type=int, default=300)
    parser.add_argument("--stability-seconds", type=int, default=DEFAULT_STABILITY_SECONDS)
    parser.add_argument("--skip-docker", action="store_true")
    parser.add_argument("--skip-grype", action="store_true")
    parser.add_argument("--require-grype", action="store_true")
    parser.add_argument("--allow-candidate", action="store_true")
    args = parser.parse_args()

    started = int(time.time())
    report: dict = {
        "app": args.app,
        "version": None,
        "passed": False,
        "decision": "unverified",
        "reason": None,
        "security_fix": False,
        "checks": {},
        "started_at": started,
        "finished_at": None,
    }
    app_dir = args.root / "apps" / args.app
    try:
        validated, _channels = load_store(args.root, allow_candidate=args.allow_candidate)
        item = next((v for v in validated if v["id"] == args.app), None)
        if item is None:
            fail(f"unknown app '{args.app}'")
        app = item["app"]
        report["version"] = app["version"]
        if not (app_dir / "test.sh").is_file():
            fail(f"{args.app}: missing app-specific test apps/{args.app}/test.sh")
        report["checks"]["structure"] = {"ok": True}
        compose = app_dir / "compose.yaml"
        check_policy(args.app, app, compose, report, args.policy_check_cmd)

        if args.skip_docker:
            report["checks"]["docker"] = {"ok": True, "skipped": True}
        else:
            check_docker(
                args.app,
                app,
                app_dir,
                compose,
                previous_compose=args.previous_compose,
                timeout=args.timeout,
                stability_seconds=args.stability_seconds,
                report=report,
            )

        if args.skip_grype:
            report["checks"]["grype"] = {"ok": True, "skipped": True}
        else:
            previous_images: list[str] = []
            if args.previous_compose:
                prev = yaml.safe_load(args.previous_compose.read_text(encoding="utf-8"))
                for svc in (prev.get("services") or {}).values():
                    if isinstance(svc, dict) and svc.get("image"):
                        previous_images.append(svc["image"])
            check_grype(
                [app["image"]],
                previous_images=previous_images,
                report=report,
                require_grype=args.require_grype,
            )
        report["passed"] = True
        report["decision"] = "testing"
    except Exception as exc:  # noqa: BLE001
        report["passed"] = False
        report["decision"] = "unverified"
        report["reason"] = str(exc)
    finally:
        report["finished_at"] = int(time.time())
        text = json.dumps(report, ensure_ascii=False, indent=2)
        if args.report:
            args.report.write_text(text + "\n", encoding="utf-8")
        print(text)
    return 0 if report["passed"] else 1


if __name__ == "__main__":
    sys.exit(main())
