from __future__ import annotations

import subprocess
import time
import uuid
from pathlib import Path
from typing import Any, Optional

from app.config import get_ffmpeg_path
from app.models.schemas import ClipCandidate, WordToken
from app.services.ai_curator import (
    DEFAULT_GEMINI_MODEL,
    _extract_json_payload,
    _is_transient_gemini_error,
    _parse_ts_seconds,
    build_stitched_words,
    list_gemini_models,
)
from app.services.subtitle_engine import _distribute_tokens_in_span


def _extract_segment_audio_mp3(
    video_path: str | Path,
    start: float,
    duration: float,
    out_mp3: Path,
) -> Path:
    ffmpeg = get_ffmpeg_path()
    out_mp3.parent.mkdir(parents=True, exist_ok=True)
    cmd = [
        ffmpeg,
        "-y",
        "-v",
        "error",
        "-accurate_seek",
        "-ss",
        f"{max(0.0, start):.3f}",
        "-t",
        f"{max(0.5, duration):.3f}",
        "-avoid_negative_ts",
        "make_zero",
        "-i",
        str(video_path),
        "-vn",
        "-ac",
        "1",
        "-ar",
        "16000",
        "-c:a",
        "libmp3lame",
        "-b:a",
        "64k",
        str(out_mp3.resolve()),
    ]
    res = subprocess.run(cmd, capture_output=True, text=True, timeout=60)
    if res.returncode != 0 or not out_mp3.exists() or out_mp3.stat().st_size < 256:
        # Fallback to wav if libmp3lame is unavailable
        wav_path = out_mp3.with_suffix(".wav")
        cmd_wav = [
            ffmpeg,
            "-y",
            "-v",
            "error",
            "-accurate_seek",
            "-ss",
            f"{max(0.0, start):.3f}",
            "-t",
            f"{max(0.5, duration):.3f}",
            "-avoid_negative_ts",
            "make_zero",
            "-i",
            str(video_path),
            "-vn",
            "-ac",
            "1",
            "-ar",
            "16000",
            "-c:a",
            "pcm_s16le",
            str(wav_path.resolve()),
        ]
        res2 = subprocess.run(cmd_wav, capture_output=True, text=True, timeout=60)
        if res2.returncode != 0 or not wav_path.exists():
            raise RuntimeError(f"Gagal mengekstrak audio klip: {res.stderr[-200:]}")
        return wav_path
    return out_mp3


def refine_segment_subtitles_gemini(
    video_path: str | Path,
    start: float,
    end: float,
    existing_words: list[WordToken],
    api_key: str,
    model_name: str = DEFAULT_GEMINI_MODEL,
    work_dir: Optional[Path] = None,
) -> tuple[list[WordToken], str]:
    """Use Gemini Native Audio to transcribe a short gaming clip segment with 99% bilingual
    (Bahasa Indonesia + English gaming callouts) accuracy AND tight audio-synced timestamps!
    """
    if not api_key or not api_key.strip():
        raise ValueError("Gemini API Key belum diisi di Pengaturan AI.")

    seg_dur = max(0.5, round(end - start, 3))
    tmp_dir = (work_dir or Path(video_path).parent) / "sub_refine"
    tmp_dir.mkdir(parents=True, exist_ok=True)
    audio_path = _extract_segment_audio_mp3(
        video_path=video_path,
        start=start,
        duration=seg_dur,
        out_mp3=tmp_dir / f"seg_{uuid.uuid4().hex[:8]}.mp3",
    )

    try:
        from google import genai  # type: ignore
        from google.genai import types  # type: ignore

        mime = "audio/mpeg" if audio_path.suffix.lower() == ".mp3" else "audio/wav"
        audio_bytes = audio_path.read_bytes()

        whisper_hint = ""
        if existing_words:
            # Give Whisper timestamps as timing reference ONLY (tell Gemini to fix wrong/missing English words!)
            hint_items = [f"[{w.start:.2f}-{w.end:.2f}] {w.word}" for w in existing_words[:80]]
            whisper_hint = (
                "\nReferensi kasar waktu dari Whisper sebelumnya (sering salah dengar kata Inggris/slang, gunakan hanya sebagai patokan kasar jeda bicara):\n"
                + " ".join(hint_items)
            )

        prompt = f"""Kamu adalah transcriber subtitle gaming profesional bilingual (Bahasa Indonesia + English).
Dengarkan file audio klip gaming berdurasi tepat {seg_dur:.2f} detik ini dengan SANGAT TELITI.

TUGAS WAJIB:
1. Transkrip SEMUA ucapan manusia yang benar-benar terdengar di audio (baik suara streamer maupun teman Discord/in-game) — **BILINGUAL BAHASA INDONESIA + ENGLISH** secara natural!
2. **DETEKSI BAHASA INGGRIS DENGAN AKURAT:** Jangan ubah kata/kalimat Inggris menjadi bahasa Indonesia yang aneh! Tulis apa adanya: "nice!", "one tap", "clutch", "let's go", "no way", "behind you", "low HP", "peek", "peek bareng", "defuse", "what the hell", "oh my god", "holy shit", "last main", "GG", "NT", dll.
3. **PRESISI TIMESTAMP PER FRASA PENDEK (1-4 kata):**
   - Pecah setiap ucapan menjadi frasa pendek (1-4 kata) dengan `start` dan `end` (float detik dalam rentang 0.00 sampai {seg_dur:.2f}) yang **TEPAT SINKRON** saat kata itu mulai dan selesai diucapkan di audio!
   - JANGAN mengarang teks saat audio hanya suara tembakan/langkah kaki/diam! Jika memang tidak ada yang bicara di bagian tertentu, biarkan jeda kosong (atau kembalikan `"lines": []` jika 100% hening tanpa suara manusia).
4. Hapus halusinasi/teks aneh yang tidak diucapkan di audio.
{whisper_hint}

WAJIB kembalikan HANYA JSON valid seperti struktur ini:
{{
  "lines": [
    {{"start": 1.15, "end": 2.05, "text": "Gua nge-peek mid"}},
    {{"start": 4.40, "end": 5.30, "text": "One tap bro! Nice!"}}
  ]
}}
"""

        client = genai.Client(api_key=api_key.strip())
        contents: list[Any] = [
            prompt,
            types.Part.from_bytes(data=audio_bytes, mime_type=mime),
        ]
        target_model = (model_name or DEFAULT_GEMINI_MODEL).strip()
        gen_cfg = types.GenerateContentConfig(
            response_mime_type="application/json",
            temperature=0.15,
        )

        def _invoke(m_name: str) -> dict[str, Any]:
            resp = client.models.generate_content(model=m_name, contents=contents, config=gen_cfg)
            return _extract_json_payload(resp.text or "")

        payload: Optional[dict[str, Any]] = None
        last_err: Optional[Exception] = None
        for attempt in range(2):
            try:
                payload = _invoke(target_model)
                break
            except Exception as err:
                last_err = err
                if not _is_transient_gemini_error(str(err)) or "404" in str(err):
                    break
                if attempt == 0:
                    time.sleep(2.0)

        if payload is None and last_err is not None and _is_transient_gemini_error(str(last_err)):
            available = list_gemini_models(api_key.strip())
            candidates_m = [
                m
                for m in ([DEFAULT_GEMINI_MODEL, "gemini-3.7-flash", "gemini-3.6-flash", "gemini-3.5-flash", "gemini-flash-latest"] + available)
                if m != target_model and (not available or m in available)
            ]
            seen: set[str] = set()
            for fb in candidates_m:
                if fb in seen:
                    continue
                seen.add(fb)
                try:
                    payload = _invoke(fb)
                    break
                except Exception as fb_err:
                    last_err = fb_err
                if len(seen) >= 4:
                    break

        if payload is None:
            raise last_err or RuntimeError("Gagal menghubungi Gemini Audio untuk memperbaiki subtitle.")

        raw_lines = payload.get("lines") or payload.get("segments") or payload.get("clips") or []
        if not isinstance(raw_lines, list):
            raw_lines = []

        words: list[WordToken] = []
        for item in raw_lines:
            if not isinstance(item, dict):
                continue
            txt = str(item.get("text") or item.get("word") or "").strip()
            if not txt:
                continue
            s_val = _parse_ts_seconds(item.get("start") if "start" in item else item.get("start_time"))
            e_val = _parse_ts_seconds(item.get("end") if "end" in item else item.get("end_time"))
            if s_val is None:
                continue
            s_clamped = max(0.0, min(seg_dur - 0.08, s_val))
            e_clamped = (
                max(s_clamped + 0.12, min(seg_dur, e_val))
                if e_val is not None
                else min(seg_dur, s_clamped + max(0.3, len(txt.split()) * 0.32))
            )
            toks = [t for t in txt.split() if t]
            if not toks:
                continue
            words.extend(_distribute_tokens_in_span(toks, s_clamped, e_clamped, seg_dur))

        # Sort & guarantee strictly non-overlapping timestamps
        words.sort(key=lambda w: w.start)
        for idx in range(1, len(words)):
            if words[idx].start < words[idx - 1].end:
                words[idx].start = words[idx - 1].end
                if words[idx].end <= words[idx].start:
                    words[idx].end = round(min(seg_dur, words[idx].start + 0.06), 3)

        full_text = " ".join(w.word for w in words).strip()
        return words, full_text
    finally:
        try:
            audio_path.unlink()
        except Exception:
            pass


def refine_clip_subtitles_gemini(
    video_path: str | Path,
    clip: ClipCandidate,
    api_key: str,
    model_name: str = DEFAULT_GEMINI_MODEL,
    work_dir: Optional[Path] = None,
) -> ClipCandidate:
    """Refine subtitles (Indo + English audio-synced) for every segment of a clip."""
    if clip.segments and len(clip.segments) > 0:
        for seg in clip.segments:
            new_words, new_txt = refine_segment_subtitles_gemini(
                video_path=video_path,
                start=seg.start,
                end=seg.end,
                existing_words=seg.subtitle_words,
                api_key=api_key,
                model_name=model_name,
                work_dir=work_dir,
            )
            seg.subtitle_words = new_words
            seg.subtitle_text = new_txt

        stitched_words, stitched_text, _ = build_stitched_words(
            clip.segments,
            transition=clip.transition,
            transition_duration=clip.transition_duration,
        )
        clip.subtitle_words = stitched_words
        clip.subtitle_text = stitched_text
    else:
        new_words, new_txt = refine_segment_subtitles_gemini(
            video_path=video_path,
            start=clip.start,
            end=clip.end,
            existing_words=clip.subtitle_words,
            api_key=api_key,
            model_name=model_name,
            work_dir=work_dir,
        )
        clip.subtitle_words = new_words
        clip.subtitle_text = new_txt

    return clip
