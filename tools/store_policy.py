#!/usr/bin/env python3
"""Store-side mirror of the NestOS Compose policy gate.

This is intentionally a *pre-flight* mirror used by `nest-check` in the public
store repository, where the private NestOS policy crate is not available. The
authoritative engine remains `crates/nestos-policy`; `nest-check` can also be
pointed at a real NestOS policy-check binary with `--policy-check-cmd`.

The rules here cover the store-relevant subset: top-level/service allowlists,
privileged capabilities, host devices, bind mounts, named volumes, port specs,
and digest pinning.
"""
from __future__ import annotations

import re
from typing import Any

import yaml

TOP_LEVEL_ALLOWED = {"name", "services", "volumes", "networks"}
TOP_LEVEL_FORBIDDEN = {"include", "configs", "secrets"}
SERVICE_ALLOWED = {
    "image", "container_name", "restart", "ports", "expose", "volumes",
    "environment", "networks", "network_mode", "depends_on", "healthcheck",
    "command", "entrypoint", "working_dir", "user", "labels", "devices",
    "deploy", "logging", "stop_grace_period", "stop_signal", "read_only",
    "tmpfs", "shm_size", "hostname", "domainname", "dns", "extra_hosts",
    "init", "tty", "stdin_open", "mem_limit", "cpus", "oom_score_adj",
}
SERVICE_FORBIDDEN = {
    "privileged", "cap_add", "security_opt", "provider", "env_file",
    "extends", "build", "configs", "secrets", "volumes_from", "uts",
    "userns_mode", "cgroup", "cgroup_parent", "device_cgroup_rules",
    "sysctls", "runtime", "storage_opt", "blkio_config", "credential_spec",
    "isolation", "links", "external_links", "pid", "ipc",
}
LONG_VOLUME_ALLOWED = {
    "type", "source", "target", "read_only", "volume", "bind", "tmpfs",
    "consistency",
}
LONG_PORT_ALLOWED = {"target", "published", "host_ip", "protocol", "mode"}
DIGEST_RE = re.compile(r"@sha256:[0-9a-f]{64}$")
SOCKET_NAMES = {"docker.sock", "podman.sock", "containerd.sock", "crio.sock"}
FORBIDDEN_SYSTEM_ROOTS = (
    "/etc", "/proc", "/sys", "/root", "/boot", "/dev", "/var/run", "/run",
)


def _interpolate(value: Any, env: dict[str, str]) -> Any:
    if isinstance(value, str):
        def repl(match: re.Match[str]) -> str:
            name = match.group(1) or match.group(2)
            if name not in env:
                raise ValueError(f"unresolved environment variable '{name}'")
            return env[name]
        return re.sub(r"\$\{([A-Za-z_][A-Za-z0-9_]*)\}|\$([A-Za-z_][A-Za-z0-9_]*)", repl, value)
    if isinstance(value, list):
        return [_interpolate(v, env) for v in value]
    if isinstance(value, dict):
        return {k: _interpolate(v, env) for k, v in value.items()}
    return value


def _host_path(raw: str) -> str:
    if not raw.startswith("/"):
        raise ValueError(f"relative host path is forbidden: '{raw}'")
    parts = []
    for part in raw.split("/"):
        if part in ("", "."):
            continue
        if part == "..":
            if parts:
                parts.pop()
            continue
        parts.append(part)
    return "/" + "/".join(parts)


def evaluate(
    compose: dict[str, Any],
    *,
    app_id: str,
    declared_devices: list[str] | None = None,
    app_data_root: str = "/srv/nestos/apps",
    user_data_root: str = "/srv/nestos/users",
    env: dict[str, str] | None = None,
    require_image_digest: bool = True,
) -> dict[str, Any]:
    violations: list[dict[str, str]] = []
    permissions: list[dict[str, str]] = []
    declared = set(declared_devices or [])
    app_root = f"{app_data_root.rstrip('/')}/{app_id}"
    user_root = user_data_root.rstrip("/")

    def deny(code: str, message: str, service: str | None = None, field: str = "") -> None:
        violations.append({
            "service": service or "",
            "field": field,
            "code": code,
            "message": message,
        })

    if not isinstance(compose, dict):
        deny("invalid_value", "compose document root must be a mapping")
        return {"decision": "denied", "permissions": [], "violations": violations}

    base_env = {"APP_DATA": app_root}
    if env:
        base_env.update(env)
    try:
        doc = _interpolate(compose, base_env)
    except ValueError as exc:
        deny("interpolation_error", str(exc))
        return {"decision": "denied", "permissions": [], "violations": violations}

    for key in doc:
        if key in TOP_LEVEL_FORBIDDEN:
            deny("external_file" if key == "include" else "forbidden_key", f"top-level '{key}' is forbidden", field=key)
        elif key not in TOP_LEVEL_ALLOWED:
            deny("unknown_key", f"unknown top-level key '{key}'", field=key)

    declared_volumes: set[str] = set()
    volumes = doc.get("volumes") or {}
    if isinstance(volumes, dict):
        for name, spec in volumes.items():
            declared_volumes.add(str(name))
            if isinstance(spec, dict) and "driver_opts" in spec:
                deny("driver_opts_bind", f"volume '{name}' must not use driver_opts bind mounts", field=f"volumes.{name}")
    elif volumes not in ({}, None):
        deny("invalid_value", "'volumes' must be a mapping or null", field="volumes")

    networks = doc.get("networks")
    if networks is not None and not isinstance(networks, dict):
        deny("invalid_value", "'networks' must be a mapping", field="networks")

    services = doc.get("services")
    if not isinstance(services, dict) or not services:
        deny("invalid_value", "compose document must define services", field="services")
        return {"decision": "denied", "permissions": [], "violations": violations}

    for svc_name, svc in services.items():
        if not isinstance(svc, dict):
            deny("invalid_value", f"service '{svc_name}' must be a mapping", service=svc_name)
            continue

        for key in svc:
            if key in SERVICE_FORBIDDEN:
                deny("privileged" if key == "privileged" else "forbidden_key",
                     f"service '{svc_name}': '{key}' is forbidden", service=svc_name, field=key)
            elif key not in SERVICE_ALLOWED:
                deny("unknown_key", f"service '{svc_name}': unknown key '{key}'", service=svc_name, field=key)

        mode = svc.get("network_mode")
        if mode is not None:
            if mode == "host":
                permissions.append({"service": svc_name, "level": "requires_owner_approval",
                                    "kind": "host_network", "detail": "network_mode: host"})
            elif mode not in ("bridge", "none"):
                deny("forbidden_network_mode", f"service '{svc_name}': unsupported network_mode '{mode}'",
                     service=svc_name, field="network_mode")

        image = svc.get("image")
        if not isinstance(image, str) or not image:
            deny("invalid_value", f"service '{svc_name}': image is required", service=svc_name, field="image")
        elif require_image_digest and not DIGEST_RE.search(image):
            deny("missing_image_digest", f"service '{svc_name}': image must be pinned with @sha256:<64 hex>",
                 service=svc_name, field="image")

        for spec in svc.get("devices") or []:
            host = str(spec).split(":", 1)[0]
            system = host == "/dev" or any(host.startswith(root + "/") for root in FORBIDDEN_SYSTEM_ROOTS if root != "/dev")
            if system:
                deny("forbidden_host_path", f"service '{svc_name}': device path '{host}' is forbidden",
                     service=svc_name, field="devices")
            elif not host.startswith("/dev/dri"):
                deny("device_access", f"service '{svc_name}': device '{host}' is not allowed",
                     service=svc_name, field="devices")
            elif declared and host not in declared:
                deny("device_access", f"service '{svc_name}': device '{host}' is not declared in app.yaml",
                     service=svc_name, field="devices")
            else:
                permissions.append({"service": svc_name, "level": "requires_approval",
                                    "kind": "device_access", "detail": spec})

        for spec in svc.get("volumes") or []:
            if isinstance(spec, str):
                source, target = _split_volume(spec)
                if source in ("", "tmpfs"):
                    continue
                _check_volume(source, target, svc_name, app_root, user_root, declared_volumes, deny, permissions)
            elif isinstance(spec, dict):
                if not set(spec) <= LONG_VOLUME_ALLOWED:
                    deny("unknown_key", f"service '{svc_name}': unsupported long volume key", service=svc_name, field="volumes")
                    continue
                if spec.get("type") in ("bind", "volume"):
                    _check_volume(str(spec.get("source", "")), str(spec.get("target", "")),
                                  svc_name, app_root, user_root, declared_volumes, deny, permissions)
            else:
                deny("invalid_value", f"service '{svc_name}': invalid volume entry", service=svc_name, field="volumes")

        for spec in svc.get("ports") or []:
            if isinstance(spec, dict) and not set(spec) <= LONG_PORT_ALLOWED:
                deny("unknown_key", f"service '{svc_name}': unsupported long port key", service=svc_name, field="ports")
            elif not isinstance(spec, (str, int, dict)):
                deny("invalid_value", f"service '{svc_name}': invalid port entry", service=svc_name, field="ports")

    if any(v["code"] in ("privileged", "cap_add", "security_opt", "forbidden_key",
                         "missing_image_digest", "forbidden_host_path", "forbidden_network_mode",
                         "relative_path", "device_access", "external_file")
           for v in violations):
        decision = "denied"
    elif any(p["level"] == "requires_owner_approval" for p in permissions):
        decision = "requires_owner_approval"
    elif permissions:
        decision = "requires_approval"
    else:
        decision = "allowed"
    return {"decision": decision, "permissions": permissions, "violations": violations}


def _split_volume(spec: str) -> tuple[str, str]:
    parts = spec.split(":")
    if len(parts) == 1:
        return "", parts[0]
    return parts[0], parts[1]


def _check_volume(
    source: str,
    target: str,
    svc_name: str,
    app_root: str,
    user_root: str,
    declared_volumes: set[str],
    deny,
    permissions: list[dict[str, str]],
) -> None:
    if not source:
        return
    if source in declared_volumes:
        return
    if source.startswith("/"):
        try:
            path = _host_path(source)
        except ValueError as exc:
            deny("relative_path", f"service '{svc_name}': {exc}", service=svc_name, field="volumes")
            return
        if path.rstrip("/") == app_root.rstrip("/") or path.startswith(app_root.rstrip("/") + "/"):
            permissions.append({"service": svc_name, "level": "allowed",
                                "kind": "app_data_volume", "detail": f"{path}:{target}"})
            return
        if path.rstrip("/") == user_root.rstrip("/") or path.startswith(user_root.rstrip("/") + "/"):
            permissions.append({"service": svc_name, "level": "requires_approval",
                                "kind": "user_directory_mount", "detail": f"{path}:{target}"})
            return
        if path.startswith("/dev/dri"):
            permissions.append({"service": svc_name, "level": "requires_approval",
                                "kind": "device_access", "detail": f"{path}:{target}"})
            return
        if path.endswith(tuple("/" + name for name in SOCKET_NAMES)):
            deny("forbidden_host_path", f"service '{svc_name}': container socket path '{path}' is forbidden",
                 service=svc_name, field="volumes")
            return
        deny("forbidden_host_path", f"service '{svc_name}': host path '{path}' is forbidden",
             service=svc_name, field="volumes")
    else:
        deny("forbidden_host_path", f"service '{svc_name}': relative or undeclared volume '{source}'",
             service=svc_name, field="volumes")
