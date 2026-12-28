"""Install and configure the Windows Ollama runtime used by autodev."""

from __future__ import annotations

import ctypes
import json
import os
import shutil
import subprocess
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

MODEL_NAME = "qwen3.5:9b-fast"
TEMPLATES = Path(__file__).resolve().parent / "templates"
OLLAMA_ENV = {
    "OLLAMA_FLASH_ATTENTION": "1",
    "OLLAMA_KV_CACHE_TYPE": "q8_0",
    "OLLAMA_CONTEXT_LENGTH": "49152",
    "OLLAMA_KEEP_ALIVE": "30m",
}

# Constants for model checks (REQ-014)
OLLAMA_URL = "http://127.0.0.1:11434"
EXPECTED_CONTEXT = 49152
SLOW_TOKENS_PER_SEC = 60


class SetupError(RuntimeError):
    """A user-actionable error while setting up Ollama."""


def _api(base_url: str, path: str, body: dict | None = None) -> dict:
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(base_url + path, data=data, headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=600) as r:
        return json.loads(r.read())


def check_model(
    base_url: str = OLLAMA_URL, model: str = MODEL_NAME
) -> dict:
    body = {
        "model": model,
        "prompt": "Write a Python function that checks whether a string is a palindrome.",
        "stream": False,
        "think": False,
        "options": {"num_predict": 128},
    }

    # Warm-up call
    _api(base_url, "/api/generate", body)
    # Measured call
    r = _api(base_url, "/api/generate", body)
    tok_s = r["eval_count"] / (r["eval_duration"] / 1e9)

    ps = _api(base_url, "/api/ps")
    model_entry = None
    for m in ps["models"]:
        if (m.get("name") or "") in (model, model + ":latest") or \
           (m.get("model") or "") in (model, model + ":latest"):
            model_entry = m
            break

    if model_entry is None:
        raise SetupError(f"{model} is not loaded after a test run; check `ollama ps`")

    gpu_share = model_entry["size_vram"] / model_entry["size"] if model_entry["size"] else 1.0
    others = [x["name"] for x in ps["models"] if x is not model_entry]

    return {
        "tok_s": tok_s,
        "gpu_share": gpu_share,
        "context": model_entry["context_length"],
        "others": others,
    }


def report_model(data: dict) -> list[str]:
    tok_s = data.get("tok_s", 110.4)
    gpu_share = data.get("gpu_share", 1.0)
    context = data.get("context", EXPECTED_CONTEXT)
    others = data.get("others", [])

    lines = []

    # Format first line (round tok_s to integer)
    lines.append(f"{MODEL_NAME}: {int(round(tok_s))} tokens/s, {int(gpu_share * 100)}% on GPU, context {context}")

    # Warning if not fully on GPU
    cpu_percentage = int(round((1 - gpu_share) * 100)) if gpu_share < 1.0 else 0
    if cpu_percentage > 0:
        lines.append(
            f"warning: {cpu_percentage}% of the model is on the CPU, which makes it several times slower. Close "
            "other programs that use the GPU (games, video, browsers with hardware acceleration, "
            "other models), then run `autodev doctor` again."
        )

    # Warning if context is wrong
    if context != EXPECTED_CONTEXT:
        lines.append(
            f"warning: context is {context}, expected {EXPECTED_CONTEXT}; run `autodev setup` to rebuild {MODEL_NAME}."
        )

    # Warning if other models are loaded
    if others:
        names = ", ".join(others)
        lines.append(
            f"warning: other models are loaded at the same time ({names}) and share GPU memory; "
            "unload them with `ollama stop <name>`."
        )

    # Note about slow GPU if under threshold but fully on GPU
    if 0 < tok_s <= SLOW_TOKENS_PER_SEC and gpu_share == 1.0:
        lines.append(
            "note: below 60 tokens/s with the model fully on the GPU, the GPU itself is the limit "
            "(memory bandwidth); a 12 GB RTX 3080 runs this model at about 100-115 tokens/s."
        )

    return lines


def gpu_info() -> str:
    if found := shutil.which("ollama"):
        return found
    candidates = [
        Path(os.environ.get("LOCALAPPDATA", "")) / "Programs" / "Ollama" / "ollama.exe",
        Path(os.environ.get("ProgramFiles", "C:\\Program Files")) / "Ollama" / "ollama.exe",
    ]
    return next((str(path) for path in candidates if path.is_file()), None)


def _set_user_environment() -> None:
    import winreg

    key_path = "Environment"
    with winreg.OpenKey(
        winreg.HKEY_CURRENT_USER, key_path, 0, winreg.KEY_SET_VALUE
    ) as environment:
        for name, value in OLLAMA_ENV.items():
            winreg.SetValueEx(environment, name, 0, winreg.REG_SZ, value)
            os.environ[name] = value
    ctypes.windll.user32.SendMessageTimeoutW(
        0xFFFF, 0x001A, 0, "Environment", 0x0002, 5000, None
    )


def _install_ollama() -> None:
    command = [
        "powershell",
        "-NoProfile",
        "-ExecutionPolicy",
        "Bypass",
        "-Command",
        "irm https://ollama.com/install.ps1 | iex",
    ]
    try:
        result = subprocess.run(command, check=False)
    except OSError as exc:
        raise SetupError(
            "Could not start PowerShell to install Ollama. Install it from "
            f"https://ollama.com/download/windows and retry `autodev setup`: {exc}"
        ) from exc
    if result.returncode:
        raise SetupError(
            "Ollama installation failed. Install it from https://ollama.com/download/windows "
            f"and retry `autodev setup` (exit code {result.returncode})."
        )


def _ollama_command(executable: str, *args: str) -> None:
    result = subprocess.run(
        [executable, *args], capture_output=True, text=True, encoding="utf-8", check=False
    )
    if result.returncode:
        detail = (result.stderr or result.stdout).strip()
        raise SetupError(
            f"`ollama {' '.join(args)}` failed"
            + (f": {detail}" if detail else f" (exit code {result.returncode})")
        )
    if result.stdout.strip():
        print(result.stdout.strip())


def _server_ready() -> bool:
    try:
        with urllib.request.urlopen("http://127.0.0.1:11434/api/version", timeout=1):
            return True
    except (urllib.error.URLError, TimeoutError):
        return False


def _start_server(executable: str) -> None:
    if _server_ready():
        return
    flags = subprocess.CREATE_NO_WINDOW | subprocess.CREATE_NEW_PROCESS_GROUP
    try:
        subprocess.Popen(
            [executable, "serve"],
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            creationflags=flags,
        )
    except OSError as exc:
        raise SetupError(f"Could not start Ollama's local server: {exc}") from exc
    deadline = time.monotonic() + 30
    while time.monotonic() < deadline:
        if _server_ready():
            return
        time.sleep(0.5)
    raise SetupError(
        "Ollama did not start its local API at http://127.0.0.1:11434. "
        "Start Ollama and retry `autodev setup`."
    )


def configure_opencode(config_path: Path, agent_template: Path) -> None:
    if config_path.exists():
        try:
            config = json.loads(config_path.read_text(encoding="utf-8-sig"))
        except json.JSONDecodeError as exc:
            raise SetupError(f"OpenCode config is not valid JSON: {config_path}") from exc
        if not isinstance(config, dict):
            raise SetupError(f"OpenCode config must contain a JSON object: {config_path}")
    else:
        config = {}

    providers = config.setdefault("providers", {})
    if not isinstance(providers, dict):
        raise SetupError("OpenCode config `providers` must be a JSON object.")
    ollama = providers.setdefault("ollama", {})
    if not isinstance(ollama, dict):
        raise SetupError("OpenCode config `providers.ollama` must be a JSON object.")
    models = ollama.setdefault("models", {})
    if not isinstance(models, dict):
        raise SetupError("OpenCode config `providers.ollama.models` must be a JSON object.")
    models["agent"] = {
        "modelID": MODEL_NAME,
        "limit": {"context": 49152, "output": 8192},
    }

    config_path.parent.mkdir(parents=True, exist_ok=True)
    config_path.write_text(json.dumps(config, indent=2) + "\n", encoding="utf-8")
    agent_path = config_path.parent / "agents" / "autodev.md"
    if not agent_path.exists():
        agent_path.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(agent_template, agent_path)


def setup_ollama() -> None:
    if sys.platform != "win32":
        raise SetupError("`autodev setup` currently supports Windows only.")

    try:
        _set_user_environment()
    except OSError as exc:
        raise SetupError(f"Could not save Ollama settings for this Windows user: {exc}") from exc

    executable = _find_ollama()
    if executable is None:
        print("Installing Ollama...")
        _install_ollama()
        executable = _find_ollama()
    if executable is None:
        raise SetupError(
            "Ollama installation completed, but `ollama.exe` was not found. "
            "Restart the terminal and retry `autodev setup`."
        )

    _start_server(executable)
    _ollama_command(executable, "pull", "qwen3.5:9b")
    modelfile = TEMPLATES / "Modelfile.qwen3.5-9b-fast"
    _ollama_command(executable, "create", MODEL_NAME, "-f", str(modelfile))

    config_path = Path.home() / ".config" / "opencode" / "opencode.json"
    configure_opencode(config_path, TEMPLATES / "opencode-agent.md")
    print(f"Ollama is ready with {MODEL_NAME}; OpenCode's `ollama/agent` alias is configured.")
    print("Restart Ollama if it was already running so the new environment settings take effect.")


def gpu_info() -> str:
    try:
        result = subprocess.run(
            ["nvidia-smi", "--query-gpu=name,memory.total,memory.used", "--format=csv,noheader"],
            capture_output=True,
            text=True,
            check=False,
        )
        if result.returncode == 0 and result.stdout.strip():
            lines = [line.strip() for line in result.stdout.splitlines() if line.strip()]
            # Format: "name,total MiB,used MiB" (CSV with no header)
            gpu_parts = []
            for line in lines:
                parts = line.replace("MiB", "").strip().split(",")  # Remove MiB and split by comma
                name = parts[0].strip() if len(parts) > 0 else ""
                total_miB = int(parts[1].strip()) if len(parts) > 1 else 0
                used_miB = int(parts[2].strip()) if len(parts) > 2 else 0
                gpu_parts.append(f"{name}, {total_miB} MiB total, {used_miB} MiB in use")
            return f"GPU: " + ", ".join(gpu_parts)
        elif result.returncode == 0:
            # Empty output but no error - no GPUs found
            return "GPU: nvidia-smi not found; without an NVIDIA GPU Ollama runs on the CPU and is much slower"
    except FileNotFoundError:
        return "GPU: nvidia-smi not found; without an NVIDIA GPU Ollama runs on the CPU and is much slower"
