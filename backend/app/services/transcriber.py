from __future__ import annotations

import re
import subprocess
import threading
import wave
from pathlib import Path
from typing import Callable, Optional

import numpy as np

from app.config import detect_hardware, get_ffmpeg_path, setup_cuda_dll_paths
from app.models.schemas import TranscriptSegment, WordToken

_MODEL_LOCK = threading.Lock()
_MODEL_CACHE: dict[tuple[str, str], object] = {}

GAMING_INITIAL_PROMPT = (
    "Percakapan live stream gaming campur Bahasa Indonesia dan English (Valorant, CS2, Apex): "
    "Gua nge-peek mid, nice try bro! Dia one tap gua, anjir gila! Clutch 1v3, let's go, sheesh, no way! "
    "Behind you, low HP, one shot, spike planted, defuse bro, smoke heaven, flash site A, push site B, "
    "flank, rotasi, ulti, headshot flick, ace, wipe, knock, revive, heal, GG, NT, ez, what the hell, oh my god, nice!"
)

# Common phonetic mishearings in Indonesian + English code-switched gaming voice comms
GAMING_SLANG_REPLACEMENTS: dict[str, str] = {
    "klat": "clutch",
    "klats": "clutch",
    "kelat": "clutch",
    "klatch": "clutch",
    "klet": "clutch",
    "enti": "NT",
    "en ti": "NT",
    "gege": "GG",
    "ge ge": "GG",
    "jiji": "GG",
    "ji ji": "GG",
    "ggwp": "GGWP",
    "nok": "knock",
    "dinok": "di-knock",
    "di nok": "di-knock",
    "waip": "wipe",
    "ultah": "ulti",
    "flek": "flick",
    "flik": "flick",
    "defus": "defuse",
    "dipus": "defuse",
    "ngepik": "nge-peek",
    "ngopik": "nge-peek",
    "pik": "peek",
    "pik barang": "peek bareng",
    "diwantap": "di-one tap",
    "wantap": "one tap",
    "wan tap": "one tap",
    "nais": "nice",
    "lesgo": "let's go",
    "smok": "smoke",
    "plen": "plant",
    "revip": "revive",
    "rotas": "rotasi",
}


def polish_gaming_words(words: list[WordToken]) -> list[WordToken]:
    """Correct phonetic gaming slang/callout misspellings strictly preserving word timestamps."""
    if not words:
        return []

    polished: list[WordToken] = []
    i = 0
    n = len(words)
    while i < n:
        w = words[i]
        raw = w.word.strip()
        low = raw.lower().strip(".,!?:;\"'()[]{}")

        # Check two-word callouts (e.g., "en ti" -> "NT", "ge ge" -> "GG")
        if i + 1 < n:
            next_w = words[i + 1]
            next_low = next_w.word.strip().lower().strip(".,!?:;\"'()[]{}")
            pair = f"{low} {next_low}"
            if pair in GAMING_SLANG_REPLACEMENTS:
                replacement = GAMING_SLANG_REPLACEMENTS[pair]
                # Keep both tokens so timing doesn't shift, but format cleanly
                polished.append(WordToken(start=w.start, end=w.end, word=replacement))
                polished.append(WordToken(start=next_w.start, end=next_w.end, word=""))
                i += 2
                continue

        # Single word replacement
        if low in GAMING_SLANG_REPLACEMENTS:
            rep = GAMING_SLANG_REPLACEMENTS[low]
            # Preserve trailing punctuation
            punct = ""
            m = re.search(r"[.,!?:;]+$", raw)
            if m:
                punct = m.group(0)
            polished.append(WordToken(start=w.start, end=w.end, word=f"{rep}{punct}"))
        else:
            polished.append(WordToken(start=w.start, end=w.end, word=w.word))
        i += 1

    # Filter out empty tokens while preserving order
    return [t for t in polished if t.word]


def polish_gaming_transcript(segments: list[TranscriptSegment]) -> list[TranscriptSegment]:
    """Run slang polish across all transcript segments while strictly keeping all timing intact."""
    result: list[TranscriptSegment] = []
    for seg in segments:
        new_words = polish_gaming_words(seg.words)
        new_text = " ".join(w.word for w in new_words).strip() or seg.text
        result.append(
            TranscriptSegment(
                start=seg.start,
                end=seg.end,
                text=new_text,
                words=new_words,
            )
        )
    return result


def extract_audio_wav(video_path: str | Path, out_wav: str | Path) -> Path:
    ffmpeg = get_ffmpeg_path()
    out = Path(out_wav)
    out.parent.mkdir(parents=True, exist_ok=True)
    cmd = [
        ffmpeg,
        "-y",
        "-i",
        str(video_path),
        "-vn",
        "-ac",
        "1",
        "-ar",
        "16000",
        "-c:a",
        "pcm_s16le",
        str(out),
    ]
    res = subprocess.run(cmd, capture_output=True, text=True, timeout=600)
    if res.returncode != 0 or not out.exists():
        raise RuntimeError(f"Gagal mengekstrak audio dari video: {res.stderr[-400:]}")
    return out


def _get_whisper_model(model_size: str, progress_cb: Optional[Callable[[float, str], None]] = None):
    setup_cuda_dll_paths()
    from faster_whisper import WhisperModel  # type: ignore

    hw = detect_hardware()
    preferred_device = "cuda" if hw.get("cuda_available") else "cpu"

    with _MODEL_LOCK:
        cache_key = (model_size, preferred_device)
        if cache_key in _MODEL_CACHE:
            return _MODEL_CACHE[cache_key], preferred_device

        if progress_cb:
            progress_cb(5.0, f"Memuat model Whisper '{model_size}' di {preferred_device.upper()}...")

        if preferred_device == "cuda":
            try:
                model = WhisperModel(model_size, device="cuda", compute_type="float16")
                _MODEL_CACHE[cache_key] = model
                return model, "cuda"
            except Exception as cuda_err:
                if progress_cb:
                    progress_cb(6.0, f"CUDA Whisper gagal ({cuda_err}), fallback ke CPU int8...")

        cpu_key = (model_size, "cpu")
        if cpu_key in _MODEL_CACHE:
            return _MODEL_CACHE[cpu_key], "cpu"
        model = WhisperModel(model_size, device="cpu", compute_type="int8")
        _MODEL_CACHE[cpu_key] = model
        return model, "cpu"


HALLUCINATION_PHRASES = (
    "thank you for watching",
    "thanks for watching",
    "subtitles by",
    "amara.org",
    "please subscribe",
    "like and subscribe",
    "terima kasih telah menonton",
    "jangan lupa subscribe",
)


def is_hallucinated_segment(text: str) -> bool:
    """Detect classic Whisper gaming-audio hallucinations (outro phantom text or runaway word loops)."""
    cleaned = (text or "").strip().lower()
    if not cleaned:
        return True
    if any(p in cleaned for p in HALLUCINATION_PHRASES):
        return True
    tokens = [re.sub(r"[^a-z0-9]", "", t) for t in cleaned.split()]
    tokens = [t for t in tokens if t]
    if len(tokens) >= 6:
        # Check if a single token makes up >= 65% of the segment (e.g., "hey hey hey hey hey hey")
        counts: dict[str, int] = {}
        for t in tokens:
            counts[t] = counts.get(t, 0) + 1
        max_freq = max(counts.values())
        if max_freq >= 5 and (max_freq / len(tokens)) >= 0.62:
            return True
    # Check repeated 3+ word loop inside same segment (e.g., "oh my voice is good oh my voice is good")
    if len(tokens) >= 8:
        half = len(tokens) // 2
        first_half = " ".join(tokens[:half])
        second_half = " ".join(tokens[half : half * 2])
        if first_half == second_half:
            return True
    return False


def _detect_language_multi_sample(model: object, wav_path: Path, duration: float) -> Optional[str]:
    """Sample 3 segments across the middle of a long VOD so intro music/English agent voice lines
    at 00:00-00:30 don't misclassify an Indonesian gaming stream as English.
    """
    if duration < 90.0 or not hasattr(model, "detect_language"):
        return None
    try:
        with wave.open(str(wav_path), "rb") as wf:
            sr = wf.getframerate()
            n_frames = wf.getnframes()
            if sr <= 0 or n_frames < sr * 40:
                return None
            votes: dict[str, float] = {}
            for frac in (0.18, 0.45, 0.72):
                start_frame = int(n_frames * frac)
                chunk_frames = min(sr * 25, n_frames - start_frame)
                if chunk_frames < sr * 5:
                    continue
                wf.setpos(start_frame)
                raw = wf.readframes(chunk_frames)
                audio = np.frombuffer(raw, dtype=np.int16).astype(np.float32) / 32768.0
                # Skip silent/quiet sample
                if float(np.sqrt(np.mean(audio * audio))) < 0.01:
                    continue
                lang_code, prob, _ = model.detect_language(audio)  # type: ignore[attr-defined]
                if lang_code and prob >= 0.35:
                    votes[lang_code] = votes.get(lang_code, 0.0) + float(prob)
            if not votes:
                return None
            # Prefer Indonesian if voted strongly alongside English (bilingual Indo gaming streams!)
            if "id" in votes and votes["id"] >= 0.55:
                return "id"
            return max(votes.items(), key=lambda kv: kv[1])[0]
    except Exception:
        return None


def transcribe_video(
    video_path: str | Path,
    work_dir: Path,
    duration: float,
    model_size: str = "small",
    language: str = "auto",
    progress_cb: Optional[Callable[[float, str], None]] = None,
) -> tuple[list[TranscriptSegment], str, str]:
    """Extract audio and transcribe with word-level timestamps using faster-whisper."""
    wav_path = work_dir / "audio_16k.wav"
    if progress_cb:
        progress_cb(2.0, "Mengekstrak track audio 16kHz dari video...")
    extract_audio_wav(video_path, wav_path)

    model, used_device = _get_whisper_model(model_size, progress_cb=progress_cb)

    if language == "auto":
        sampled_lang = _detect_language_multi_sample(model, wav_path, duration)
        lang_arg = sampled_lang  # None falls back to whisper auto
    else:
        lang_arg = language

    if progress_cb:
        lang_hint = lang_arg or "auto"
        progress_cb(12.0, f"Mentranskrip audio word-level ({model_size} @ {used_device.upper()}, lang={lang_hint})...")

    segments_gen, info = model.transcribe(
        str(wav_path),
        language=lang_arg,
        word_timestamps=True,
        vad_filter=True,
        vad_parameters={"min_silence_duration_ms": 400, "speech_pad_ms": 200},
        beam_size=3,
        condition_on_previous_text=False,
        no_speech_threshold=0.65,
        log_prob_threshold=-1.0,
        compression_ratio_threshold=2.2,
        repetition_penalty=1.15,
        hallucination_silence_threshold=1.5,
        initial_prompt=GAMING_INITIAL_PROMPT,
    )

    detected_lang = lang_arg or getattr(info, "language", None) or (language if language != "auto" else "id")
    segments: list[TranscriptSegment] = []
    total_dur = max(duration, 1.0)

    for seg in segments_gen:
        text = (seg.text or "").strip()
        if not text or is_hallucinated_segment(text):
            continue

        words: list[WordToken] = []
        if getattr(seg, "words", None):
            for w in seg.words:
                w_text = (w.word or "").strip()
                if not w_text:
                    continue
                w_start = max(0.0, float(w.start))
                w_end = max(w_start + 0.04, float(w.end))
                words.append(WordToken(start=round(w_start, 3), end=round(w_end, 3), word=w_text))

        # Synthesize word tokens evenly if whisper didn't emit word boundaries
        if not words and text:
            raw_tokens = text.split()
            span = max(0.1, float(seg.end) - float(seg.start))
            step = span / max(len(raw_tokens), 1)
            for idx, tok in enumerate(raw_tokens):
                ws = float(seg.start) + idx * step
                we = ws + step
                words.append(WordToken(start=round(ws, 3), end=round(we, 3), word=tok))

        segments.append(
            TranscriptSegment(
                start=round(float(seg.start), 3),
                end=round(float(seg.end), 3),
                text=text,
                words=words,
            )
        )

        if progress_cb:
            pct = min(98.0, 12.0 + (float(seg.end) / total_dur) * 86.0)
            progress_cb(pct, f"Transkrip: {int(seg.end)}s / {int(total_dur)}s ({len(segments)} segmen)")

    # Post-process with gaming slang normalizer strictly preserving word timestamps
    segments = polish_gaming_transcript(segments)

    if progress_cb:
        progress_cb(100.0, f"Transkrip selesai ({len(segments)} segmen, bahasa: {detected_lang}).")
    return segments, detected_lang, used_device
