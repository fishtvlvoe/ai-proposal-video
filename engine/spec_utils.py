"""Shared spec validation, SSOT pronunciation mapping, Gate 5 audio cleaning, and SFX scheduling."""
from __future__ import annotations

import os
import re
from typing import Any
import numpy as np


VALID_CHAPTER_TYPES = {"opening_pain", "laptop_intro", "ui_walkthrough", "closing_cta"}


def resolve_path(project_dir: str, p: str | None) -> str | None:
    if not p:
        return None
    if os.path.isabs(p):
        return p
    return os.path.abspath(os.path.join(project_dir, p))


def validate_spec(spec: dict[str, Any]) -> None:
    """Validate video-spec.json structure and enforce strict SSOT verbatim subtitles."""
    for key in ("project_slug", "brand", "assets", "voice", "chapters"):
        if key not in spec:
            raise ValueError(f"Missing required top-level field: {key}")

    if not re.match(r"^[a-z0-9-]+$", str(spec["project_slug"])):
        raise ValueError("project_slug must be lowercase ASCII kebab-case (e.g. 'acme-crm-demo')")

    chapters = spec["chapters"]
    if not isinstance(chapters, list) or not chapters:
        raise ValueError("chapters must be a non-empty list")

    seen_ids: set[str] = set()
    for ch in chapters:
        ctype = ch.get("type")
        if ctype not in VALID_CHAPTER_TYPES:
            raise ValueError(f"Invalid chapter type {ctype!r}; expected one of {sorted(VALID_CHAPTER_TYPES)}")
        segs = ch.get("segments", [])
        if not segs:
            raise ValueError(f"Chapter {ch.get('number')} ({ctype}) has no segments")
        for seg in segs:
            sid = seg.get("id")
            if not sid or sid in seen_ids:
                raise ValueError(f"Missing or duplicate segment id: {sid!r}")
            seen_ids.add(sid)
            clauses = seg.get("clauses")
            if not isinstance(clauses, list) or not clauses or not all(isinstance(c, str) and c.strip() for c in clauses):
                raise ValueError(f"Segment {sid} must provide non-empty string list 'clauses'")
            joined = "".join(clauses)
            # Enforce SSOT: forbid divergent manual 'subtitle' field
            if "subtitle" in seg and seg["subtitle"] != joined:
                raise ValueError(
                    f"SSOT violation on segment {sid}: manual 'subtitle' differs from joined 'clauses'. "
                    "Remove 'subtitle' and edit 'clauses' as the single source of truth."
                )


def derive_tts_text(text: str, pronunciation_map: dict[str, str] | None = None) -> str:
    """Losslessly map readable orthography/numerals to unambiguous spoken Mandarin for TTS."""
    out = text
    if not pronunciation_map:
        return out
    # Apply longest keys first so compound terms match before substrings
    for src in sorted(pronunciation_map.keys(), key=len, reverse=True):
        dst = pronunciation_map[src]
        # Strip optional ASCII spaces hugging numerals/units when converting to Chinese speech
        pattern = r"\s*" + re.escape(src) + r"\s*" if any(ch.isdigit() or ch == "%" for ch in src) else re.escape(src)
        out = re.sub(pattern, dst, out)
    return out


def compute_rms_frames(w: np.ndarray, sr: int, hop_ms: int = 20) -> np.ndarray:
    hop = int(sr * hop_ms / 1000)
    n = len(w) // hop
    if n == 0:
        return np.array([0.0], dtype=np.float32)
    trimmed = w[: n * hop].reshape(n, hop)
    return np.sqrt(np.mean(trimmed ** 2, axis=1))


def gate5_clean_segment(w: np.ndarray, sr: int, sid: str) -> tuple[np.ndarray, str]:
    """Voice QA Gate 5:
    1. Strip isolated trailing phantom breath/blips (quiet valley >= 240ms followed by <= 360ms burst).
    2. Normalize leading silence to uniform 60ms with crisp 8ms anti-click head ramp.
    3. Normalize trailing silence to clean 100ms tail + smooth 40ms fade-out to zero.
    """
    if w.ndim > 1:
        w = w[:, 0]
    w = w.astype(np.float32).copy()
    hop_ms = 20
    hop = int(sr * hop_ms / 1000)
    rms = compute_rms_frames(w, sr, hop_ms)

    note = "clean"

    while True:
        nz = np.where(rms > 0.008)[0]
        if len(nz) == 0:
            break
        end_idx = int(nz[-1])
        st_idx = end_idx
        while st_idx > 0 and rms[st_idx - 1] > 0.008:
            st_idx -= 1
        island_ms = (end_idx - st_idx + 1) * hop_ms
        v_end = st_idx - 1
        v_st = v_end
        while v_st >= 0 and rms[v_st] <= 0.012:
            v_st -= 1
        valley_ms = (v_end - v_st) * hop_ms
        if valley_ms >= 240 and island_ms <= 360:
            cut_frame = v_st + 1
            note = f"TRIMMED_BLIP (gap={valley_ms}ms, blip={island_ms}ms -> cut@{(cut_frame * hop) / sr:.2f}s)"
            w = w[: min(len(w), (cut_frame + 5) * hop)]
            rms = compute_rms_frames(w, sr, hop_ms)
        else:
            break

    active = np.where(rms > 0.012)[0]
    if len(active) == 0:
        return w, "empty"

    first_f = int(active[0])
    last_f = int(active[-1])

    start_sample = first_f * hop
    desired_lead = int(0.060 * sr)
    if start_sample >= desired_lead:
        w_lead = w[start_sample - desired_lead :]
        pad_pre = 0
    else:
        pad_pre = desired_lead - start_sample
        w_lead = w

    ramp_n = min(int(0.008 * sr), len(w_lead))
    if ramp_n > 0:
        w_lead = w_lead.copy()
        w_lead[:ramp_n] *= np.linspace(0.0, 1.0, ramp_n, dtype=np.float32)

    end_sample_in_orig = min(len(w), (last_f + 1) * hop + int(0.100 * sr))
    offset_shift = max(0, start_sample - desired_lead)
    keep_len = max(1, end_sample_in_orig - offset_shift)
    w_core = w_lead[: min(len(w_lead), keep_len)].copy()

    fade_out_n = min(int(0.040 * sr), len(w_core))
    if fade_out_n > 0:
        w_core[-fade_out_n:] *= np.linspace(1.0, 0.0, fade_out_n, dtype=np.float32)

    w_clean = np.concatenate([np.zeros(pad_pre, dtype=np.float32), w_core]) if pad_pre > 0 else w_core

    # Post-clean verification assertion
    rms_post = compute_rms_frames(w_clean, sr, hop_ms)
    nz_p = np.where(rms_post > 0.008)[0]
    if len(nz_p):
        e2 = int(nz_p[-1])
        s2 = e2
        while s2 > 0 and rms_post[s2 - 1] > 0.008:
            s2 -= 1
        ve2 = s2 - 1
        vs2 = ve2
        while vs2 >= 0 and rms_post[vs2] <= 0.012:
            vs2 -= 1
        assert not ((ve2 - vs2) * hop_ms >= 240 and (e2 - s2 + 1) * hop_ms <= 360), f"Gate 5 residual blip on {sid}"

    return w_clean, note


def build_sfx_events(spec: dict[str, Any], timeline: dict[str, Any]) -> list[dict[str, Any]]:
    """Derive frame-exact SFX events directly from chapters & segment actions."""
    seg_map = {s["id"]: s for s in timeline["segments"]}
    events: list[dict[str, Any]] = []

    for ch in spec["chapters"]:
        ctype = ch["type"]
        segs = ch["segments"]

        if ctype == "opening_pain":
            pain_cards = ch.get("pain_cards", [])
            if pain_cards and len(segs) >= 2:
                s_pain = seg_map[segs[1]["id"]]
                span = max(1.0, s_pain["duration"])
                step = 0.84 / max(1, len(pain_cards))
                for i, card in enumerate(pain_cards):
                    t_ev = round(s_pain["start"] + 0.25 + i * (span * step), 3)
                    events.append({"t": t_ev, "type": "pop", "tier": "minimal", "note": f"Pain card {i + 1}: {card.get('title', '')}"})

        elif ctype == "laptop_intro":
            s0 = seg_map[segs[0]["id"]]
            events.append({"t": max(0.0, round(s0["start"] - 0.30, 3)), "type": "whoosh", "tier": "minimal", "note": "Enter laptop desk"})
            if len(segs) >= 2:
                s1 = seg_map[segs[1]["id"]]
                events.append({"t": max(0.0, round(s1["start"] - 0.45, 3)), "type": "whoosh", "tier": "minimal", "note": "Zoom-in into Full UI"})

        elif ctype == "closing_cta":
            s0 = seg_map[segs[0]["id"]]
            ch6_start = max(0.0, s0["start"] - 0.30)
            events.append({"t": round(ch6_start, 3), "type": "whoosh", "tier": "minimal", "note": "Zoom-out closing CTA"})
            events.append({"t": round(ch6_start + 0.25, 3), "type": "chime", "tier": "minimal", "gain_db": -1.5, "note": "Closing CTA card"})
            for i, chip in enumerate(ch.get("chips", [])):
                events.append({
                    "t": round(ch6_start + 0.45 + i * 0.25, 3),
                    "type": "pop",
                    "tier": "standard",
                    "gain_db": -2.0 if i < 3 else -1.5,
                    "note": f"Closing chip {i + 1}: {chip.get('title', '')}",
                })

        # Segment-level interactive UI clicks, spotlights, alerts, and chimes
        for seg in segs:
            st_info = seg_map[seg["id"]]
            seg_start = st_info["start"]
            seg_dur = st_info["duration"]
            for act in seg.get("actions", []):
                # Resolve relative (0..1) or absolute offset in seconds
                at_val = act.get("at", 0.0)
                act_t = seg_start + (at_val * seg_dur if 0.0 <= at_val <= 1.0 and not act.get("at_sec") else float(act.get("at_sec", at_val)))

                if act.get("click"):
                    c_at = act.get("click_at")
                    if c_at is not None:
                        click_t = seg_start + (c_at * seg_dur if 0.0 <= c_at <= 1.0 and not act.get("click_at_sec") else float(act.get("click_at_sec", c_at)))
                    else:
                        click_t = act_t
                    events.append({
                        "t": round(click_t, 3),
                        "type": "click",
                        "tier": "standard",
                        "note": f"{seg['id']} click {act.get('cursor_to', '')}",
                    })

                sfx_kind = act.get("sfx")
                if not sfx_kind and act.get("spot"):
                    sfx_kind = "alert" if act["spot"].get("danger") else "spotlight"

                if sfx_kind:
                    sfx_t = act_t + float(act.get("sfx_delay", 0.12))
                    tier = "minimal" if sfx_kind in ("alert", "chime") else act.get("sfx_tier", "standard")
                    events.append({
                        "t": round(sfx_t, 3),
                        "type": sfx_kind,
                        "tier": tier,
                        "note": f"{seg['id']} {sfx_kind} {act.get('note', '')}".strip(),
                    })

    events.sort(key=lambda e: e["t"])
    return events
