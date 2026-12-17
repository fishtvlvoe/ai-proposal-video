#!/usr/bin/env python3
"""Offline unit checks for the packaged voice adapters and Gemini response parser."""
import base64
import importlib.util
import io
import json
import os
import sys
import numpy as np
import soundfile as sf

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
VOICE_PATH = os.path.join(ROOT, "engine", "02_voice_ssot.py")
spec = importlib.util.spec_from_file_location("voice_ssot", VOICE_PATH)
voice = importlib.util.module_from_spec(spec)
spec.loader.exec_module(voice)


def test_gemini_interactions_wav_passthrough():
    buf = io.BytesIO()
    sf.write(buf, np.zeros(2400, dtype=np.float32), 24000, format="WAV", subtype="PCM_16")
    raw = buf.getvalue()
    resp = {"steps": [{"type": "model_output", "content": [{"type": "audio", "mime_type": "audio/wav", "data": base64.b64encode(raw).decode()}]}]}
    assert voice._audio_bytes_from_interactions(resp) == raw


def test_gemini_interactions_l16_wrapped_as_wav():
    pcm = np.zeros(2400, dtype="<i2").tobytes()
    resp = {"steps": [{"type": "model_output", "content": [{"type": "audio", "mime_type": "audio/L16; rate=24000", "data": base64.b64encode(pcm).decode()}]}]}
    wrapped = voice._audio_bytes_from_interactions(resp)
    assert wrapped[:4] == b"RIFF" and wrapped[8:12] == b"WAVE"
    data, sr = sf.read(io.BytesIO(wrapped), dtype="float32")
    assert sr == 24000 and len(data) == 2400


def test_gemini_missing_key_message_is_actionable():
    old = {k: os.environ.pop(k, None) for k in ("GEMINI_API_KEY", "GOOGLE_API_KEY", "FAL_KEY")}
    try:
        item = [{"id": "x01", "tts_clauses": ["測試。"]}]
        try:
            voice.synth_gemini_tts(item, {}, ROOT, provider="gemini-tts")
            raise AssertionError("expected RuntimeError without API keys")
        except RuntimeError as exc:
            assert "GEMINI_API_KEY" in str(exc) and "FAL_KEY" in str(exc)
    finally:
        for k, v in old.items():
            if v is not None:
                os.environ[k] = v


def _tiny_wav_bytes(seconds=0.4):
    t = np.arange(int(24000 * seconds), dtype=np.float32) / 24000.0
    wav = (0.2 * np.sin(2 * np.pi * 440 * t)).astype(np.float32)
    buf = io.BytesIO()
    sf.write(buf, wav, 24000, format="WAV", subtype="PCM_16")
    return buf.getvalue()


def test_gemini_google_payload_and_synthesis(tmp_path=None):
    import tempfile
    old = {k: os.environ.pop(k, None) for k in ("GEMINI_API_KEY", "GOOGLE_API_KEY", "FAL_KEY")}
    os.environ["GEMINI_API_KEY"] = "test-google-key"
    captured = {}
    raw_wav = _tiny_wav_bytes()

    def fake_post(url, body, headers, label="", timeout=90):
        captured.update(url=url, body=body, headers=headers)
        return {"steps": [{"type": "model_output", "content": [{
            "type": "audio", "mime_type": "audio/wav", "data": base64.b64encode(raw_wav).decode()
        }]}]}

    orig_post = voice._http_post_json
    voice._http_post_json = fake_post
    try:
        with tempfile.TemporaryDirectory() as td:
            item = [{"id": "t01", "tts_clauses": ["你好。"]}]
            voice.synth_gemini_tts(item, {"gemini_style": "溫柔"}, td, provider="gemini-google")
            w, sr = sf.read(os.path.join(td, "t01.wav"), dtype="float32")
            assert sr == voice.SR and len(w) > 0 and float(np.max(np.abs(w))) <= 0.95
            assert captured["url"] == voice.GEMINI_GOOGLE_INTERACTIONS_URL
            assert captured["headers"]["x-goog-api-key"] == "test-google-key"
            assert captured["body"]["model"] == "gemini-3.1-flash-tts-preview"
            assert captured["body"]["generation_config"]["speech_config"][0]["voice"] == "Kore"
            prompt = captured["body"]["input"][0]["content"][0]["text"]
            assert prompt.startswith("溫柔") and "你好。" in prompt
    finally:
        voice._http_post_json = orig_post
        for k, v in old.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v


def test_gemini_fal_payload_and_download():
    import tempfile
    old = {k: os.environ.pop(k, None) for k in ("GEMINI_API_KEY", "GOOGLE_API_KEY", "FAL_KEY")}
    os.environ["FAL_KEY"] = "test-fal-key"
    captured = {}
    raw_wav = _tiny_wav_bytes()
    orig_post = voice._http_post_json
    orig_urlopen = voice.urllib.request.urlopen

    def fake_post(url, body, headers, label="", timeout=90):
        captured.update(url=url, body=body, headers=headers)
        return {"audio": {"url": "https://example.invalid/tts.wav"}}

    class FakeResp:
        def __enter__(self):
            return self
        def __exit__(self, *args):
            return False
        def read(self):
            return raw_wav

    voice._http_post_json = fake_post
    voice.urllib.request.urlopen = lambda url, timeout=90: FakeResp()
    try:
        with tempfile.TemporaryDirectory() as td:
            item = [{"id": "f01", "tts_clauses": ["你好。"]}]
            voice.synth_gemini_tts(item, {"gemini_style": "不應送出"}, td, provider="gemini-fal")
            w, sr = sf.read(os.path.join(td, "f01.wav"), dtype="float32")
            assert sr == voice.SR and len(w) > 0
            assert captured["url"] == voice.GEMINI_FAL_URL
            assert captured["headers"]["Authorization"] == "Key test-fal-key"
            assert captured["body"] == {"prompt": "你好。", "voice": "Kore", "output_format": "wav"}
            assert "style_instructions" not in captured["body"]
    finally:
        voice._http_post_json = orig_post
        voice.urllib.request.urlopen = orig_urlopen
        for k, v in old.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v


def test_templates_and_examples_are_valid_json():
    for rel in (
        "templates/proposal-hybrid-c.json",
        "templates/quick-pitch-60s.json",
        "templates/capture-plan.example.json",
        "examples/starter-demo/video-spec.json",
    ):
        with open(os.path.join(ROOT, rel), encoding="utf-8") as fp:
            json.load(fp)


def test_skill_frontmatter_and_references_exist():
    skill = open(os.path.join(ROOT, "SKILL.md"), encoding="utf-8").read()
    assert skill.startswith("---\nname: ai-proposal-video\ndescription:")
    for rel in (
        "README.md",
        "scripts/capture_ui.mjs",
        "scripts/setup.sh",
        "references/01-script-and-spec.md",
        "references/02-capture-and-render.md",
        "references/03-gflow-broll.md",
        "references/04-voice-qa.md",
        "references/05-audio-mix.md",
        "references/06-install-and-troubleshoot.md",
    ):
        assert os.path.isfile(os.path.join(ROOT, rel)), f"missing {rel}"


if __name__ == "__main__":
    test_gemini_interactions_wav_passthrough()
    test_gemini_interactions_l16_wrapped_as_wav()
    test_gemini_missing_key_message_is_actionable()
    test_gemini_google_payload_and_synthesis()
    test_gemini_fal_payload_and_download()
    test_templates_and_examples_are_valid_json()
    test_skill_frontmatter_and_references_exist()
    print("[ALL 7 PACKAGE UNIT TESTS PASSED]")
