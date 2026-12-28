"""Measure and diagnose the local model's speed (REQ-014, REQ-015 of SPEC.md). No real Ollama."""

from __future__ import annotations

import subprocess

import pytest

from autodev import ollama_setup
from autodev.ollama_setup import MODEL_NAME, SetupError

GB = 1_000_000_000


def ps_entry(name: str, size: int, vram: int, ctx: int = 49152) -> dict:
    return {"name": name, "model": name, "size": size, "size_vram": vram, "context_length": ctx}


@pytest.fixture()
def api(monkeypatch: pytest.MonkeyPatch):
    """Fake ollama_setup._api; set api.models to change what /api/ps returns."""

    class Fake:
        calls: list[tuple[str, str, dict | None]] = []
        models = [ps_entry(MODEL_NAME, 6 * GB, 6 * GB)]
        tok_s = 100.0

        def __call__(self, base_url: str, path: str, body: dict | None = None) -> dict:
            self.calls.append((base_url, path, body))
            if path == "/api/generate":
                return {"eval_count": int(self.tok_s * 4), "eval_duration": 4_000_000_000}
            if path == "/api/ps":
                return {"models": self.models}
            raise AssertionError(f"unexpected API path {path}")

    fake = Fake()
    fake.calls = []
    monkeypatch.setattr(ollama_setup, "_api", fake)
    return fake


# check_model (REQ-014) -------------------------------------------------


def test_constants() -> None:
    assert ollama_setup.OLLAMA_URL == "http://127.0.0.1:11434"
    assert ollama_setup.EXPECTED_CONTEXT == 49152
    assert ollama_setup.SLOW_TOKENS_PER_SEC == 60


def test_check_model_fast_and_on_gpu(api) -> None:
    result = ollama_setup.check_model()
    assert result == {"tok_s": 100.0, "gpu_share": 1.0, "context": 49152, "others": []}, result
    paths = [p for _, p, _ in api.calls]
    assert paths == ["/api/generate", "/api/generate", "/api/ps"], (
        f"check_model must call /api/generate twice (warm-up, then measure) and then /api/ps: {paths}"
    )
    base, _, body = api.calls[0]
    assert base == "http://127.0.0.1:11434", f"default base_url must be OLLAMA_URL, got {base}"
    assert body["model"] == MODEL_NAME and body["stream"] is False and body["think"] is False, body
    assert body["options"] == {"num_predict": 128}, body
    assert isinstance(body["prompt"], str) and body["prompt"], "send a non-empty prompt"


def test_check_model_partial_offload_and_others(api) -> None:
    api.models = [ps_entry("qwen2.5-coder:7b", 5 * GB, 5 * GB), ps_entry(MODEL_NAME, 10, 8, 32768)]
    api.tok_s = 37.5
    result = ollama_setup.check_model("http://h:1", "qwen3.5:9b-fast")
    assert result == {
        "tok_s": 37.5,
        "gpu_share": 0.8,
        "context": 32768,
        "others": ["qwen2.5-coder:7b"],
    }, result
    assert api.calls[0][0] == "http://h:1", "base_url argument must be used"


def test_check_model_matches_latest_tag(api) -> None:
    api.models = [ps_entry("mymodel:latest", 6 * GB, 6 * GB)]
    assert ollama_setup.check_model("http://h:1", "mymodel")["gpu_share"] == 1.0, (
        "a /api/ps name of '<model>:latest' must match model '<model>'"
    )


def test_check_model_not_loaded_raises(api) -> None:
    api.models = []
    with pytest.raises(SetupError) as exc:
        ollama_setup.check_model()
    assert str(exc.value) == (
        f"{MODEL_NAME} is not loaded after a test run; check `ollama ps`"
    ), str(exc.value)


# report_model (REQ-015) ------------------------------------------------


def report(**kw) -> list[str]:
    base = {"tok_s": 110.4, "gpu_share": 1.0, "context": 49152, "others": []}
    return ollama_setup.report_model(dict(base, **kw))


def test_report_healthy_is_one_line() -> None:
    assert report() == [f"{MODEL_NAME}: 110 tokens/s, 100% on GPU, context 49152"], report()


def test_report_cpu_offload() -> None:
    lines = report(tok_s=38.0, gpu_share=0.8)
    assert lines[0] == f"{MODEL_NAME}: 38 tokens/s, 80% on GPU, context 49152", lines
    assert (
        "warning: 20% of the model is on the CPU, which makes it several times slower. Close "
        "other programs that use the GPU (games, video, browsers with hardware acceleration, "
        "other models), then run `autodev doctor` again."
    ) in lines, lines
    assert not any(line.startswith("note:") for line in lines), "no 'slow GPU' note when offloaded"


def test_report_wrong_context() -> None:
    lines = report(context=32768)
    assert (
        f"warning: context is 32768, expected 49152; run `autodev setup` to rebuild {MODEL_NAME}."
    ) in lines, lines


def test_report_other_models() -> None:
    lines = report(others=["a:1", "b:2"])
    assert (
        "warning: other models are loaded at the same time (a:1, b:2) and share GPU memory; "
        "unload them with `ollama stop <name>`."
    ) in lines, lines


def test_report_slow_gpu_note() -> None:
    lines = report(tok_s=39.6)
    assert lines[0] == f"{MODEL_NAME}: 40 tokens/s, 100% on GPU, context 49152", lines
    assert (
        "note: below 60 tokens/s with the model fully on the GPU, the GPU itself is the limit "
        "(memory bandwidth); a 12 GB RTX 3080 runs this model at about 100-115 tokens/s."
    ) in lines, lines


# gpu_info (REQ-015) ----------------------------------------------------


def test_gpu_info_nvidia(monkeypatch: pytest.MonkeyPatch) -> None:
    seen: list[list[str]] = []

    def fake_run(cmd, **kw):
        seen.append(cmd)
        return subprocess.CompletedProcess(cmd, 0, "NVIDIA GeForce RTX 3080, 12288 MiB, 1149 MiB\n", "")

    monkeypatch.setattr(ollama_setup.subprocess, "run", fake_run)
    assert ollama_setup.gpu_info() == "GPU: NVIDIA GeForce RTX 3080, 12288 MiB total, 1149 MiB in use"
    assert seen[0] == [
        "nvidia-smi",
        "--query-gpu=name,memory.total,memory.used",
        "--format=csv,noheader",
    ], seen


def test_gpu_info_without_nvidia_smi(monkeypatch: pytest.MonkeyPatch) -> None:
    def missing(cmd, **kw):
        raise FileNotFoundError("nvidia-smi")

    monkeypatch.setattr(ollama_setup.subprocess, "run", missing)
    assert ollama_setup.gpu_info() == (
        "GPU: nvidia-smi not found; without an NVIDIA GPU Ollama runs on the CPU and is much slower"
    )
