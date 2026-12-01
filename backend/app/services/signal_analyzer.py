from __future__ import annotations

import math
import subprocess
from pathlib import Path
from typing import Callable, Optional

import cv2
import numpy as np
from PIL import Image, ImageDraw

from app.config import get_ffmpeg_path
from app.models.schemas import SignalTimeline

CURRENT_SIGNAL_VERSION = 2


def _normalize_scores(values: np.ndarray) -> list[float]:
    """Smooth high-percentile normalization (p15..p90..p99.7..max) so true extreme peaks NEVER tie at 1.0."""
    if values.size == 0:
        return []
    vals = values.astype(np.float32)
    p15 = float(np.percentile(vals, 15))
    p90 = float(np.percentile(vals, 90))
    p997 = float(np.percentile(vals, 99.7))
    max_val = float(np.max(vals))

    if max_val - p15 < 1e-6:
        return [0.0] * int(vals.size)

    out = np.zeros_like(vals, dtype=np.float32)
    low_denom = max(p90 - p15, 1e-6)
    high_denom = max(p997 - p90, 1e-6)
    top_denom = max(max_val - p997, 1e-6)

    mask_mid = (vals > p15) & (vals <= p90)
    mask_high = (vals > p90) & (vals <= p997)
    mask_top = vals > p997

    out[mask_mid] = 0.55 * ((vals[mask_mid] - p15) / low_denom)
    out[mask_high] = 0.55 + 0.37 * ((vals[mask_high] - p90) / high_denom)
    out[mask_top] = 0.92 + 0.08 * np.clip((vals[mask_top] - p997) / top_denom, 0.0, 1.0)
    return [round(float(x), 4) for x in np.clip(out, 0.0, 1.0)]


def analyze_audio_hype(
    video_path: str | Path,
    duration: float,
    step_sec: float = 1.0,
) -> list[float]:
    """Compute per-second audio hype score (RMS energy + sudden spike + sustained 3s excitement)."""
    ffmpeg = get_ffmpeg_path()
    sr = 8000
    cmd = [
        ffmpeg,
        "-v",
        "error",
        "-i",
        str(video_path),
        "-vn",
        "-ac",
        "1",
        "-ar",
        str(sr),
        "-f",
        "s16le",
        "pipe:1",
    ]
    res = subprocess.run(cmd, capture_output=True, timeout=420)
    if res.returncode != 0 or not res.stdout:
        n_bins = max(1, int(math.ceil(duration / step_sec)))
        return [0.0] * n_bins

    samples = np.frombuffer(res.stdout, dtype=np.int16).astype(np.float32) / 32768.0
    bin_size = max(1, int(sr * step_sec))
    n_bins = max(1, int(math.ceil(len(samples) / bin_size)))

    rms = np.zeros(n_bins, dtype=np.float32)
    peak = np.zeros(n_bins, dtype=np.float32)
    for i in range(n_bins):
        chunk = samples[i * bin_size : (i + 1) * bin_size]
        if chunk.size > 0:
            rms[i] = float(np.sqrt(np.mean(chunk * chunk)))
            peak[i] = float(np.max(np.abs(chunk)))

    # Rolling 15s baseline to detect sudden screams, laughter, gunfights
    win = min(15, n_bins)
    if win > 1:
        kernel = np.ones(win, dtype=np.float32) / win
        baseline = np.convolve(rms, kernel, mode="same")
    else:
        baseline = rms

    # Sustained 3s excitement kernel (distinguishes real reactions/fights from 0.1s mic bumps)
    sustain_win = min(3, n_bins)
    if sustain_win > 1:
        sustain_rms = np.convolve(rms, np.ones(sustain_win, dtype=np.float32) / sustain_win, mode="same")
    else:
        sustain_rms = rms

    spike = np.maximum(0.0, rms - baseline * 0.90)
    raw_score = 0.40 * rms + 0.25 * sustain_rms + 0.15 * peak + 0.20 * spike * 2.8
    return _normalize_scores(raw_score)


def _score_frame_gaming_features(
    frame_bgr: np.ndarray,
    prev_gray: Optional[np.ndarray],
    prev_kf_mask: Optional[np.ndarray],
    prev_emblem: Optional[np.ndarray],
) -> tuple[float, float, float, np.ndarray, np.ndarray, np.ndarray]:
    """Analyze a single 640x360 BGR frame for:
    1) visual_motion: general action/combat movement
    2) killfeed_score: true FPS colored killfeed banner (cyan/red) + bottom-center kill emblem burst
    3) in_game_score: 0.0..1.0 likelihood of active FPS gameplay vs Lobby/Menu/Queue/AFK
    """
    h, w = frame_bgr.shape[:2]
    gray_small = cv2.resize(cv2.cvtColor(frame_bgr, cv2.COLOR_BGR2GRAY), (160, 90), interpolation=cv2.INTER_AREA).astype(np.float32)
    hsv = cv2.cvtColor(frame_bgr, cv2.COLOR_BGR2HSV)

    # 1. Visual motion
    vis_motion = 0.0
    if prev_gray is not None:
        vis_motion = float(np.mean(np.abs(gray_small - prev_gray)))

    # 2. True Killfeed Banner Detection (top-right strip x: 0.70..0.99, y: 0.04..0.30)
    # Valorant / CS2 / Apex killfeed bars have saturated cyan/teal ally + red/coral enemy + crisp white text
    kf_hsv = hsv[int(h * 0.04) : int(h * 0.30), int(w * 0.70) : int(w * 0.99)]
    h_ch, s_ch, v_ch = kf_hsv[:, :, 0], kf_hsv[:, :, 1], kf_hsv[:, :, 2]
    is_red = ((h_ch <= 11) | (h_ch >= 168)) & (s_ch >= 115) & (v_ch >= 120)
    is_cyan = (h_ch >= 75) & (h_ch <= 108) & (s_ch >= 95) & (v_ch >= 120)
    kf_banner_mask = (is_red | is_cyan).astype(np.float32)

    # Bottom-center kill-emblem burst zone (Valorant 1K/2K/3K/4K/Ace skull flash: x 0.42..0.58, y 0.73..0.88)
    emb_hsv = hsv[int(h * 0.73) : int(h * 0.88), int(w * 0.42) : int(w * 0.58)]
    eh, es, ev = emb_hsv[:, :, 0], emb_hsv[:, :, 1], emb_hsv[:, :, 2]
    emb_bright = (((eh <= 28) | (eh >= 160) | ((eh >= 75) & (eh <= 112))) & (es >= 110) & (ev >= 140)).astype(np.float32)

    kf_score = 0.0
    if prev_kf_mask is not None and prev_emblem is not None:
        # Reward NEWLY APPEARING colored killfeed pixels (not static UI or raw gray camera pan!)
        kf_new = np.maximum(0.0, kf_banner_mask - prev_kf_mask)
        # Check horizontal bar density: killfeed entries appear as dense horizontal bands, not scattered pixels
        row_density = np.mean(kf_new, axis=1)
        band_hits = float(np.sum(row_density > 0.06))
        kf_delta_score = float(np.mean(kf_new)) * 180.0 + band_hits * 0.45

        # Also reward simultaneous presence of BOTH cyan (ally) and red (enemy) in the killfeed strip
        both_colors = float(np.mean(is_red) > 0.008 and np.mean(is_cyan) > 0.008)
        emb_new = float(np.mean(np.maximum(0.0, emb_bright - prev_emblem))) * 160.0

        # Penalize full-screen scene cuts (menu transitions) so lobby transitions don't fake killfeed
        scene_cut_penalty = 0.25 if vis_motion > 42.0 else 1.0
        kf_score = (kf_delta_score + emb_new + both_colors * 1.2) * scene_cut_penalty

    # 3. In-Game vs Lobby/Menu HUD Detector (center-only ROIs to avoid corner streamer overlays!)
    # Active FPS gameplay has crisp score/agent strip at top-center AND ability/HP bar at bottom-center.
    bot_hud = frame_bgr[int(h * 0.90) : int(h * 0.98), int(w * 0.26) : int(w * 0.72)]
    bot_gray = cv2.cvtColor(bot_hud, cv2.COLOR_BGR2GRAY)
    bot_edges = cv2.Canny(bot_gray, 80, 180)
    bot_bright_ratio = float(np.mean(bot_gray > 190))
    bot_edge_ratio = float(np.mean(bot_edges > 0))

    top_hud = frame_bgr[int(h * 0.01) : int(h * 0.085), int(w * 0.33) : int(w * 0.67)]
    top_gray = cv2.cvtColor(top_hud, cv2.COLOR_BGR2GRAY)
    top_bright_ratio = float(np.mean(top_gray > 175))
    top_edges = cv2.Canny(top_gray, 70, 160)
    top_edge_ratio = float(np.mean(top_edges > 0))

    # Calibrated against real Valorant lobby vs in-game:
    # Lobby: top_edge ~0.005, bot_edge ~0.030 | In-Game: top_edge ~0.09-0.15, bot_edge ~0.12-0.16
    has_top_hud = (
        1.0 if (top_edge_ratio >= 0.065 and top_bright_ratio >= 0.012)
        else (0.5 if top_edge_ratio >= 0.038 else 0.0)
    )
    has_bot_hud = (
        1.0 if (bot_edge_ratio >= 0.075 and bot_bright_ratio >= 0.018)
        else (0.45 if (bot_edge_ratio >= 0.055 and bot_bright_ratio >= 0.015) else 0.0)
    )

    mean_luma = float(np.mean(gray_small))
    not_black = 0.0 if mean_luma < 14.0 else 1.0

    # Top-center score bar alone (e.g. spectating or alive) already confirms in-game (>0.55); both gives 1.0
    in_game_score = round(min(1.0, (0.60 * has_top_hud + 0.40 * has_bot_hud) * not_black), 3)
    return vis_motion, kf_score, in_game_score, gray_small, kf_banner_mask, emb_bright


def analyze_visual_signals(
    video_path: str | Path,
    duration: float,
    step_sec: float = 1.0,
    progress_cb: Optional[Callable[[float, str], None]] = None,
) -> tuple[list[float], list[float], list[float]]:
    """Fast sequential visual analysis measuring combat motion, HSV killfeed/kill-emblem bursts, and In-Game HUD mask."""
    ffmpeg = get_ffmpeg_path()
    actual_dur = max(duration, 1.0)
    # 1 fps for videos <= 35m, 0.5 fps (every 2s) for multi-hour VODs (fast sequential decode!)
    sample_stride_sec = 2.0 if actual_dur > 2100 else step_sec
    sample_fps = 1.0 / sample_stride_sec
    n_expected = max(1, int(math.ceil(actual_dur / sample_stride_sec)))
    frame_w, frame_h = 640, 360
    frame_bytes = frame_w * frame_h * 3

    visual_raw: list[float] = []
    killfeed_raw: list[float] = []
    in_game_raw: list[float] = []

    prev_gray: Optional[np.ndarray] = None
    prev_kf: Optional[np.ndarray] = None
    prev_emb: Optional[np.ndarray] = None

    # Prefer FFmpeg sequential pipe (5-8x faster than OpenCV random keyframe seeking on 2-hour H.264 VODs!)
    used_ffmpeg = False
    try:
        cmd = [
            ffmpeg,
            "-v",
            "error",
            "-i",
            str(video_path),
            "-vf",
            f"fps={sample_fps:.4f},scale={frame_w}:{frame_h}",
            "-f",
            "rawvideo",
            "-pix_fmt",
            "bgr24",
            "pipe:1",
        ]
        proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
        idx = 0
        try:
            assert proc.stdout is not None
            while True:
                buf = proc.stdout.read(frame_bytes)
                if not buf or len(buf) < frame_bytes:
                    break
                frame = np.frombuffer(buf, dtype=np.uint8).reshape((frame_h, frame_w, 3))
                vm, kf, ig, prev_gray, prev_kf, prev_emb = _score_frame_gaming_features(
                    frame, prev_gray, prev_kf, prev_emb
                )
                visual_raw.append(vm)
                killfeed_raw.append(kf)
                in_game_raw.append(ig)
                idx += 1
                if progress_cb and (idx % 25 == 0):
                    pct = min(98.0, (idx / max(n_expected, 1)) * 100.0)
                    t_sec = int(idx * sample_stride_sec)
                    progress_cb(pct, f"Analisis visual, HUD & killfeed: {t_sec}s / {int(actual_dur)}s")
        finally:
            try:
                proc.stdout.close()  # type: ignore[union-attr]
            except Exception:
                pass
            proc.wait(timeout=30)
        used_ffmpeg = len(visual_raw) > 0
    except Exception:
        used_ffmpeg = False

    # Fallback to OpenCV if FFmpeg pipe failed
    if not used_ffmpeg:
        cap = cv2.VideoCapture(str(video_path))
        if not cap.isOpened():
            n_bins = max(1, int(math.ceil(actual_dur / step_sec)))
            return [0.0] * n_bins, [0.0] * n_bins, [1.0] * n_bins
        fps = cap.get(cv2.CAP_PROP_FPS) or 30.0
        try:
            for i in range(n_expected):
                t_sec = min(actual_dur - 0.05, i * sample_stride_sec)
                cap.set(cv2.CAP_PROP_POS_FRAMES, max(0, int(t_sec * fps)))
                ok, frame = cap.read()
                if not ok or frame is None:
                    visual_raw.append(0.0)
                    killfeed_raw.append(0.0)
                    in_game_raw.append(0.5)
                    continue
                resized = cv2.resize(frame, (frame_w, frame_h), interpolation=cv2.INTER_AREA)
                vm, kf, ig, prev_gray, prev_kf, prev_emb = _score_frame_gaming_features(
                    resized, prev_gray, prev_kf, prev_emb
                )
                visual_raw.append(vm)
                killfeed_raw.append(kf)
                in_game_raw.append(ig)
                if progress_cb and (i % 15 == 0 or i == n_expected - 1):
                    pct = (i + 1) / n_expected * 100.0
                    progress_cb(pct, f"Analisis visual, HUD & killfeed: {int(t_sec)}s / {int(actual_dur)}s")
        finally:
            cap.release()

    if progress_cb:
        progress_cb(100.0, "Analisis visual, HUD & killfeed selesai.")

    # Smooth in_game_mask over a 5-sample window so brief flashes (like flashbangs/deaths) stay in-game
    ig_arr = np.array(in_game_raw, dtype=np.float32)
    if ig_arr.size >= 5:
        ig_smooth = np.convolve(ig_arr, np.ones(5, dtype=np.float32) / 5.0, mode="same")
    else:
        ig_smooth = ig_arr
    ig_list = [round(float(x), 3) for x in np.clip(ig_smooth, 0.0, 1.0)]

    # Suppress killfeed spikes that happen outside active gameplay (e.g. Lobby / Queue / Menu!)
    kf_arr = np.array(killfeed_raw, dtype=np.float32) * np.where(ig_smooth >= 0.35, 1.0, 0.08)
    vis_arr = np.array(visual_raw, dtype=np.float32) * np.where(ig_smooth >= 0.35, 1.0, 0.25)

    vis_norm = _normalize_scores(vis_arr)
    kf_norm = _normalize_scores(kf_arr)

    # Expand back to 1-second grid if stride was 2s
    target_len = max(1, int(math.ceil(actual_dur / step_sec)))
    if sample_stride_sec > step_sec and len(vis_norm) > 0:
        vis_exp = [vis_norm[min(len(vis_norm) - 1, int(i * step_sec / sample_stride_sec))] for i in range(target_len)]
        kf_exp = [kf_norm[min(len(kf_norm) - 1, int(i * step_sec / sample_stride_sec))] for i in range(target_len)]
        ig_exp = [ig_list[min(len(ig_list) - 1, int(i * step_sec / sample_stride_sec))] for i in range(target_len)]
        return vis_exp, kf_exp, ig_exp

    return vis_norm, kf_norm, ig_list


def analyze_signals(
    video_path: str | Path,
    duration: float,
    use_audio: bool = True,
    use_visual: bool = True,
    progress_cb: Optional[Callable[[float, str], None]] = None,
) -> SignalTimeline:
    n_bins = max(1, int(math.ceil(max(duration, 1.0))))
    audio = [0.0] * n_bins
    visual = [0.0] * n_bins
    killfeed = [0.0] * n_bins
    in_game = [1.0] * n_bins

    if use_audio:
        if progress_cb:
            progress_cb(10.0, "Mendeteksi lonjakan audio (teriakan, ketawa, hype)...")
        audio = analyze_audio_hype(video_path, duration, step_sec=1.0)

    if use_visual:
        def vis_cb(p: float, msg: str) -> None:
            if progress_cb:
                progress_cb(35.0 + p * 0.60, msg)

        visual, killfeed, in_game = analyze_visual_signals(video_path, duration, step_sec=1.0, progress_cb=vis_cb)

    length = max(len(audio), len(visual), len(killfeed), len(in_game), 1)
    audio = (audio + [0.0] * length)[:length]
    visual = (visual + [0.0] * length)[:length]
    killfeed = (killfeed + [0.0] * length)[:length]
    in_game = (in_game + [1.0] * length)[:length]

    # If the video actually has recognizable HUD (at least 15% of frames have in_game >= 0.5),
    # strongly downweight lobby/menu/queue screens so they NEVER get clipped as highlights!
    has_hud_signal = use_visual and (sum(1 for g in in_game if g >= 0.5) >= max(5, int(length * 0.12)))

    combined: list[float] = []
    for a, v, k, ig in zip(audio, visual, killfeed, in_game):
        if use_audio and use_visual:
            score = 0.45 * a + 0.15 * v + 0.40 * k
        elif use_audio:
            score = a
        elif use_visual:
            score = 0.30 * v + 0.70 * k
        else:
            score = 0.0
        if has_hud_signal and ig < 0.35:
            score *= 0.18  # Lobby / Queue / Menu penalty
        combined.append(round(min(1.0, score), 4))

    if progress_cb:
        progress_cb(100.0, "Analisis sinyal audio, HUD & killfeed selesai.")

    return SignalTimeline(
        step_sec=1.0,
        signal_version=CURRENT_SIGNAL_VERSION,
        audio_hype=audio,
        visual_activity=visual,
        killfeed_activity=killfeed,
        in_game_mask=in_game,
        combined_hype=combined,
    )


def find_sudden_reaction_spikes(
    signals: Optional[SignalTimeline],
    duration: float,
    threshold: float = 0.30,
) -> list[tuple[float, float, str]]:
    """Detect sudden energy jumps (quiet tension -> loud screaming/laughter/jumpscare/rage), skipping lobby."""
    if not signals or not signals.audio_hype or len(signals.audio_hype) < 3:
        return []

    ah = signals.audio_hype
    ig = signals.in_game_mask
    has_hud = bool(ig) and (sum(1 for x in ig if x >= 0.5) >= max(5, int(len(ig) * 0.12)))

    raw_spikes: list[tuple[float, float, float, str]] = []
    for i in range(1, len(ah)):
        if has_hud and i < len(ig) and ig[i] < 0.35:
            continue
        prev_min = min(ah[max(0, i - 2) : i])
        delta = ah[i] - prev_min
        if delta >= threshold and ah[i] >= 0.62:
            ts = float(i)
            label = "LOUD REACTION / SCREAM / LAUGHTER" if ah[i] >= 0.80 else "ENERGY SPIKE"
            raw_spikes.append((ah[i] + delta * 0.5, ts, round(delta, 2), label))

    # Sort by intensity first (so strongest reactions win, NOT earliest timestamps!)
    raw_spikes.sort(key=lambda x: x[0], reverse=True)
    chosen: list[tuple[float, float, str]] = []
    for _, ts, delta, label in raw_spikes:
        if not any(abs(ts - s[0]) < 12.0 for s in chosen):
            chosen.append((ts, delta, label))
    chosen.sort(key=lambda x: x[0])
    return chosen


def find_peak_timestamps(signals: Optional[SignalTimeline], duration: float, max_peaks: int = 12) -> list[float]:
    """Select well-spaced peak timestamps across the video (prioritizing in-game peaks & true intensity)."""
    if not signals or not signals.combined_hype:
        if duration <= 0:
            return [0.0]
        step = max(1.0, duration / max(max_peaks, 1))
        return [round(min(duration - 0.5, i * step + step * 0.5), 1) for i in range(min(max_peaks, max(1, int(duration))))]

    scores = signals.combined_hype
    # Avoid clamping min_gap too tightly on short clips or too widely on 2-hour VODs
    min_gap = max(15, min(90, int(duration / max(max_peaks * 1.8, 1))))
    ranked = sorted(range(len(scores)), key=lambda i: scores[i], reverse=True)
    chosen: list[int] = []
    for idx in ranked:
        if len(chosen) >= max_peaks:
            break
        if all(abs(idx - c) >= min_gap for c in chosen):
            chosen.append(idx)

    chosen.sort()
    return [float(c) for c in chosen]


def build_keyframe_contact_sheets(
    video_path: str | Path,
    timestamps: list[float],
    out_dir: Path,
    cols: int = 3,
    rows: int = 2,
    tile_size: tuple[int, int] = (384, 216),
) -> list[Path]:
    """Generate compact timestamp-labeled JPEG contact sheets for Gemini / Vision LLM inspection."""
    if not timestamps:
        return []

    out_dir.mkdir(parents=True, exist_ok=True)
    cap = cv2.VideoCapture(str(video_path))
    if not cap.isOpened():
        return []

    fps = cap.get(cv2.CAP_PROP_FPS) or 30.0
    per_sheet = cols * rows
    sheets: list[Path] = []
    tw, th = tile_size

    try:
        for s_idx in range(0, len(timestamps), per_sheet):
            batch = timestamps[s_idx : s_idx + per_sheet]
            canvas = Image.new("RGB", (cols * tw, rows * th), (12, 15, 22))
            draw = ImageDraw.Draw(canvas)

            for i, ts in enumerate(batch):
                cap.set(cv2.CAP_PROP_POS_FRAMES, max(0, int(ts * fps)))
                ok, frame = cap.read()
                if not ok or frame is None:
                    continue
                rgb = cv2.cvtColor(frame, cv2.COLOR_BGR2RGB)
                tile = Image.fromarray(rgb).resize((tw, th), Image.Resampling.BILINEAR)
                gx = (i % cols) * tw
                gy = (i // cols) * th
                canvas.paste(tile, (gx, gy))

                mins = int(ts // 60)
                secs = int(ts % 60)
                label = f"{mins:02d}:{secs:02d} ({int(ts)}s)"
                draw.rectangle([gx + 6, gy + 6, gx + 132, gy + 28], fill=(0, 0, 0))
                draw.text((gx + 12, gy + 11), label, fill=(34, 211, 238))

            sheet_path = out_dir / f"keyframes_sheet_{s_idx // per_sheet + 1}.jpg"
            canvas.save(sheet_path, format="JPEG", quality=82)
            sheets.append(sheet_path)
    finally:
        cap.release()

    return sheets


def build_candidate_storyboards(
    video_path: str | Path,
    candidates: list[dict],
    duration: float,
    out_dir: Path,
    frames_per_candidate: int = 6,
    tile_size: tuple[int, int] = (384, 216),
    max_sheets: int = 6,
) -> list[Path]:
    """Build multi-frame storyboard strips (6 sequential frames per candidate: Pre-Action -> Climax -> Reaction)
    so Gemini Vision can actually SEE whether each candidate is a real kill/clutch/funny play vs lobby/walking!
    Packs 2 candidates (12 frames = 3x4 grid) per contact sheet for crisp visual resolution and low token cost.
    """
    if not candidates:
        return []

    out_dir.mkdir(parents=True, exist_ok=True)
    # Clean old storyboard sheets
    for old in out_dir.glob("storyboard_*.jpg"):
        try:
            old.unlink()
        except Exception:
            pass

    cap = cv2.VideoCapture(str(video_path))
    if not cap.isOpened():
        return []

    fps = cap.get(cv2.CAP_PROP_FPS) or 30.0
    tw, th = tile_size
    cols = 3
    rows_per_cand = max(1, math.ceil(frames_per_candidate / cols))  # 2 rows of 3 frames = 6 frames per candidate
    cands_per_sheet = 2
    header_h = 30

    sheets: list[Path] = []
    max_cands = min(len(candidates), max_sheets * cands_per_sheet)

    try:
        for batch_start in range(0, max_cands, cands_per_sheet):
            batch = candidates[batch_start : batch_start + cands_per_sheet]
            sheet_h = len(batch) * (header_h + rows_per_cand * th)
            canvas = Image.new("RGB", (cols * tw, sheet_h), (10, 14, 22))
            draw = ImageDraw.Draw(canvas)

            for b_idx, cand in enumerate(batch):
                cand_num = cand["id"]
                ws = float(cand["window_start"])
                we = float(cand["window_end"])
                center = float(cand["peak_ts"])
                y_base = b_idx * (header_h + rows_per_cand * th)

                # Candidate header strip
                draw.rectangle([0, y_base, cols * tw, y_base + header_h], fill=(18, 28, 45))
                hdr_txt = (
                    f"KANDIDAT #{cand_num} | Window {ws:.0f}s - {we:.0f}s | Peak {center:.0f}s "
                    f"(Audio:{cand.get('audio_max', 0):.2f} Killfeed:{cand.get('killfeed_max', 0):.2f})"
                )
                draw.text((12, y_base + 8), hdr_txt, fill=(56, 232, 255))

                # Sample 6 sequential frames spanning Pre-Action -> Action -> Post-Reaction around peak
                span_s = max(0.0, center - 12.0)
                span_e = min(duration - 0.1, center + 10.0)
                if span_e <= span_s + 1.0:
                    span_s, span_e = ws, min(duration - 0.1, we)
                frame_times = [
                    round(span_s + (span_e - span_s) * (k / max(frames_per_candidate - 1, 1)), 1)
                    for k in range(frames_per_candidate)
                ]

                for f_idx, ts in enumerate(frame_times):
                    cap.set(cv2.CAP_PROP_POS_FRAMES, max(0, int(ts * fps)))
                    ok, frame = cap.read()
                    if not ok or frame is None:
                        continue
                    rgb = cv2.cvtColor(frame, cv2.COLOR_BGR2RGB)
                    tile = Image.fromarray(rgb).resize((tw, th), Image.Resampling.BILINEAR)
                    gx = (f_idx % cols) * tw
                    gy = y_base + header_h + (f_idx // cols) * th
                    canvas.paste(tile, (gx, gy))

                    mins = int(ts // 60)
                    secs = int(ts % 60)
                    badge = f"#{cand_num} {mins:02d}:{secs:02d} ({ts:.0f}s)"
                    draw.rectangle([gx + 6, gy + 6, gx + 158, gy + 28], fill=(0, 0, 0))
                    draw.text((gx + 11, gy + 11), badge, fill=(250, 230, 60))

            sheet_path = out_dir / f"storyboard_{len(sheets) + 1}.jpg"
            canvas.save(sheet_path, format="JPEG", quality=80)
            sheets.append(sheet_path)
    finally:
        cap.release()

    return sheets
