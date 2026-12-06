"""Configuration loader; no external dependencies."""
from __future__ import annotations

import os
import tomllib
from dataclasses import dataclass
from pathlib import Path
from typing import Any


@dataclass(frozen=True)
class Target:
    name: str
    ssh: str | None


@dataclass(frozen=True)
class Service:
    name: str
    unit: str
    target: str


@dataclass(frozen=True)
class MonitorConfig:
    profile: str
    targets: dict[str, Target]
    sensors: dict[str, Any]
    services: tuple[Service, ...]
    interval_seconds: int


def load_config(env_path: str, toml_path: str) -> MonitorConfig:
    env: dict[str, str] = {}
    path = Path(env_path)
    if path.is_file():
        for raw in path.read_text(encoding="utf-8").splitlines():
            line = raw.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            key, value = line.split("=", 1)
            env[key.strip()] = value.strip().strip("'\"")
    profile = env.get("MONITOR_PROFILE") or os.environ.get("MONITOR_PROFILE", "MINT")
    with open(toml_path, "rb") as stream:
        document = tomllib.load(stream)
    profiles = document.get("machines", {})
    if profile not in profiles:
        raise ValueError(f"Unknown machine profile: {profile}")
    settings = profiles[profile]
    targets = {"local": Target("local", None)}
    for name, item in settings.get("targets", {}).items():
        ssh = item.get("ssh")
        if not isinstance(ssh, str) or not ssh.strip():
            raise ValueError(f"Missing SSH host for target {name}")
        targets[name] = Target(name, ssh.strip())
    services: list[Service] = []
    for entry in settings.get("services", []):
        unit = entry["unit"]
        target = entry.get("target", "local")
        if target not in targets:
            raise ValueError(f"Unknown target {target} for service {unit}")
        if not unit or any(c.isspace() for c in unit) or not unit.endswith(".service"):
            raise ValueError(f"Invalid systemd service unit: {unit!r}")
        services.append(Service(entry.get("name", unit), unit, target))
    sensors = settings.get("sensors", {})
    for target in sensors:
        if target not in targets:
            raise ValueError(f"Unknown sensor target: {target}")
    interval = max(3, int(settings.get("interval_seconds", 8)))
    return MonitorConfig(profile, targets, sensors, tuple(services), interval)
