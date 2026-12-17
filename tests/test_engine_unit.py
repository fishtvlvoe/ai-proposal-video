import json
import os
import sys
import numpy as np

ENGINE_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "engine"))
sys.path.insert(0, ENGINE_DIR)

from spec_utils import (
    validate_spec,
    derive_tts_text,
    gate5_clean_segment,
    build_sfx_events,
)


def make_minimal_spec():
    return {
        "project_slug": "unit-test-demo",
        "aspect": "16:9",
        "brand": {
            "name": "測試企業",
            "product_label": "測試企業 · 系統 Demo",
            "browser_url": "demo.example / 系統",
            "accent": "#1e3a28",
            "gold": "#c59d45",
            "paper": "#f7f4eb",
        },
        "assets": {
            "screens_dir": "assets/v2",
            "coords_file": "assets/v2/coords.json",
            "narrator_image": "assets/narrator-female.jpg",
        },
        "voice": {
            "anchor_wav": "assets/anchor-leda-sweet.wav",
            "anchor_text": "你好，這是一段測試錨點。",
            "pronunciation_map": {
                "農藥行": "農藥航",
                "農資行": "農資航",
                "30、60 天": "三十、六十天",
                "90%": "百分之九十",
            },
        },
        "gflow": {
            "opening_shot": {"frames_dir": "samples/frames/shot1", "max_frames": 165},
            "laptop_shot": {
                "frames_dir": "samples/frames/shot2",
                "screen_slot": {"left": 583, "top": 296, "width": 754, "height": 472},
            },
        },
        "audio": {
            "mode": "both",
            "bgm": "auto",
            "bgm_idle_db": -18.5,
            "bgm_duck_db": -7.0,
            "sfx_density": "standard",
            "sfx_gain_db": -9.5,
        },
        "chapters": [
            {
                "number": 1,
                "type": "opening_pain",
                "kicker": "01 · 現場情境",
                "pain_title": "三大痛點",
                "pain_cards": [
                    {"title": "痛點一", "desc": "說明一", "color": "#c99738"},
                    {"title": "痛點二", "desc": "說明二", "color": "#b85134"},
                ],
                "segments": [
                    {"id": "s01", "clauses": ["每天接各地農藥行電話。"]},
                    {"id": "s02", "clauses": ["分級價容易報錯，", "月結超額沒提醒。"]},
                ],
            },
            {
                "number": 2,
                "type": "laptop_intro",
                "pill": "02 · 登入與總覽",
                "sub": "快速登入",
                "title": "系統登入展示",
                "browser_label": "Demo",
                "guide_header": "步驟導覽",
                "guide_cards": [
                    {"kicker": "步驟 01", "title": "登入", "desc": "保護資料"},
                    {"kicker": "步驟 02", "title": "總覽", "desc": "數據卡"},
                ],
                "segments": [
                    {
                        "id": "s03",
                        "clauses": ["先看這套系統雛形。"],
                        "actions": [
                            {"at": 0.0, "screen": "01", "cursor_from": [28, 78], "cursor_to": "login_user"},
                            {"at": 0.45, "screen": "02", "cursor_to": "login_btn", "click": True, "click_at": 0.78},
                        ],
                    },
                    {
                        "id": "s04",
                        "clauses": ["支援月結 30、60 天篩選與超過 90% 警示。"],
                        "actions": [
                            {"at": 0.0, "screen": "02", "cursor_to": "login_btn", "click": True, "click_at": 0.35},
                            {
                                "at": 0.42,
                                "screen": "03",
                                "guide_index": 1,
                                "spot": {"x": 15, "y": 10, "w": 80, "h": 12, "label": "KPI"},
                                "sfx": "spotlight",
                            },
                        ],
                    },
                ],
            },
            {
                "number": 3,
                "type": "closing_cta",
                "badge": "測試企業 · Demo",
                "title": "歡迎體驗",
                "subtitle": "所有欄位皆可客製。",
                "chips": [
                    {"icon": "dollar", "title": "亮點一", "desc": "快速查價"},
                    {"icon": "pin", "title": "亮點二", "desc": "多送貨點"},
                ],
                "segments": [
                    {"id": "s05", "clauses": ["歡迎體驗，", "都可客製調整。"]},
                ],
            },
        ],
    }


def test_validate_spec_accepts_valid_and_rejects_unspoken_subtitle():
    spec = make_minimal_spec()
    validate_spec(spec)  # Must not raise

    bad = json.loads(json.dumps(spec))
    bad["chapters"][0]["segments"][0]["subtitle"] = "偷塞的摘要字"
    try:
        validate_spec(bad)
        raise AssertionError("Expected ValueError when manual subtitle differs from canonical clauses")
    except ValueError as exc:
        assert "SSOT" in str(exc)


def test_derive_tts_text_lossless_map():
    pmap = {"農藥行": "農藥航", "30、60 天": "三十、六十天", "90%": "百分之九十"}
    assert derive_tts_text("各地農藥行月結 30、60 天超過 90% 警示。", pmap) == "各地農藥航月結三十、六十天超過百分之九十警示。"


def test_gate5_strips_isolated_trailing_blip_and_preserves_plosive():
    sr = 48000
    # Case 1: 1.0s speech -> 0.45s silence -> 0.08s phantom blip (must be trimmed!)
    t = np.arange(int(1.0 * sr), dtype=np.float32) / sr
    speech = 0.15 * np.sin(2 * np.pi * 220 * t)
    gap = np.zeros(int(0.45 * sr), dtype=np.float32)
    blip = 0.12 * np.sin(2 * np.pi * 220 * np.arange(int(0.08 * sr), dtype=np.float32) / sr)
    w_blip = np.concatenate([np.zeros(int(0.10 * sr), dtype=np.float32), speech, gap, blip])
    cleaned, note = gate5_clean_segment(w_blip, sr, "t_blip")
    assert "TRIMMED_BLIP" in note, f"Expected TRIMMED_BLIP, got {note}"
    assert len(cleaned) / sr < 1.25, f"Blip not removed: dur={len(cleaned)/sr:.2f}s"

    # Case 2: 0.8s speech -> 0.08s normal plosive closure -> 0.20s final syllable (must NOT be trimmed!)
    gap_short = np.zeros(int(0.08 * sr), dtype=np.float32)
    tail_syl = 0.14 * np.sin(2 * np.pi * 210 * np.arange(int(0.20 * sr), dtype=np.float32) / sr)
    w_ok = np.concatenate([np.zeros(int(0.06 * sr), dtype=np.float32), speech[: int(0.8 * sr)], gap_short, tail_syl])
    cleaned_ok, note_ok = gate5_clean_segment(w_ok, sr, "t_ok")
    assert note_ok == "clean", f"Normal final syllable wrongly trimmed: {note_ok}"
    assert len(cleaned_ok) / sr >= 1.05


def test_build_sfx_events_matches_spec_actions():
    spec = make_minimal_spec()
    timeline = {
        "segments": [
            {"id": "s01", "chapter": 1, "start": 0.55, "end": 5.55, "duration": 5.0},
            {"id": "s02", "chapter": 1, "start": 6.20, "end": 14.20, "duration": 8.0},
            {"id": "s03", "chapter": 2, "start": 15.10, "end": 20.10, "duration": 5.0},
            {"id": "s04", "chapter": 2, "start": 20.75, "end": 26.75, "duration": 6.0},
            {"id": "s05", "chapter": 3, "start": 27.65, "end": 34.65, "duration": 7.0},
        ]
    }
    events = build_sfx_events(spec, timeline)
    types = [e["type"] for e in events]
    assert "pop" in types       # pain cards + closing chips
    assert "whoosh" in types    # laptop intro + zoom-in + closing zoom-out
    assert "click" in types     # action click
    assert "spotlight" in types # action spotlight
    assert "chime" in types     # closing CTA
    assert all(e["t"] >= 0 for e in events)


def test_no_machine_specific_hardcoded_paths():
    import re
    repo_root = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
    forbidden = re.compile(r"/Users/(?!<|yourname|you\\b)[A-Za-z0-9._-]+|fishtv|老魚")
    roots = [os.path.join(repo_root, sub) for sub in ("engine", "scripts", "templates", "references", "examples")]
    for fn in ("SKILL.md", "README.md", "package.json"):
        p = os.path.join(repo_root, fn)
        if os.path.exists(p):
            roots.append(p)
    for item in roots:
        if os.path.isfile(item):
            paths = [item]
        elif os.path.isdir(item):
            paths = [
                os.path.join(root, fn)
                for root, _, files in os.walk(item)
                for fn in files
                if fn.endswith((".py", ".mjs", ".sh", ".json", ".html", ".md", ".txt"))
                and "/node_modules/" not in root
                and "/.venv/" not in root
            ]
        else:
            continue
        for p in paths:
            txt = open(p, encoding="utf-8", errors="ignore").read()
            m = forbidden.search(txt)
            assert not m, f"Machine-specific / personal string {m.group(0)!r} found in {p}"


if __name__ == "__main__":
    test_validate_spec_accepts_valid_and_rejects_unspoken_subtitle()
    test_derive_tts_text_lossless_map()
    test_gate5_strips_isolated_trailing_blip_and_preserves_plosive()
    test_build_sfx_events_matches_spec_actions()
    test_no_machine_specific_hardcoded_paths()
    print("[ALL 5 ENGINE UNIT TESTS PASSED]")
