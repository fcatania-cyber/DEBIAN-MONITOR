"""Local and SSH command execution; no GUI dependencies."""
from __future__ import annotations

import json
import re
import shlex
import shutil
import subprocess
from typing import Any

from config import Target

CPU_PATTERNS = ("package id", "tctl", "tdie", "cpu temp", "cpu package", "coretemp")


def execute(target: Target, argv: list[str], timeout: int = 7) -> tuple[int, str]:
    if target.ssh:
        command = ["ssh", "-o", "BatchMode=yes", "-o", "ConnectTimeout=4",
                   "-o", "NumberOfPasswordPrompts=0", target.ssh,
                   shlex.join(argv)]
    else:
        command = argv
    try:
        done = subprocess.run(command, capture_output=True, text=True,
                              timeout=timeout, check=False)
        output = done.stdout.strip()
        if done.returncode != 0:
            output = done.stderr.strip() or output
        return done.returncode, output[:16000]
    except (OSError, subprocess.TimeoutExpired) as error:
        return 255, str(error)


def cpu_temperature(target: Target) -> tuple[float | None, str | None]:
    code, raw = execute(target, ["sensors", "-j"])
    if code != 0:
        return None, raw or "lm-sensors unavailable"
    try:
        doc = json.loads(raw)
        preferred: list[float] = []
        fallback: list[float] = []
        for chip in doc.values():
            if not isinstance(chip, dict):
                continue
            for label, readings in chip.items():
                if not isinstance(readings, dict):
                    continue
                for name, value in readings.items():
                    if re.match(r"temp\d+_input$", name) and isinstance(value, (int, float)):
                        fallback.append(float(value))
                        if any(word in label.lower() for word in CPU_PATTERNS):
                            preferred.append(float(value))
        values = preferred or fallback
        return (max(values), None) if values else (None, "No temperature sensor found")
    except (ValueError, TypeError) as error:
        return None, str(error)


def gpu_temperature(target: Target) -> tuple[float | None, str | None]:
    code, raw = execute(target, [
        "nvidia-smi", "--query-gpu=temperature.gpu", "--format=csv,noheader,nounits"
    ])
    if code != 0:
        return None, raw or "nvidia-smi unavailable"
    try:
        values = [float(line.strip()) for line in raw.splitlines() if line.strip()]
        return (max(values), None) if values else (None, "GPU temperature unavailable")
    except ValueError:
        return None, f"Invalid GPU temperature: {raw[:100]}"


def service_status(target: Target, unit: str) -> tuple[str, str | None]:
    code, raw = execute(target, ["systemctl", "is-active", unit])
    state = raw.strip().splitlines()[0] if raw else "unknown"
    if code == 0 and state == "active":
        return "active", None
    if state in {"inactive", "failed", "activating", "deactivating"}:
        return state, None
    return "unknown", raw or "Service status unavailable"


def service_action(target: Target, unit: str, action: str) -> tuple[bool, str]:
    if action not in {"start", "stop"}:
        return False, "Unsupported action"
    if target.ssh:
        # Remote SSH sessions retain their existing noninteractive authorization.
        code, result = execute(target, ["sudo", "-n", "systemctl", action, unit], timeout=15)
    else:
        pkexec = shutil.which("pkexec")
        systemctl = shutil.which("systemctl")
        if not pkexec or not systemctl:
            return False, "Comando mancante: pkexec o systemctl. Installa pkexec per l’autorizzazione grafica."
        # The desktop Polkit agent owns the password dialog; no password reaches Python.
        code, result = execute(target, [pkexec, "--disable-internal-agent",
                                       systemctl, action, "--", unit], timeout=120)
        if code == 126:
            return False, "Autorizzazione annullata."
        if code == 127:
            return False, result or "Autorizzazione non ottenuta. Verifica l’agente Polkit di Plasma."
    return code == 0, result or ("Command accepted" if code == 0 else "Command failed")


def service_log(target: Target, unit: str) -> tuple[bool, str]:
    code, result = execute(target, [
        "journalctl", "-u", unit, "-n", "100", "--no-pager", "--output=short-iso"
    ], timeout=10)
    return code == 0, result or "(No log entries)"
