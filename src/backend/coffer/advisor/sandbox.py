"""Runs the analyst's Python programs in a Docker container (design D2, D3, D4, D8).

The container has no network, a read-only file system and hard CPU, memory, process and time
limits. Tests fake it by patching `subprocess.run` here, or `run_program` and `status`.
"""

import base64
import hashlib
import json
import subprocess
import threading
import time
import uuid
from dataclasses import dataclass
from pathlib import Path
from typing import Any

SANDBOX_DIR = Path(__file__).resolve().parents[3] / "sandbox"
IMAGE = "stockatoo-sandbox"
OUTER_TIMEOUT_S = 25  # the runner's own alarm fires at 20 s; this one catches a stuck runner
STATUS_TTL_S = 60

DOCKER_DOWN = "Uruchom Dockera"
IMAGE_MISSING = "Zbuduj obraz: `make sandbox-image`"
TIMEOUT = "Przekroczono limit czasu"
OUT_OF_MEMORY = "Przekroczono limit pamięci"
BROKEN = "Piaskownica nie zwróciła wyniku"
MAX_PNG = 1_000_000
MAX_TEXT = 2000
MAX_STDOUT = 1_500_000  # a 1 MB PNG as base64 plus the text
TOO_BIG = "Wynik programu jest za duży"


@dataclass(frozen=True)
class RunResult:
    png: bytes | None
    text: str
    error: str | None  # Polish reason or the end of the traceback


@dataclass(frozen=True)
class Status:
    available: bool
    reason: str | None = None


def image_tag() -> str:
    """Tag of the image: 12 hex of the content of `src/sandbox`, so the API and the build agree."""
    h = hashlib.sha256()
    for f in sorted(
        p for p in SANDBOX_DIR.rglob("*") if p.is_file() and "__pycache__" not in p.parts
    ):
        h.update(f.relative_to(SANDBOX_DIR).as_posix().encode() + b"\0" + f.read_bytes())
    return h.hexdigest()[:12]


def image_ref() -> str:
    return f"{IMAGE}:{image_tag()}"


_status_cache: tuple[float, Status] | None = None


def status() -> Status:
    global _status_cache
    now = time.monotonic()
    if _status_cache and now - _status_cache[0] < STATUS_TTL_S:
        return _status_cache[1]
    try:
        p = subprocess.run(
            ["docker", "image", "inspect", image_ref()], capture_output=True, timeout=2
        )
        if p.returncode == 0:
            found = Status(True)
        else:  # a reachable daemon that fails the inspect simply has no such image
            down = b"daemon" in p.stderr.lower() or b"connect" in p.stderr.lower()
            found = Status(False, DOCKER_DOWN if down else IMAGE_MISSING)
    except (OSError, subprocess.TimeoutExpired):
        found = Status(False, DOCKER_DOWN)
    _status_cache = (now, found)
    return found


def run_program(code: str, data: dict[str, Any]) -> RunResult:
    name = f"stocky-run-{uuid.uuid4()}"
    cmd = [
        "docker", "run", "--rm", "-i", "--name", name,
        "--network", "none", "--read-only", "--tmpfs", "/tmp:size=64m",
        "--memory", "512m", "--memory-swap", "512m", "--cpus", "1", "--pids-limit", "64",
        "--user", "65534:65534", "--cap-drop", "ALL", "--security-opt", "no-new-privileges",
        image_ref(),
    ]  # fmt: skip
    payload = json.dumps({"code": code, "data": data}).encode()
    try:
        proc = subprocess.Popen(
            cmd, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL
        )
    except OSError:
        return RunResult(None, "", DOCKER_DOWN)

    def feed() -> None:
        try:
            assert proc.stdin
            proc.stdin.write(payload)
            proc.stdin.close()
        except OSError:  # the container ended before reading everything
            pass

    # stdout is read in a thread with a hard cap, so a program cannot flood the API process.
    chunks: list[bytes] = []
    reader = threading.Thread(
        target=lambda: chunks.append(proc.stdout.read(MAX_STDOUT + 1)),  # type: ignore[union-attr]
        daemon=True,
    )
    threading.Thread(target=feed, daemon=True).start()
    reader.start()
    reader.join(OUTER_TIMEOUT_S)
    stdout = chunks[0] if chunks else b""
    if reader.is_alive() or len(stdout) > MAX_STDOUT:
        try:
            subprocess.run(["docker", "kill", name], capture_output=True, timeout=10)
        except (subprocess.TimeoutExpired, OSError):
            pass
        proc.kill()
        proc.wait()
        return RunResult(None, "", TIMEOUT if reader.is_alive() else TOO_BIG)
    try:
        returncode = proc.wait(timeout=5)
    except subprocess.TimeoutExpired:
        proc.kill()
        return RunResult(None, "", TIMEOUT)
    try:
        out = json.loads(stdout)
        if not isinstance(out, dict):
            raise ValueError
        error = None if out.get("error") is None else str(out["error"])[:MAX_TEXT]
        text, b64 = str(out.get("text") or "")[:MAX_TEXT], out.get("png_b64")
        if b64 is not None and not isinstance(b64, str):
            raise ValueError
        png = base64.b64decode(b64, validate=True) if b64 else None
    except ValueError:  # includes binascii.Error and bad JSON
        return RunResult(None, "", OUT_OF_MEMORY if returncode == 137 else BROKEN)
    if error == "timeout":
        error = TIMEOUT
    elif error == "memory":
        error = OUT_OF_MEMORY
    if png is not None and len(png) > MAX_PNG:
        return RunResult(None, text, "Wykres jest za duży (limit 1 MB)")
    return RunResult(png, text, error)
