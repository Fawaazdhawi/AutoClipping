from __future__ import annotations

import base64
import json
import math
import re
import time
import uuid
from pathlib import Path
from typing import Any, Callable, Optional

import httpx
from PIL import Image

from app.models.schemas import (
    AnalysisConfig,
    ClipCandidate,
    ClipSegment,
    SignalTimeline,
    StyleBlueprint,
    TranscriptSegment,
    WordToken,
)
from app.services.proxy_builder import build_candidate_video_reel
from app.services.signal_analyzer import (
    build_candidate_storyboards,
    build_keyframe_contact_sheets,
    find_peak_timestamps,
    find_sudden_reaction_spikes,
)
from app.services.subtitle_engine import sync_edited_text_to_words

GAME_PROFILES: dict[str, str] = {
    "valorant": (
        "Game: VALORANT (tactical FPS). Fokus momen: Ace, 1vX Clutch, One-Tap/Headshot Flick, "
        "Operator shot, Wallbang, Spike defuse menegangkan, Ultimate combo, reaksi panik/teriak/ngakak, "
        "komunikasi tim kocak, atau momen fail/rage."
    ),
    "cs2": (
        "Game: Counter-Strike 2 / CS:GO (tactical FPS). Fokus momen: Ace, 1vX Clutch, AWP flick, "
        "Deagle one-tap, Spray transfer, Ninja defuse, Eco round comeback, reaksi hype/ketawa/rage."
    ),
    "apex": (
        "Game: Apex Legends (battle royale FPS). Fokus momen: Squad wipe, 1v3 clutch, Kraber headshot, "
        "movement gila, armor swap cepat, end-zone comeback, reaksi heboh/kocak."
    ),
    "general": (
        "Game: Gaming umum / Live Streaming. Fokus momen: aksi mekanik tinggi, comeback, clutch, "
        "jumpscare, momen kocak/ngakak, rage, atau reaksi ekspresif streamer."
    ),
}

VISION_MODEL_HINTS = ("vl", "vision", "llava", "gemma3", "minicpm", "moondream", "pixtral", "bakllava")


def is_vision_ollama_model(model_name: str) -> bool:
    low = (model_name or "").lower()
    return any(h in low for h in VISION_MODEL_HINTS)


def list_ollama_models(ollama_url: str) -> dict[str, Any]:
    base = ollama_url.rstrip("/")
    try:
        with httpx.Client(timeout=4.0) as client:
            resp = client.get(f"{base}/api/tags")
            resp.raise_for_status()
            data = resp.json()
            models = []
            for m in data.get("models", []):
                name = m.get("name", "")
                size_gb = round(float(m.get("size", 0)) / (1024**3), 2)
                models.append(
                    {
                        "name": name,
                        "size_gb": size_gb,
                        "vision": is_vision_ollama_model(name),
                    }
                )
            return {"online": True, "models": models, "error": None}
    except Exception as exc:
        return {
            "online": False,
            "models": [],
            "error": f"Ollama tidak merespons di {base} ({exc}). Pastikan Ollama aktif.",
        }


DEFAULT_GEMINI_MODEL = "gemini-3.8-flash"
EXCLUDED_GEMINI_MODEL_HINTS = (
    "embedding",
    "imagen",
    "veo",
    "tts",
    "audio",
    "aqa",
    "bisection",
    "robotics",
    "computer-use",
    "deep-research",
    "-image",
    "-live",
    "customtools",
)


def list_gemini_models(api_key: str) -> list[str]:
    """Fetch active generateContent-capable Gemini models available for this API key."""
    if not api_key or not api_key.strip():
        return []
    try:
        from google import genai  # type: ignore

        client = genai.Client(api_key=api_key.strip())
        found: list[str] = []
        for m in client.models.list():
            raw_name = getattr(m, "name", "") or ""
            short = raw_name.removeprefix("models/").strip()
            if not short.lower().startswith("gemini-"):
                continue
            low = short.lower()
            if any(bad in low for bad in EXCLUDED_GEMINI_MODEL_HINTS):
                continue
            actions = getattr(m, "supported_actions", None) or getattr(m, "supported_generation_methods", None)
            if actions and not any("generatecontent" in str(a).lower() for a in actions):
                continue
            if short not in found:
                found.append(short)

        # Sort so newest flash / pro models float to the top
        def _rank(name: str) -> tuple[int, str]:
            low = name.lower()
            if name == DEFAULT_GEMINI_MODEL:
                return (0, name)
            if "flash" in low and "lite" not in low and "exp" not in low:
                return (1, name)
            if "pro" in low and "exp" not in low:
                return (2, name)
            if "flash" in low:
                return (3, name)
            return (4, name)

        found.sort(key=lambda n: (_rank(n)[0], [-int(x) if x.isdigit() else 0 for x in re.split(r"(\d+)", n)], n))
        return found[:25]
    except Exception:
        return []


def test_gemini_connection(api_key: str, model_name: str = DEFAULT_GEMINI_MODEL) -> dict[str, Any]:
    if not api_key or not api_key.strip():
        return {"ok": False, "message": "Gemini API Key masih kosong.", "available_models": []}
    try:
        from google import genai  # type: ignore

        client = genai.Client(api_key=api_key.strip())
        available = list_gemini_models(api_key.strip())
        chosen = (model_name or DEFAULT_GEMINI_MODEL).strip()

        def _try_model(m_name: str) -> str:
            resp = client.models.generate_content(
                model=m_name,
                contents="Reply with OK only.",
            )
            return (resp.text or "").strip()

        try:
            txt = _try_model(chosen)
            return {
                "ok": True,
                "message": f"Terhubung ke {chosen}! Respons: {txt[:40]}",
                "resolved_model": chosen,
                "available_models": available,
            }
        except Exception as first_err:
            err_str = str(first_err)
            # If the requested model is retired/404, automatically retry with the newest available flash model!
            if "404" in err_str or "NOT_FOUND" in err_str or "no longer available" in err_str.lower():
                fallback_candidates = [DEFAULT_GEMINI_MODEL] + [
                    m for m in available if m != chosen and m != DEFAULT_GEMINI_MODEL
                ]
                for fb in fallback_candidates[:3]:
                    try:
                        txt = _try_model(fb)
                        return {
                            "ok": True,
                            "message": (
                                f"API Key valid! Model '{chosen}' sudah tidak tersedia, otomatis dialihkan ke "
                                f"{fb} (Respons: {txt[:30]}). Klik Simpan Pengaturan untuk menyimpan."
                            ),
                            "resolved_model": fb,
                            "available_models": available,
                        }
                    except Exception:
                        continue
            raise first_err
    except Exception as exc:
        return {
            "ok": False,
            "message": f"Gagal terhubung ke Gemini API: {exc}",
            "available_models": [],
        }


def _fmt_ts(sec: float) -> str:
    sec = max(0.0, sec)
    h = int(sec // 3600)
    m = int((sec % 3600) // 60)
    s = int(sec % 60)
    return f"{h:02d}:{m:02d}:{s:02d}" if h > 0 else f"{m:02d}:{s:02d}"


def _signal_max(arr: list[float], start: float, end: float) -> float:
    if not arr:
        return 0.0
    i0 = max(0, min(len(arr) - 1, int(start)))
    i1 = max(i0 + 1, min(len(arr), int(end) + 1))
    return round(max(arr[i0:i1]), 3)


def build_stitched_words(
    segments: list[ClipSegment],
    transition: str = "cut",
    transition_duration: float = 0.25,
) -> tuple[list[WordToken], str, float]:
    """Compute timeline-aligned word tokens and total duration for a multi-segment stitched video."""
    if not segments:
        return [], "", 0.0

    stitched_words: list[WordToken] = []
    text_parts: list[str] = []
    offset = 0.0
    prev_dur = 0.0

    for idx, seg in enumerate(segments):
        seg_dur = max(0.5, seg.end - seg.start)
        if idx > 0:
            if transition != "cut":
                ov = min(transition_duration, prev_dur * 0.35, seg_dur * 0.35)
                offset = max(0.0, offset + prev_dur - ov)
            else:
                offset += prev_dur

        seg_words = list(seg.subtitle_words)
        if seg.subtitle_text is not None:
            joined = " ".join(w.word for w in seg_words).strip()
            if seg.subtitle_text.strip() != joined:
                seg_words = sync_edited_text_to_words(seg.subtitle_text, seg_words, seg_dur)

        for w in seg_words:
            ws = round(offset + max(0.0, w.start), 3)
            we = round(offset + min(seg_dur, max(w.start + 0.04, w.end)), 3)
            stitched_words.append(WordToken(start=ws, end=we, word=w.word))

        seg_txt = (seg.subtitle_text or " ".join(w.word for w in seg_words)).strip()
        if seg_txt:
            text_parts.append(seg_txt)
        prev_dur = seg_dur

    total_dur = round(offset + prev_dur, 2)
    return stitched_words, " | ".join(text_parts), total_dur


GAMING_HYPE_KEYWORDS = (
    "clutch", "ace", "one tap", "one-tap", "flick", "headshot", "nice", "ulti",
    "defuse", "spike", "rata", "bantai", "mampus", "gila", "anjir", "anjing",
    "anjay", "bangsat", "sumpah", "kaget", "wkwk", "haha", "ngakak", "panik",
    "mati", "knock", "wipe", "nt", "gg", "ez", "bro", "tolong", "satu lagi",
    "last", "behind", "flank", "peek", "smoke", "plant", "rage",
)


def _parse_ts_seconds(val: Any, default: float = 0.0) -> Optional[float]:
    """Parse float seconds OR 'MM:SS' / 'HH:MM:SS' strings safely."""
    if val is None:
        return None
    if isinstance(val, (int, float)):
        return float(val)
    s = str(val).strip().lower().rstrip("s")
    if not s:
        return None
    try:
        return float(s)
    except ValueError:
        pass
    if ":" in s:
        parts = s.split(":")
        try:
            nums = [float(p) for p in parts]
            if len(nums) == 2:
                return nums[0] * 60.0 + nums[1]
            if len(nums) == 3:
                return nums[0] * 3600.0 + nums[1] * 60.0 + nums[2]
        except ValueError:
            return default
    return None


def _has_active_hud_mask(signals: Optional[SignalTimeline]) -> bool:
    if not signals or not signals.in_game_mask:
        return False
    ig = signals.in_game_mask
    return sum(1 for x in ig if x >= 0.5) >= max(5, int(len(ig) * 0.12))


def select_candidate_windows(
    transcript: list[TranscriptSegment],
    signals: Optional[SignalTimeline],
    duration: float,
    max_candidates: int = 12,
) -> list[dict[str, Any]]:
    """Stage 1 Candidate Finder:
    Fuse audio hype, sudden scream/laugh spikes, true HSV killfeed bursts, gaming excitement keywords,
    and In-Game HUD mask (strictly filtering out Lobby/Queue/Menu screens!) to locate the top K
    diverse event clusters across the ENTIRE VOD (early, mid, and late stream).
    """
    n_sec = max(1, int(math.ceil(max(duration, 1.0))))
    has_hud = _has_active_hud_mask(signals)
    ig_mask = signals.in_game_mask if (signals and signals.in_game_mask) else []

    # Build composite per-second interest score
    score = [0.0] * n_sec
    if signals and signals.combined_hype:
        for i in range(min(n_sec, len(signals.combined_hype))):
            score[i] = float(signals.combined_hype[i])

    # Boost sudden audio reaction bursts (screaming, laughter, jumpscares)
    if signals and signals.audio_hype:
        for ts, delta, _ in find_sudden_reaction_spikes(signals, duration, threshold=0.28):
            idx = max(0, min(n_sec - 1, int(round(ts))))
            for k in range(max(0, idx - 3), min(n_sec, idx + 4)):
                score[k] += 0.22 * min(1.0, delta * 1.5)

    # Boost gaming hype dialogue keywords (only in-game if HUD signal exists)
    for seg in transcript:
        low = (seg.text or "").lower()
        hits = sum(1 for kw in GAMING_HYPE_KEYWORDS if kw in low)
        if hits > 0:
            s_i = max(0, min(n_sec - 1, int(seg.start)))
            e_i = max(s_i + 1, min(n_sec, int(seg.end) + 1))
            boost = min(0.32, hits * 0.10)
            for k in range(s_i, e_i):
                score[k] += boost

    # Apply strict lobby/menu suppression if active gameplay HUD was detected in this video
    if has_hud:
        for i in range(min(n_sec, len(ig_mask))):
            if ig_mask[i] < 0.35:
                score[i] *= 0.10

    # Smooth over 5-second local neighborhood so multi-second teamfights beat 1-second glitches
    smoothed = list(score)
    if n_sec >= 5:
        for i in range(n_sec):
            lo = max(0, i - 2)
            hi = min(n_sec, i + 3)
            smoothed[i] = 0.65 * score[i] + 0.35 * (sum(score[lo:hi]) / (hi - lo))

    # Pick diverse well-spaced peaks across the entire VOD
    min_gap = max(20, min(90, int(duration / max(max_candidates * 1.8, 1))))
    ranked = sorted(range(n_sec), key=lambda i: smoothed[i], reverse=True)
    chosen_peaks: list[int] = []
    for idx in ranked:
        if len(chosen_peaks) >= max_candidates:
            break
        if has_hud and idx < len(ig_mask) and ig_mask[idx] < 0.35:
            continue
        if all(abs(idx - c) >= min_gap for c in chosen_peaks):
            chosen_peaks.append(idx)

    # Fallback if video was super short or all masked
    if not chosen_peaks:
        step = max(5.0, duration / max(min(max_candidates, 6) + 1, 2))
        chosen_peaks = [min(n_sec - 1, int((i + 1) * step)) for i in range(min(max_candidates, 6))]

    chosen_peaks.sort()

    candidates: list[dict[str, Any]] = []
    for c_idx, pk in enumerate(chosen_peaks, start=1):
        ws = max(0.0, float(pk) - 22.0)
        we = min(duration, float(pk) + 18.0)
        a_max = _signal_max(signals.audio_hype, ws, we) if signals else 0.0
        k_max = _signal_max(signals.killfeed_activity, ws, we) if signals else 0.0
        c_max = _signal_max(signals.combined_hype, ws, we) if signals else 0.0
        ig_avg = (
            round(
                sum(ig_mask[int(ws) : min(len(ig_mask), int(we) + 1)])
                / max(1, min(len(ig_mask), int(we) + 1) - int(ws)),
                2,
            )
            if ig_mask
            else 1.0
        )
        segs_in = [s for s in transcript if s.end >= ws and s.start <= we]
        candidates.append(
            {
                "id": c_idx,
                "peak_ts": float(pk),
                "window_start": round(ws, 1),
                "window_end": round(we, 1),
                "audio_max": a_max,
                "killfeed_max": k_max,
                "combined_max": c_max,
                "in_game_avg": ig_avg,
                "interest_score": round(smoothed[pk], 3),
                "segments": segs_in,
            }
        )
    return candidates


def _build_candidate_context(
    candidates: list[dict[str, Any]],
    transcript: list[TranscriptSegment],
    signals: Optional[SignalTimeline],
    duration: float,
    max_chars: int = 24000,
) -> str:
    """Format compact, high-signal Candidate Cards aligned with Multi-Frame Storyboards (safe for both Gemini & Ollama 8k ctx)."""
    # For short clips (<= 4 min & small transcript), send the full annotated transcript + candidate summary
    if duration <= 240.0 and len(transcript) <= 85:
        return _build_annotated_context(transcript, signals, duration, max_chars=max_chars)

    lines: list[str] = [
        f"=== DAFTAR {len(candidates)} KANDIDAT MOMEN IN-GAME TERBAIK (TERSEBAR DI SELURUH VIDEO {_fmt_ts(duration)}) ===",
        "Catatan: Setiap kandidat sudah difilter dari layar Lobby/Queue. Pilih yang paling seru/lucu/clutch berdasarkan dialog, skor sinyal, dan gambar storyboard (#1..#N).\n",
    ]
    per_cand_char_budget = max(350, (max_chars - 1200) // max(len(candidates), 1))

    for cand in candidates:
        cid = cand["id"]
        ws = cand["window_start"]
        we = cand["window_end"]
        pk = cand["peak_ts"]
        block: list[str] = [
            f"### KANDIDAT #{cid} | Rentang [{ws:.1f}s - {we:.1f}s] ({_fmt_ts(ws)} - {_fmt_ts(we)}) | Puncak: {pk:.1f}s "
            f"| AUDIO:{cand['audio_max']:.2f} | KILLFEED:{cand['killfeed_max']:.2f} | IN-GAME:{cand['in_game_avg']:.2f}"
        ]
        segs_in: list[TranscriptSegment] = cand.get("segments", [])
        if segs_in:
            used_c = 0
            for seg in segs_in:
                line = f"  [{seg.start:.1f}s - {seg.end:.1f}s] {seg.text}"
                if used_c + len(line) > per_cand_char_budget:
                    break
                block.append(line)
                used_c += len(line) + 1
        else:
            block.append("  (Tidak ada dialog jelas — murni reaksi/aksi visual & audio)")
        block.append("")
        lines.extend(block)

    text = "\n".join(lines)
    if len(text) > max_chars:
        text = text[:max_chars] + "\n... (dipadatkan agar pas context window)"
    return text


def _build_annotated_context(
    transcript: list[TranscriptSegment],
    signals: Optional[SignalTimeline],
    duration: float,
    max_chars: int = 26000,
) -> str:
    lines: list[str] = []

    # 1. Overlapping sliding window selection for long gaming replays (prevents teamfights cutting at edges)
    if transcript:
        if len(transcript) > 160 or duration > 360.0:
            win_size = 180.0
            step = 120.0
            n_windows = max(1, int(math.ceil(duration / step)))
            scored_windows: list[tuple[float, float, float]] = []

            for w_idx in range(n_windows):
                ws = w_idx * step
                we = min(duration, ws + win_size)
                if ws >= duration:
                    break
                a_h = _signal_max(signals.audio_hype, ws, we) if signals else 0.2
                k_a = _signal_max(signals.killfeed_activity, ws, we) if signals else 0.2
                c_h = _signal_max(signals.combined_hype, ws, we) if signals else 0.2
                segs_in_win = sum(1 for s in transcript if s.end >= ws and s.start <= we)
                win_score = c_h * 0.45 + a_h * 0.30 + k_a * 0.25 + min(0.15, segs_in_win * 0.01)
                scored_windows.append((win_score, ws, we))

            scored_windows.sort(key=lambda x: x[0], reverse=True)
            keep_indices: set[int] = set()
            for _, ws, we in scored_windows[:12]:
                for idx, seg in enumerate(transcript):
                    if seg.end >= ws and seg.start <= we:
                        keep_indices.add(idx)

            selected = [transcript[i] for i in sorted(keep_indices)]
        else:
            selected = transcript

        for seg in selected:
            a_hype = _signal_max(signals.audio_hype, seg.start, seg.end) if signals else 0.0
            k_act = _signal_max(signals.killfeed_activity, seg.start, seg.end) if signals else 0.0
            c_hype = _signal_max(signals.combined_hype, seg.start, seg.end) if signals else 0.0
            badge = ""
            if c_hype >= 0.65 or a_hype >= 0.72 or k_act >= 0.72:
                badge = f" [HYPE:{c_hype:.2f} AUDIO:{a_hype:.2f} KILLFEED:{k_act:.2f}]"
            lines.append(f"[{seg.start:.1f}s - {seg.end:.1f}s | {_fmt_ts(seg.start)}]{badge} {seg.text}")

    # 2. Sudden reaction bursts (screams, laughter, jumpscares, rage)
    if signals and signals.audio_hype:
        spikes = find_sudden_reaction_spikes(signals, duration, threshold=0.32)
        if spikes:
            lines.append("\n=== LONJAKAN REAKSI TERIAKAN / KETAWA / JUMPSCARE ===")
            for ts, delta, lbl in spikes[:15]:
                lines.append(f"- Detik {ts:.1f}s ({_fmt_ts(ts)}): {lbl} (lonjakan energi +{delta:.2f})")

    # 3. Peak signal highlights (combined audio + visual/killfeed peaks)
    if signals and signals.combined_hype:
        peaks = find_peak_timestamps(signals, duration, max_peaks=20)
        peak_lines = []
        for ts in peaks:
            w_start = max(0.0, ts - 5.0)
            w_end = min(duration, ts + 5.0)
            a_val = _signal_max(signals.audio_hype, w_start, w_end)
            v_val = _signal_max(signals.visual_activity, w_start, w_end)
            k_val = _signal_max(signals.killfeed_activity, w_start, w_end)
            c_val = _signal_max(signals.combined_hype, w_start, w_end)
            peak_lines.append(
                f"- Peak di {ts:.1f}s ({_fmt_ts(ts)}): combined={c_val:.2f}, audio_hype={a_val:.2f}, visual={v_val:.2f}, killfeed={k_val:.2f}"
            )
        if peak_lines:
            lines.append("\n=== RINGKASAN PUNCAK AUDIO & VISUAL/KILLFEED ===")
            lines.extend(peak_lines)

    text = "\n".join(lines)
    if len(text) > max_chars:
        text = text[:max_chars] + "\n... (dipotong karena durasi sangat panjang)"
    return text


def _build_style_blueprint_section(style_blueprint: Optional[StyleBlueprint]) -> str:
    if not style_blueprint:
        return ""
    crit = "\n".join(f"  - {c}" for c in style_blueprint.moment_criteria) if style_blueprint.moment_criteria else "  - Prioritaskan aksi kill nyata & reaksi kuat"
    rej = "\n".join(f"  - {r}" for r in style_blueprint.reject_criteria) if style_blueprint.reject_criteria else "  - Tolak spectate, jalan kaki, dan dead-air"
    return f"""
=== STANDAR REFERENSI TIKTOK AKTIF: "{style_blueprint.name}" ===
(WAJIB JADIKAN INI BENCHMARK UTAMA PENILAIAN & PEMOTONGAN!)
- Ringkasan Gaya Referensi: {style_blueprint.summary}
- Target Durasi Standar: {style_blueprint.target_clip_duration}
- Gaya Hook Pembuka: {style_blueprint.hook_style}
- Aturan Pacing & Cut: {style_blueprint.pacing_rules}
- Gaya Judul / Tone: {style_blueprint.title_hook_tone}
- Kriteria Wajib (Harus Cocok Standar Ini):
{crit}
- Alasan Tolak Keras (JANGAN PILIH JIKA ADA INI):
{rej}
- Instruksi Tambahan Standar: {style_blueprint.ai_prompt_instructions}
"""


def _build_curator_prompt(
    config: AnalysisConfig,
    duration: float,
    context_text: str,
    has_images: bool,
    has_video_reel: bool = False,
    style_blueprint: Optional[StyleBlueprint] = None,
) -> str:
    game_ctx = GAME_PROFILES.get(config.game, GAME_PROFILES["general"])
    style_section = _build_style_blueprint_section(style_blueprint)

    if has_video_reel:
        visual_note = (
            "PENTING — VERIFIKASI VIDEO + AUDIO ASLI (PROXY REEL BERSTEMPEL DETIK):\n"
            "Kamu diberikan **VIDEO + AUDIO ASLI** dari 8-10 kandidat momen terbaik yang disambung menjadi 1 video reel.\n"
            "Di POJOK KIRI ATAS VIDEO selalu tercetak stempel waktu VOD asli per detik: `KANDIDAT #X | VOD XXXXs (MM:SS)`.\n"
            "WAJIB TONTON VISUAL & DENGARKAN AUDIONYA DENGAN TELITI:\n"
            "1. **ANTI-SPECTATE (ATURAN MUTLAK):** Cek HUD & gameplay! Jika streamer SUDAH MATI dan sedang menonton teman (`SPECTATING` / nonton pemain lain defuse/nembak), WAJIB TOLAK KERAS!\n"
            "2. **WAJIB AKSI NYATA / SUARA NYATA:** Dengarkan suara tembakan, suara kill-chime Valorant, dan nada suara asli (ketawa ngakak / teriak / kaget / rage). JANGAN PERNAH pilih kandidat di mana pemain cuma diam tahan sudut, lari bawa pisau tanpa duel, buka TAB scoreboard, atau kalah duel biasa tanpa momen lucu!\n"
            "3. **POTONG PRESISI PER DETIK (NOL DEAD-AIR):** Baca angka `VOD XXXXs` tepat di pojok kiri atas video! Tetapkan `start` TEPAT 2-3 detik sebelum kontak musuh/tembakan pertama (atau setup lucu), dan `end` TEPAT 2-3 detik setelah kill terakhir / puncak tawa selesai. Buang semua detik jalan kaki kosong!"
        )
    elif has_images:
        visual_note = (
            "PENTING — VERIFIKASI VISUAL STORYBOARD MULTI-FRAME:\n"
            "Kamu diberikan gambar STORYBOARD 6-FRAME BERURUTAN untuk setiap KANDIDAT (#1, #2, dst.) dengan stempel detik tepat di pojok kiri atas tiap frame.\n"
            "- WAJIB periksa visual setiap kandidat: TOLAK KERAS kandidat jika gambar menunjukkan layar LOBBY / QUEUE / MENU / SPECTATING teman / cuma jalan kaki tanpa musuh.\n"
            "- PILIH kandidat yang visualnya nyata menunjukkan baku tembak POV sendiri, killfeed kanan-atas menyala, situasi clutch 1vX, flick/headshot, atau ekspresi facecam kaget/ngakak/teriak.\n"
            "- Gunakan stempel detik di frame storyboard untuk memotong `start` dan `end` SECARA KETAT (2-3 detik sebelum aksi/tembakan, berakhir 2-3 detik setelah kill/reaksi selesai — JANGAN sertakan jalan kaki kosong!)."
        )
    else:
        visual_note = "Gunakan daftar KANDIDAT IN-GAME, transkrip dialog, skor AUDIO (teriak/ketawa/reaksi), dan skor KILLFEED untuk memilih momen paling viral dan memotong `start`/`end` secara ketat."

    retention_arc_rules = f"""POLA RETENSI GAMING WAJIB (GAMING RETENTION ARC):
Setiap klip HARUS memiliki 3 fase berurutan:
1. PRE-ACTION SETUP / CALLOUT (2-3 detik): Konteks singkat tepat sebelum tembakan/aksi dimulai.
2. ACTION / CLIMAX: Puncak duel mekanik tinggi POV PEMAIN SENDIRI (1vX Clutch menang, Ace, Multi-kill, One-Tap Flick, Jumpscare, atau Blunder Kocak).
3. IMMEDIATE POST-PLAY REACTION: Reaksi spontan streamer sesaat setelah duel selesai (teriakan heboh, ngakak, gebrak meja, rage, atau "GG/NT").

LARANGAN KERAS:
- DILARANG memilih momen saat streamer sudah mati / SPECTATING teman!
- DILARANG memilih momen jalan kaki santai, tahan sudut tanpa tembak-menembak, buka TAB scoreboard, looting, afk, atau lobby!{style_section}"""

    if config.clips_per_video > 1:
        n_seg = config.clips_per_video
        if config.compilation_structure == "hook_then_highlights":
            structure_rules = f"""STRUKTUR WAJIB SETIAP 1 VIDEO ({n_seg} KLIP/SEGMEN DISAMBUNG):
- Segmen #1 (`role: "hook"`): WAJIB momen HOOK PEMBUKA yang LUCU, HEBOH, KOCAK, PANIK, atau REAKSI TERTAWA/TERIAK (durasi singkat 4 sampai {config.hook_max_duration} detik) supaya penonton langsung berhenti scroll!
- Segmen #2 sampai #{n_seg} (`role: "highlight"`): {n_seg - 1} momen KEREN / MEKANIK TINGGI (clutch 1vX, multi-kill, ace, headshot flick, spray transfer, defuse epic)."""
        elif config.compilation_structure == "funny_compilation":
            structure_rules = f"""STRUKTUR WAJIB SETIAP 1 VIDEO ({n_seg} KLIP/SEGMEN DISAMBUNG):
- Segmen #1 (`role: "hook"`): Momen paling kocak/heboh sebagai pembuka (4 sampai {config.hook_max_duration} detik).
- Segmen #2 sampai #{n_seg} (`role: "funny"`): {n_seg - 1} momen lucu, ngakak, rage, atau blunder kocak lainnya."""
        else:
            structure_rules = f"""STRUKTUR WAJIB SETIAP 1 VIDEO ({n_seg} KLIP/SEGMEN DISAMBUNG):
- Semua {n_seg} segmen (`role: "highlight"`): Momen paling keren/mekanik tinggi (clutch, multi-kill, ace, flick) disusun makin epic dari awal sampai akhir."""

        return f"""Kamu adalah editor video viral spesialis KOMPILASI HIGHLIGHT GAMING untuk TikTok, YouTube Shorts, dan Instagram Reels.

{game_ctx}
Total durasi video sumber: {duration:.1f} detik ({_fmt_ts(duration)}).
Permintaan spesifik user: "{config.prompt}"
Target jumlah VIDEO output: {config.clip_count} video.
Target jumlah KLIP/SEGMEN di dalam setiap 1 video: tepat {n_seg} segmen berbeda yang akan disambung jadi 1 video utuh!
Target total durasi gabungan per 1 video: antara {config.min_duration} sampai {config.max_duration} detik.
{visual_note}

{retention_arc_rules}

{structure_rules}

ATURAN PENTING:
1. Setiap segmen di dalam satu video (maupun antar video) HARUS berasal dari timestamp berbeda (jangan tumpang tindih/ulang momen yang sama).
2. Semua `start` dan `end` HARUS berupa angka detik (float) di rentang 0 sampai {duration:.1f}, dengan `end > start + 3`.
3. Buat `title` yang punchy & viral (Bahasa Indonesia gaya gamer, maks 65 karakter), `hook` singkat (3-5 kata kapital), `category` ("1vX Clutch" | "Funny Fail" | "Rage / Jumpscare" | "Mechanical Play" | "Squad Banter"), `reason`, `score` viralitas (0-100), dan `tags`.
4. WAJIB kembalikan HANYA JSON valid persis seperti struktur ini:

{{
  "clips": [
    {{
      "title": "<Judul viral untuk video kompilasi ini, maks 65 karakter>",
      "hook": "<Hook singkat 3-5 kata kapital>",
      "category": "1vX Clutch",
      "reason": "<Penjelasan alur Hook + Highlight video ini>",
      "score": 94,
      "tags": ["{config.game}", "gamingindo", "shorts", "tiktokgaming"],
      "segments": [
        {{
          "role": "hook",
          "label": "HOOK HEBOH",
          "start": 10.0,
          "end": 17.5,
          "reason": "<Kenapa cocok jadi pembuka lucu/heboh>"
        }},
        {{
          "role": "highlight",
          "label": "CLUTCH / MULTI-KILL",
          "start": 125.0,
          "end": 141.0,
          "reason": "<Aksi keren yang terjadi di segmen ini>"
        }}
      ]
    }}
  ]
}}

DATA TRANSKRIP & SINYAL VIDEO:
{context_text}
"""

    return f"""Kamu adalah editor video profesional spesialis klip pendek gaming viral untuk TikTok, YouTube Shorts, dan Instagram Reels.

{game_ctx}
Total durasi video sumber: {duration:.1f} detik ({_fmt_ts(duration)}).
Permintaan spesifik user: "{config.prompt}"
Target jumlah klip: {config.clip_count} klip terbaik (jangan overlap/tumpang tindih).
Aturan durasi per klip: minimal {config.min_duration} detik, maksimal {config.max_duration} detik (target punchy 15-50 detik).
{visual_note}

{retention_arc_rules}

ATURAN PENTING:
1. Pilihlah momen yang memenuhi GAMING RETENTION ARC (Setup 2-4s -> Climax -> Reaction).
2. Semua nilai `start` dan `end` HARUS dalam angka detik (float) di rentang 0 sampai {duration:.1f}.
3. Buat `title` yang punchy & menarik untuk TikTok/Shorts (Bahasa Indonesia santai gaya gamer, maks 65 karakter).
4. Buat `hook` singkat (3-6 kata) untuk teks pembuka, `category` ("1vX Clutch" | "Funny Fail" | "Rage / Jumpscare" | "Mechanical Play" | "Squad Banter"), `reason` singkat mengapa momen ini layak viral, `score` viralitas 0-100, dan `tags` (3-5 hashtag tanpa #).
5. WAJIB kembalikan HANYA JSON valid dengan struktur persis berikut (tanpa penjelasan di luar JSON):

{{
  "clips": [
    {{
      "start": 12.5,
      "end": 42.0,
      "title": "<Judul viral punchy Bahasa Indonesia sesuai isi klip ini, maks 65 karakter>",
      "hook": "<Hook singkat 3-5 kata huruf kapital>",
      "category": "1vX Clutch",
      "reason": "<Alasan kenapa momen ini viral berdasarkan Setup -> Climax -> Reaction>",
      "score": 92,
      "tags": ["{config.game}", "gamingindo", "shorts", "tiktokgaming"]
    }}
  ]
}}

DATA TRANSKRIP & SINYAL VIDEO:
{context_text}
"""


def _extract_json_payload(raw_text: str) -> dict[str, Any]:
    cleaned = raw_text.strip()
    if cleaned.startswith("```"):
        cleaned = re.sub(r"^```(?:json)?\s*", "", cleaned, flags=re.IGNORECASE)
        cleaned = re.sub(r"\s*```$", "", cleaned)

    try:
        parsed = json.loads(cleaned)
        if isinstance(parsed, list):
            return {"clips": parsed}
        if isinstance(parsed, dict):
            if "clips" not in parsed:
                for alt_key in ("videos", "highlights", "results", "moments", "segments"):
                    if isinstance(parsed.get(alt_key), list):
                        return {"clips": parsed[alt_key]}
            return parsed
    except json.JSONDecodeError:
        pass

    m_obj = re.search(r"\{[\s\S]*\}", cleaned)
    if m_obj:
        try:
            parsed = json.loads(m_obj.group(0))
            if isinstance(parsed, dict) and "clips" not in parsed:
                for alt_key in ("videos", "highlights", "results", "moments", "segments"):
                    if isinstance(parsed.get(alt_key), list):
                        return {"clips": parsed[alt_key]}
            return parsed
        except json.JSONDecodeError:
            pass
    m_arr = re.search(r"\[[\s\S]*\]", cleaned)
    if m_arr:
        try:
            return {"clips": json.loads(m_arr.group(0))}
        except json.JSONDecodeError:
            pass
    raise ValueError(f"AI tidak mengembalikan format JSON yang valid: {cleaned[:260]}")


def _is_transient_gemini_error(err_s: str) -> bool:
    low = err_s.lower()
    return any(
        tok in low
        for tok in (
            "503",
            "unavailable",
            "high demand",
            "overloaded",
            "429",
            "resource_exhausted",
            "rate limit",
            "500",
            "internal",
            "deadline_exceeded",
            "404",
            "not_found",
            "no longer available",
        )
    )


def _call_gemini(
    api_key: str,
    model_name: str,
    prompt: str,
    image_paths: list[Path],
    progress_cb: Optional[Callable[[float, str], None]] = None,
    video_reel_path: Optional[Path] = None,
) -> dict[str, Any]:
    if not api_key or not api_key.strip():
        raise ValueError("Gemini API Key belum diisi. Masukkan API key di Pengaturan AI terlebih dahulu.")

    from google import genai  # type: ignore
    from google.genai import types  # type: ignore

    client = genai.Client(api_key=api_key.strip())
    contents: list[Any] = [prompt]
    opened_imgs: list[Image.Image] = []
    uploaded_video_file: Any = None
    try:
        if video_reel_path and video_reel_path.exists() and video_reel_path.stat().st_size > 1024:
            v_size = video_reel_path.stat().st_size
            if v_size <= 17 * 1024 * 1024:
                # Instant inline MP4 bytes (no File API latency!)
                contents.append(types.Part.from_bytes(data=video_reel_path.read_bytes(), mime_type="video/mp4"))
            else:
                if progress_cb:
                    progress_cb(42.0, f"Mengunggah video proxy ({v_size / (1024 * 1024):.1f} MB) ke Gemini Video...")
                f_obj = client.files.upload(file=str(video_reel_path))
                for _ in range(45):
                    st = getattr(getattr(f_obj, "state", None), "name", None) or str(getattr(f_obj, "state", ""))
                    if "ACTIVE" in st.upper():
                        break
                    if "FAILED" in st.upper():
                        raise RuntimeError("Gemini gagal memproses upload video proxy.")
                    time.sleep(1.5)
                    f_obj = client.files.get(name=f_obj.name)
                uploaded_video_file = f_obj
                contents.append(f_obj)
        else:
            for img_path in image_paths[:6]:
                if img_path.exists():
                    im = Image.open(img_path)
                    opened_imgs.append(im)
                    contents.append(im)

        target_model = (model_name or DEFAULT_GEMINI_MODEL).strip()
        gen_cfg = types.GenerateContentConfig(
            response_mime_type="application/json",
            temperature=0.35,
        )

        def _invoke(m_name: str) -> dict[str, Any]:
            resp = client.models.generate_content(
                model=m_name,
                contents=contents,
                config=gen_cfg,
            )
            data = _extract_json_payload(resp.text or "")
            data["_used_model"] = m_name
            return data

        # Attempt 1 (+ 1 short retry on transient 503/429 high-demand spike)
        last_err: Optional[Exception] = None
        for attempt in range(2):
            try:
                return _invoke(target_model)
            except Exception as err:
                last_err = err
                err_s = str(err)
                is_404 = "404" in err_s or "NOT_FOUND" in err_s or "no longer available" in err_s.lower()
                if is_404 or not _is_transient_gemini_error(err_s):
                    break
                if attempt == 0:
                    if progress_cb:
                        progress_cb(52.0, f"Server {target_model} sedang padat (503), mencoba ulang otomatis dalam 3 detik...")
                    time.sleep(3.0)

        # Automatic fallback to healthy alternative Gemini Flash/Pro models on 503/429/404
        if last_err is not None and _is_transient_gemini_error(str(last_err)):
            available = list_gemini_models(api_key.strip())
            preferred = [
                m
                for m in ([DEFAULT_GEMINI_MODEL, "gemini-3.7-flash", "gemini-3.6-flash", "gemini-3.5-flash", "gemini-flash-latest", "gemini-pro-latest"] + available)
                if m != target_model and (not available or m in available)
            ]
            # Deduplicate preserving order
            seen: set[str] = set()
            fallbacks: list[str] = []
            for m in preferred:
                if m not in seen:
                    seen.add(m)
                    fallbacks.append(m)

            for fb_idx, fb in enumerate(fallbacks[:4]):
                try:
                    if progress_cb:
                        progress_cb(58.0 + fb_idx * 4.0, f"Model {target_model} sedang padat, otomatis beralih ke {fb}...")
                    return _invoke(fb)
                except Exception as fb_err:
                    last_err = fb_err
                    continue

        if last_err is not None:
            raise last_err
        raise RuntimeError("Gagal menghubungi Gemini API.")
    finally:
        for im in opened_imgs:
            try:
                im.close()
            except Exception:
                pass
        if uploaded_video_file is not None:
            try:
                client.files.delete(name=uploaded_video_file.name)
            except Exception:
                pass


def _call_ollama(
    ollama_url: str,
    model_name: str,
    prompt: str,
    image_paths: list[Path],
) -> dict[str, Any]:
    base = ollama_url.rstrip("/")
    user_msg: dict[str, Any] = {"role": "user", "content": prompt}

    if image_paths and is_vision_ollama_model(model_name):
        encoded: list[str] = []
        for p in image_paths[:2]:
            if p.exists():
                encoded.append(base64.b64encode(p.read_bytes()).decode("ascii"))
        if encoded:
            user_msg["images"] = encoded

    payload = {
        "model": model_name,
        "messages": [
            {
                "role": "system",
                "content": "You are a precise gaming video editor. Always reply with valid JSON matching the requested schema.",
            },
            user_msg,
        ],
        "format": "json",
        "stream": False,
        "options": {"temperature": 0.35, "num_ctx": 8192},
    }

    try:
        with httpx.Client(timeout=240.0) as client:
            resp = client.post(f"{base}/api/chat", json=payload)
            if resp.status_code == 404:
                raise RuntimeError(
                    f"Model Ollama '{model_name}' belum terpasang. Jalankan 'ollama pull {model_name}' atau pilih model lain di UI."
                )
            resp.raise_for_status()
            data = resp.json()
            content = data.get("message", {}).get("content", "")
            return _extract_json_payload(content)
    except httpx.ConnectError as exc:
        raise RuntimeError(
            f"Tidak bisa terhubung ke Ollama di {base}. Pastikan aplikasi Ollama sedang berjalan."
        ) from exc


def extract_words_for_range(
    transcript: list[TranscriptSegment],
    start: float,
    end: float,
) -> tuple[list[WordToken], str]:
    words: list[WordToken] = []
    for seg in transcript:
        if seg.end < start - 0.1 or seg.start > end + 0.1:
            continue
        for w in seg.words:
            if w.end >= start and w.start <= end:
                rel_s = max(0.0, round(w.start - start, 3))
                rel_e = max(rel_s + 0.05, round(min(end, w.end) - start, 3))
                words.append(WordToken(start=rel_s, end=rel_e, word=w.word))
    text = " ".join(w.word for w in words).strip()
    return words, text


def smart_snap_gaming_boundaries(
    start: float,
    end: float,
    transcript: list[TranscriptSegment],
    duration: float,
    signals: Optional[SignalTimeline] = None,
    pre_roll_pad: float = 0.40,
    post_roll_pad: float = 0.50,
) -> tuple[float, float]:
    """Snap clip boundaries to natural speech/audio pause boundaries with gaming pre/post buffers."""
    if duration <= 0:
        return max(0.0, start), max(0.0, end)

    start = max(0.0, min(duration - 1.0, start))
    end = max(start + 2.0, min(duration, end))

    if not transcript:
        return round(start, 2), round(end, 2)

    all_words = [w for seg in transcript for w in seg.words]
    if not all_words:
        return round(start, 2), round(end, 2)

    # 1. Snap start: never cut mid-word; add pre_roll_pad before callout starts
    best_start = start
    for w in all_words:
        if w.start <= start <= w.end:
            best_start = max(0.0, w.start - pre_roll_pad)
            break
        elif abs(w.start - start) < 0.65 and w.start >= start:
            best_start = max(0.0, w.start - pre_roll_pad)
            break
        elif abs(w.end - start) < 0.35 and w.end <= start:
            best_start = min(duration, w.end + 0.08)
            break

    # 2. Snap end: never cut mid-sentence or mid-scream; add post_roll_pad after reaction
    best_end = end
    for w in all_words:
        if w.start <= end <= w.end:
            best_end = min(duration, w.end + post_roll_pad)
            break
        elif abs(w.end - end) < 0.75 and w.end <= end:
            best_end = min(duration, w.end + post_roll_pad)
            break

    # 3. Audio energy drop-off check: if still loud screaming/hype at best_end, extend slightly
    if signals and signals.audio_hype:
        end_sec = int(round(best_end))
        if end_sec < len(signals.audio_hype) and signals.audio_hype[end_sec] > 0.65:
            for fwd in range(1, 3):
                chk = end_sec + fwd
                if chk < len(signals.audio_hype) and signals.audio_hype[chk] < 0.52:
                    best_end = min(duration, float(chk) + 0.2)
                    break

    best_start = max(0.0, min(duration - 2.0, best_start))
    best_end = max(best_start + 2.0, min(duration, best_end))
    return round(best_start, 2), round(best_end, 2)


# Backwards-compatible alias
_snap_to_word_boundaries = smart_snap_gaming_boundaries


def _find_top_peaks_from_array(arr: list[float], duration: float, count: int, min_gap: int = 8) -> list[float]:
    if not arr:
        step = max(2.0, duration / max(count + 1, 2))
        return [round(min(duration - 1.0, (i + 1) * step), 1) for i in range(count)]
    ranked = sorted(range(len(arr)), key=lambda i: arr[i], reverse=True)
    chosen: list[int] = []
    for idx in ranked:
        if len(chosen) >= count:
            break
        if all(abs(idx - c) >= min_gap for c in chosen):
            chosen.append(idx)
    return [float(c) for c in chosen]


def _fallback_clips_from_signals(
    signals: Optional[SignalTimeline],
    transcript: list[TranscriptSegment],
    config: AnalysisConfig,
    duration: float,
    reason_prefix: str = "Deteksi otomatis dari puncak audio & visual",
) -> list[ClipCandidate]:
    # Filter out lobby/menu peaks when active in-game HUD was detected
    has_hud = _has_active_hud_mask(signals)
    ig_mask = signals.in_game_mask if (signals and signals.in_game_mask) else []

    def _masked(arr: list[float]) -> list[float]:
        if not arr or not has_hud:
            return arr
        return [val * (1.0 if (i < len(ig_mask) and ig_mask[i] >= 0.35) else 0.08) for i, val in enumerate(arr)]

    if config.clips_per_video > 1:
        n_seg = config.clips_per_video
        needed = config.clip_count * n_seg
        min_gap = max(18, min(90, int(duration / max(needed + 2, 4))))

        audio_peaks = _find_top_peaks_from_array(
            _masked(signals.audio_hype) if signals else [], duration, count=max(config.clip_count * 3, 6), min_gap=min_gap
        )
        action_peaks = _find_top_peaks_from_array(
            _masked(signals.killfeed_activity if (signals and any(signals.killfeed_activity)) else (signals.combined_hype if signals else [])),
            duration,
            count=max(needed * 3, 10),
            min_gap=min_gap,
        )

        # Keep segment durations punchy (Hook 4-8s, Highlights 12-22s — NEVER bloated 60s segments!)
        hook_len = min(8.0, float(config.hook_max_duration), max(3.5, duration / max(n_seg + 1, 2)))
        rem_budget = max(8.0 * max(1, n_seg - 1), min(float(config.max_duration), 50.0) - hook_len)
        hl_len = min(22.0, max(10.0, rem_budget / max(1, n_seg - 1)), max(4.0, duration / max(n_seg, 1)))

        used_ranges: list[tuple[float, float]] = []
        clips: list[ClipCandidate] = []

        def claim_window(center: float, length: float) -> Optional[tuple[float, float]]:
            s = max(0.0, center - length * 0.45)
            e = min(duration, s + length)
            s = max(0.0, e - length)
            s, e = smart_snap_gaming_boundaries(s, e, transcript, duration, signals=signals)
            if e - s < 2.0:
                return None
            if any(max(0.0, min(e, ue) - max(s, us)) > (e - s) * 0.5 for us, ue in used_ranges):
                return None
            used_ranges.append((s, e))
            return round(s, 2), round(e, 2)

        for v_idx in range(config.clip_count):
            segs: list[ClipSegment] = []

            # Segmen 1: Hook (audio hype peak)
            hook_rng = None
            for pk in audio_peaks:
                hook_rng = claim_window(pk, hook_len)
                if hook_rng:
                    break
            if not hook_rng:
                hook_rng = claim_window(min(duration - 1.0, (v_idx + 0.5) * (duration / max(config.clip_count, 1))), hook_len)
            if hook_rng:
                w_toks, w_txt = extract_words_for_range(transcript, hook_rng[0], hook_rng[1])
                role1 = "highlight" if config.compilation_structure == "highlights_only" else "hook"
                segs.append(
                    ClipSegment(
                        id=uuid.uuid4().hex[:8],
                        role=role1,  # type: ignore[arg-type]
                        label="HOOK HEBOH" if role1 == "hook" else "HIGHLIGHT #1",
                        start=hook_rng[0],
                        end=hook_rng[1],
                        reason="Puncak reaksi audio tertinggi sebagai hook pembuka.",
                        subtitle_words=w_toks,
                        subtitle_text=w_txt,
                    )
                )

            # Segmen 2..N: Highlights
            for h_i in range(n_seg - 1):
                hl_rng = None
                for pk in action_peaks:
                    hl_rng = claim_window(pk, hl_len)
                    if hl_rng:
                        break
                if not hl_rng:
                    # Fallback evenly spaced chunk
                    fallback_center = min(duration - 1.0, ((v_idx * n_seg + h_i + 1) / max(needed + 1, 2)) * duration)
                    hl_rng = claim_window(fallback_center, hl_len)
                if hl_rng:
                    w_toks, w_txt = extract_words_for_range(transcript, hl_rng[0], hl_rng[1])
                    role_n = "funny" if config.compilation_structure == "funny_compilation" else "highlight"
                    segs.append(
                        ClipSegment(
                            id=uuid.uuid4().hex[:8],
                            role=role_n,  # type: ignore[arg-type]
                            label=f"LUCU #{h_i + 1}" if role_n == "funny" else f"HIGHLIGHT #{h_i + 1}",
                            start=hl_rng[0],
                            end=hl_rng[1],
                            reason="Puncak aksi visual/killfeed & audio.",
                            subtitle_words=w_toks,
                            subtitle_text=w_txt,
                        )
                    )

            if not segs:
                continue

            stitched_words, stitched_text, total_dur = build_stitched_words(
                segs, transition=config.transition, transition_duration=0.25
            )
            a_h = max((_signal_max(signals.audio_hype, sg.start, sg.end) for sg in segs), default=0.5) if signals else 0.5
            v_h = max((_signal_max(signals.killfeed_activity, sg.start, sg.end) for sg in segs), default=0.5) if signals else 0.5
            score = int(min(97, max(68, round((0.55 * a_h + 0.45 * v_h) * 100))))

            clips.append(
                ClipCandidate(
                    id=uuid.uuid4().hex[:10],
                    title=f"Kompilasi {len(segs)} Klip Gaming #{v_idx + 1}",
                    hook="HOOK + HIGHLIGHT!",
                    reason=f"{reason_prefix} ({len(segs)} segmen disambung, total {total_dur:.0f}d).",
                    score=score,
                    tags=[config.game, "kompilasi", "gamingindo", "shorts"],
                    start=segs[0].start,
                    end=round(segs[0].start + total_dur, 2),
                    segments=segs,
                    transition=config.transition,
                    transition_duration=0.25,
                    audio_hype=a_h,
                    visual_activity=v_h,
                    subtitle_words=stitched_words,
                    subtitle_text=stitched_text,
                )
            )
        return clips

    # Single-clip fallback
    target_len = min(duration, max(float(config.min_duration), min(float(config.max_duration), 30.0)))
    if duration <= config.max_duration:
        peaks = [duration / 2.0]
    else:
        peaks = find_peak_timestamps(signals, duration, max_peaks=config.clip_count)

    clips: list[ClipCandidate] = []
    for idx, pk in enumerate(peaks[: config.clip_count]):
        half = target_len / 2.0
        s = max(0.0, pk - half * 0.65)
        e = min(duration, s + target_len)
        s = max(0.0, e - target_len)
        s, e = smart_snap_gaming_boundaries(s, e, transcript, duration, signals=signals)

        if any(max(0.0, min(e, c.end) - max(s, c.start)) > (e - s) * 0.45 for c in clips):
            continue

        words, sub_text = extract_words_for_range(transcript, s, e)
        a_h = _signal_max(signals.audio_hype, s, e) if signals else 0.5
        v_h = _signal_max(signals.killfeed_activity, s, e) if signals else 0.5
        score = int(min(96, max(62, round((0.55 * a_h + 0.45 * v_h) * 100))))

        clips.append(
            ClipCandidate(
                id=uuid.uuid4().hex[:10],
                title=f"Highlight Gaming #{idx + 1} ({_fmt_ts(s)})",
                hook=f"MOMEN HYPE #{idx + 1}",
                reason=f"{reason_prefix} (Audio {int(a_h * 100)}%, Visual/Killfeed {int(v_h * 100)}%).",
                score=score,
                tags=[config.game, "gaming", "autoclipping", "shorts"],
                start=round(s, 2),
                end=round(e, 2),
                audio_hype=a_h,
                visual_activity=v_h,
                subtitle_words=words,
                subtitle_text=sub_text,
            )
        )
    return clips


def _parse_multi_clip_item(
    item: dict[str, Any],
    idx: int,
    config: AnalysisConfig,
    duration: float,
    transcript: list[TranscriptSegment],
    signals: Optional[SignalTimeline],
) -> Optional[ClipCandidate]:
    raw_segs = item.get("segments")
    if not isinstance(raw_segs, list) or len(raw_segs) == 0:
        return None

    parsed_segs: list[ClipSegment] = []
    max_per_seg = min(26.0, max(8.0, float(config.max_duration) / max(1, config.clips_per_video - 0.5)))

    for s_idx, rs in enumerate(raw_segs[: config.clips_per_video]):
        if not isinstance(rs, dict):
            continue
        s_raw = _parse_ts_seconds(rs.get("start") if "start" in rs else rs.get("start_time"))
        e_raw = _parse_ts_seconds(rs.get("end") if "end" in rs else rs.get("end_time"))
        if s_raw is None:
            continue
        s = s_raw
        e = e_raw if e_raw is not None else (s + 12.0)

        s = max(0.0, min(duration - 1.5, s))
        e = max(s + 2.0, min(duration, e))

        role_raw = str(rs.get("role") or "").lower().strip()
        if role_raw not in ("hook", "highlight", "funny", "clip"):
            if s_idx == 0 and config.compilation_structure != "highlights_only":
                role_raw = "hook"
            elif config.compilation_structure == "funny_compilation":
                role_raw = "funny"
            else:
                role_raw = "highlight"

        if role_raw == "hook" and (e - s) > config.hook_max_duration:
            e = min(duration, s + config.hook_max_duration)
        elif (e - s) > max_per_seg * 1.4:
            e = min(duration, s + max_per_seg * 1.4)

        s, e = smart_snap_gaming_boundaries(s, e, transcript, duration, signals=signals)
        if e - s < 2.0:
            continue

        # Skip overlapping segments inside the same compilation video
        if any(max(0.0, min(e, ex.end) - max(s, ex.start)) > (e - s) * 0.5 for ex in parsed_segs):
            continue

        w_toks, w_txt = extract_words_for_range(transcript, s, e)
        default_lbl = (
            "HOOK LUCU/HEBOH"
            if role_raw == "hook"
            else (f"LUCU #{s_idx}" if role_raw == "funny" else f"HIGHLIGHT #{s_idx if parsed_segs else 1}")
        )
        parsed_segs.append(
            ClipSegment(
                id=uuid.uuid4().hex[:8],
                role=role_raw,  # type: ignore[arg-type]
                label=str(rs.get("label") or default_lbl)[:36],
                start=round(s, 2),
                end=round(e, 2),
                reason=str(rs.get("reason") or "")[:180],
                subtitle_words=w_toks,
                subtitle_text=w_txt,
            )
        )

    if not parsed_segs:
        return None

    stitched_words, stitched_text, total_dur = build_stitched_words(
        parsed_segs, transition=config.transition, transition_duration=0.25
    )
    a_h = max((_signal_max(signals.audio_hype, sg.start, sg.end) for sg in parsed_segs), default=0.0) if signals else 0.0
    v_h = max((_signal_max(signals.killfeed_activity, sg.start, sg.end) for sg in parsed_segs), default=0.0) if signals else 0.0
    raw_tags = item.get("tags", [])
    tags = [str(t).lstrip("#").strip() for t in raw_tags if str(t).strip()][:6] if isinstance(raw_tags, list) else []

    return ClipCandidate(
        id=uuid.uuid4().hex[:10],
        title=str(item.get("title") or f"Kompilasi {len(parsed_segs)} Klip Gaming #{idx + 1}")[:90],
        hook=str(item.get("hook") or "")[:60],
        reason=str(item.get("reason") or f"Video kompilasi {len(parsed_segs)} klip (Hook + Highlights).")[:240],
        score=max(0, min(100, int(item.get("score") or 88))),
        tags=tags or [config.game, "kompilasi", "gamingindo", "shorts"],
        start=parsed_segs[0].start,
        end=round(parsed_segs[0].start + total_dur, 2),
        segments=parsed_segs,
        transition=config.transition,
        transition_duration=0.25,
        audio_hype=a_h,
        visual_activity=v_h,
        subtitle_words=stitched_words,
        subtitle_text=stitched_text,
    )


def curate_clips(
    video_path: Path,
    work_dir: Path,
    duration: float,
    transcript: list[TranscriptSegment],
    signals: Optional[SignalTimeline],
    config: AnalysisConfig,
    gemini_api_key: str,
    ollama_url: str,
    progress_cb: Optional[Callable[[float, str], None]] = None,
    style_blueprint: Optional[StyleBlueprint] = None,
    has_audio: bool = True,
) -> tuple[list[ClipCandidate], str]:
    """2-Stage Hybrid Gaming Curation:
    Stage 1: Fuse Audio + HSV Killfeed + In-Game HUD Mask + Hype Keywords to select top diverse candidates.
    Stage 2:
      - Gemini API: Build ONE timestamped 360p Video+Audio Proxy Reel of top candidates so Gemini ACTUALLY
        WATCHES & HEARS gunfights, kill chimes, laughs, and POV vs Spectate (with Storyboard JPEG fallback!).
      - Local Ollama: Compact safe-context Candidate Cards (<10.5k chars) aligned with optional style blueprint.
    """
    is_gemini = config.ai_provider == "gemini"
    max_cands = 10 if is_gemini else 10
    if progress_cb:
        progress_cb(10.0, "Tahap 1: Menyaring kandidat momen in-game terbaik di seluruh video...")

    candidates = select_candidate_windows(transcript, signals, duration, max_candidates=max_cands)

    sheet_paths: list[Path] = []
    video_reel_path: Optional[Path] = None
    reel_map: list[dict[str, Any]] = []

    if is_gemini and config.use_visual_analysis:
        if progress_cb:
            progress_cb(20.0, f"Tahap 2: Merangkai Video+Audio Proxy Reel ({min(len(candidates), 8)} kandidat) agar Gemini menonton & mendengar langsung...")
        video_reel_path, reel_map = build_candidate_video_reel(
            video_path=video_path,
            candidates=candidates,
            duration=duration,
            out_dir=work_dir / "keyframes",
            has_audio=has_audio,
            max_candidates=8,
            window_before=16.0,
            window_after=14.0,
            fps=10,
        )
        # Fallback to 6-frame storyboards if proxy video reel failed
        if not video_reel_path:
            if progress_cb:
                progress_cb(28.0, "Fallback ke storyboard multi-frame untuk verifikasi visual Gemini...")
            sheet_paths = build_candidate_storyboards(
                video_path=video_path,
                candidates=candidates,
                duration=duration,
                out_dir=work_dir / "keyframes",
                frames_per_candidate=6,
                max_sheets=6,
            )
    elif config.use_visual_analysis and config.ai_provider == "local" and is_vision_ollama_model(config.model_name):
        if progress_cb:
            progress_cb(22.0, "Tahap 2: Mengekstrak storyboard multi-frame untuk Ollama Vision...")
        sheet_paths = build_candidate_storyboards(
            video_path=video_path,
            candidates=candidates,
            duration=duration,
            out_dir=work_dir / "keyframes",
            frames_per_candidate=6,
            max_sheets=2,
        )

    # Safe context character budget: Ollama qwen2.5:7b has num_ctx=8192 -> keep prompt well under ~3.2k tokens!
    ctx_budget = 24000 if is_gemini else 10500
    active_cands = candidates[: len(reel_map)] if reel_map else candidates
    context_text = _build_candidate_context(active_cands, transcript, signals, duration, max_chars=ctx_budget)

    if reel_map:
        map_lines = ["\n=== PETA WAKTU VIDEO PROXY REEL -> DETIK VOD ASLI ==="]
        for rm in reel_map:
            map_lines.append(
                f"- KANDIDAT #{rm['id']}: Reel {_fmt_ts(rm['reel_start'])}-{_fmt_ts(rm['reel_end'])} "
                f"= VOD ASLI {rm['vod_start']:.1f}s - {rm['vod_end']:.1f}s ({_fmt_ts(rm['vod_start'])} - {_fmt_ts(rm['vod_end'])})"
            )
        context_text = "\n".join(map_lines) + "\n\n" + context_text

    prompt = _build_curator_prompt(
        config,
        duration,
        context_text,
        has_images=bool(sheet_paths),
        has_video_reel=bool(video_reel_path),
        style_blueprint=style_blueprint,
    )

    ai_source_label = ""
    raw_clips: list[dict[str, Any]] = []

    if is_gemini:
        model = config.model_name or DEFAULT_GEMINI_MODEL
        mode_tag = "Video+Audio" if video_reel_path else ("Vision 2-Stage" if sheet_paths else "API")
        style_tag = f" + Standar '{style_blueprint.name}'" if style_blueprint else ""
        ai_source_label = f"Gemini {mode_tag} ({model}){style_tag}"
        if progress_cb:
            reel_mb = f" ({video_reel_path.stat().st_size / (1024 * 1024):.1f} MB)" if video_reel_path else ""
            progress_cb(45.0, f"Gemini sedang menonton & mendengar {len(active_cands)} kandidat{reel_mb}...")
        payload = _call_gemini(
            gemini_api_key,
            model,
            prompt,
            sheet_paths,
            progress_cb=progress_cb,
            video_reel_path=video_reel_path,
        )
        used_m = payload.get("_used_model") if isinstance(payload, dict) else None
        if used_m and used_m != model:
            ai_source_label = f"Gemini {mode_tag} ({used_m}){style_tag}"
        raw_clips = payload.get("clips", []) if isinstance(payload, dict) else []
    else:
        model = config.model_name or "qwen2.5:7b"
        style_tag = f" + Standar '{style_blueprint.name}'" if style_blueprint else ""
        ai_source_label = f"Local AI Ollama ({model}){style_tag}"
        if progress_cb:
            progress_cb(45.0, f"Menganalisis {len(active_cands)} kandidat dengan {ai_source_label}...")
        payload = _call_ollama(ollama_url, model, prompt, sheet_paths)
        raw_clips = payload.get("clips", []) if isinstance(payload, dict) else []

    if progress_cb:
        progress_cb(80.0, "Merapikan timestamp klip & menyinkronkan subtitle per kata...")

    clips: list[ClipCandidate] = []
    min_d = min(float(config.min_duration), max(3.0, duration))
    max_d = min(float(config.max_duration), max(min_d, duration))
    has_hud = _has_active_hud_mask(signals)

    if config.clips_per_video > 1:
        for idx, item in enumerate(raw_clips):
            if not isinstance(item, dict):
                continue
            cand = _parse_multi_clip_item(item, idx, config, duration, transcript, signals)
            if cand:
                clips.append(cand)
            if len(clips) >= config.clip_count:
                break
    else:
        for item in raw_clips:
            if not isinstance(item, dict):
                continue
            s_raw = _parse_ts_seconds(item.get("start") if "start" in item else item.get("start_time"))
            e_raw = _parse_ts_seconds(item.get("end") if "end" in item else item.get("end_time"))
            if s_raw is None:
                continue
            s = s_raw
            e = e_raw if e_raw is not None else (s + min_d)

            s = max(0.0, min(duration - 1.0, s))
            e = max(s + 2.0, min(duration, e))

            # Reject clips that are purely lobby/queue when active HUD was detected
            if has_hud and signals and signals.in_game_mask:
                ig_slice = signals.in_game_mask[int(s) : min(len(signals.in_game_mask), int(e) + 1)]
                if ig_slice and (sum(ig_slice) / len(ig_slice)) < 0.25:
                    continue

            clip_len = e - s
            if clip_len < min_d and duration >= min_d:
                pad = (min_d - clip_len) / 2.0
                s = max(0.0, s - pad)
                e = min(duration, s + min_d)
                s = max(0.0, e - min_d)
            elif clip_len > max_d:
                e = s + max_d

            s, e = smart_snap_gaming_boundaries(s, e, transcript, duration, signals=signals)
            if e - s < 2.0:
                continue

            if any(max(0.0, min(e, c.end) - max(s, c.start)) > (e - s) * 0.5 for c in clips):
                continue

            words, sub_text = extract_words_for_range(transcript, s, e)
            a_h = _signal_max(signals.audio_hype, s, e) if signals else 0.0
            v_h = _signal_max(signals.killfeed_activity, s, e) if signals else 0.0
            raw_tags = item.get("tags", [])
            tags = [str(t).lstrip("#").strip() for t in raw_tags if str(t).strip()][:6] if isinstance(raw_tags, list) else []

            clips.append(
                ClipCandidate(
                    id=uuid.uuid4().hex[:10],
                    title=str(item.get("title") or f"Gaming Clip #{len(clips) + 1}")[:90],
                    hook=str(item.get("hook") or "")[:60],
                    reason=str(item.get("reason") or "Dipilih oleh AI berdasarkan momen terbaik.")[:240],
                    score=max(0, min(100, int(item.get("score") or 85))),
                    tags=tags or [config.game, "gaming", "shorts"],
                    start=round(s, 2),
                    end=round(e, 2),
                    audio_hype=a_h,
                    visual_activity=v_h,
                    subtitle_words=words,
                    subtitle_text=sub_text,
                )
            )
            if len(clips) >= config.clip_count:
                break

    if not clips:
        clips = _fallback_clips_from_signals(
            signals,
            transcript,
            config,
            duration,
            reason_prefix=f"Fallback puncak sinyal ({ai_source_label} tidak menemukan dialog cukup)",
        )
        ai_source_label += " + Signal Fallback"

    clips.sort(key=lambda c: c.score, reverse=True)
    if progress_cb:
        progress_cb(100.0, f"Selesai! Ditemukan {len(clips)} video terbaik via {ai_source_label}.")
    return clips, ai_source_label
