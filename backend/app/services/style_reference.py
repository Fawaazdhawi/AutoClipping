from __future__ import annotations

import json
import threading
import time
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Optional

from app.config import DATA_DIR, get_ffmpeg_path
from app.models.schemas import StyleBlueprint
from app.services.ai_curator import (
    DEFAULT_GEMINI_MODEL,
    _extract_json_payload,
    _is_transient_gemini_error,
    list_gemini_models,
)
from app.services.proxy_builder import compress_reference_video

STYLES_FILE = DATA_DIR / "style_references.json"
STYLES_WORK_DIR = DATA_DIR / "style_refs_work"
STYLES_WORK_DIR.mkdir(parents=True, exist_ok=True)
_STYLES_LOCK = threading.Lock()


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


def list_style_blueprints() -> list[StyleBlueprint]:
    with _STYLES_LOCK:
        if not STYLES_FILE.exists():
            return []
        try:
            raw = json.loads(STYLES_FILE.read_text(encoding="utf-8"))
            items = raw if isinstance(raw, list) else raw.get("styles", [])
            return [StyleBlueprint.model_validate(x) for x in items]
        except Exception:
            return []


def _save_style_blueprints(items: list[StyleBlueprint]) -> None:
    STYLES_FILE.parent.mkdir(parents=True, exist_ok=True)
    payload = [x.model_dump(mode="json") for x in items]
    STYLES_FILE.write_text(json.dumps(payload, indent=2, ensure_ascii=False), encoding="utf-8")


def get_style_blueprint(style_id: Optional[str]) -> Optional[StyleBlueprint]:
    if not style_id:
        return None
    for s in list_style_blueprints():
        if s.id == style_id:
            return s
    return None


def delete_style_blueprint(style_id: str) -> bool:
    with _STYLES_LOCK:
        if not STYLES_FILE.exists():
            return False
        try:
            raw = json.loads(STYLES_FILE.read_text(encoding="utf-8"))
            items = [StyleBlueprint.model_validate(x) for x in (raw if isinstance(raw, list) else raw.get("styles", []))]
        except Exception:
            return False
        kept = [x for x in items if x.id != style_id]
        if len(kept) == len(items):
            return False
        _save_style_blueprints(kept)
        return True


def _build_style_extraction_prompt(name: str, filenames: list[str]) -> str:
    return f"""Kamu adalah Creative Director & Lead Editor TikTok/Shorts Gaming viral.
User mengupload {len(filenames)} video CONTOH REFERENSI KLIP TIKTOK/SHORTS favorit mereka ("{name}": {', '.join(filenames)}) untuk dijadikan **STANDAR BAKU** pemotongan video di aplikasi AutoClipping.

TONTON DAN DENGARKAN semua video referensi yang dilampirkan ini secara seksama (visual gameplay, facecam, timing pemotongan, audio reaksi, pacing, hook pembuka, dan struktur klipnya), lalu ekstrak **DNA / Blueprint Standar Editing**-nya!

Analisis hal-hal berikut dari video referensi:
1. **Pacing & Timing Potongan**: Berapa detik rata-rata satu aksi/klip berlangsung? Seberapa cepat cut dilakukan sebelum tembakan/aksi dimulai dan setelah reaksi berakhir? Apakah ada dead-air/jalan kaki atau langsung to-the-point?
2. **Pola Hook Pembuka (3-5 Detik Pertama)**: Bagaimana video referensi langsung menahan penonton di 3 detik awal? (misal: reaksi teriak/ngakak dulu, langsung duel tembak, atau setup tegang?)
3. **Standar Momen yang Dipilih**: Jenis momen seperti apa yang dianggap "LAYAK" di video referensi ini? (POV pemain sendiri yang kill/flick/clutch, ekspresi facecam, komedi squad, suara kill, dll.)
4. **Standar Penolakan (Anti-Boring)**: Apa yang TIDAK PERNAH muncul di video referensi ini? (misal: spectate teman, jalan kaki > 3 detik, mati konyol tanpa reaksi lucu, layar lobby/buy phase).
5. **Gaya Bahasa Judul/Hook**: Bagaimana gaya judul & hook yang cocok dengan aura video referensi ini?
6. **Instruksi Prompt AI**: Tulis 1 paragraf instruksi tegas & operasional (Bahasa Indonesia) yang akan disuntikkan ke AI editor saat memotong VOD live stream 2 jam agar hasil potongannya MENIRU persis standar video referensi ini.

WAJIB kembalikan HANYA JSON valid persis seperti struktur ini:
{{
  "summary": "<Ringkasan singkat 1-2 kalimat gaya editing & pacing video referensi ini>",
  "target_clip_duration": "<Contoh: 15-30 detik (atau 2-3 klip pendek disambung total 35-45 detik)>",
  "hook_style": "<Penjelasan konkret pola 3-5 detik pertama>",
  "pacing_rules": "<Aturan ketat kapan mulai potong & kapan akhiri potong sesuai referensi>",
  "moment_criteria": [
    "<Kriteria wajib #1>",
    "<Kriteria wajib #2>",
    "<Kriteria wajib #3>",
    "<Kriteria wajib #4>"
  ],
  "reject_criteria": [
    "<Alasan tolak keras #1>",
    "<Alasan tolak keras #2>",
    "<Alasan tolak keras #3>"
  ],
  "title_hook_tone": "<Gaya bahasa judul & hook>",
  "recommended_min_duration": 15,
  "recommended_max_duration": 40,
  "recommended_clips_per_video": 1,
  "ai_prompt_instructions": "<Instruksi operasional padat & spesifik untuk AI pemotong agar hasil potongannya persis mengikuti standar video referensi ini>"
}}
"""


def download_reference_url(url: str, out_dir: Path, idx: int) -> tuple[Path, str]:
    """Download a short TikTok / YouTube Shorts / Reels reference clip using yt-dlp."""
    import yt_dlp  # type: ignore

    cleaned_url = (url or "").strip()
    if not cleaned_url.startswith(("http://", "https://")):
        raise ValueError(f"Link tidak valid: {cleaned_url}")

    out_dir.mkdir(parents=True, exist_ok=True)
    ffmpeg_dir = str(Path(get_ffmpeg_path()).parent)
    out_tmpl = str(out_dir / f"url_ref_{idx + 1}.%(ext)s")

    ydl_opts: dict[str, Any] = {
        "outtmpl": out_tmpl,
        "format": "bestvideo[height<=720][ext=mp4]+bestaudio[ext=m4a]/best[height<=720][ext=mp4]/best[height<=720]/best",
        "merge_output_format": "mp4",
        "ffmpeg_location": ffmpeg_dir,
        "noplaylist": True,
        "quiet": True,
        "no_warnings": True,
        "socket_timeout": 25,
        "retries": 2,
        "max_filesize": 120 * 1024 * 1024,
    }

    try:
        with yt_dlp.YoutubeDL(ydl_opts) as ydl:
            info = ydl.extract_info(cleaned_url, download=True)
            title = str((info or {}).get("title") or cleaned_url)[:60]
    except Exception as exc:
        raise RuntimeError(
            f"Gagal mengunduh link ({cleaned_url[:50]}): {exc}. "
            "Jika jaringan/Wi-Fi memblokir TikTok/YouTube, gunakan tab Upload Video."
        ) from exc

    # Locate the downloaded file
    candidates = sorted(out_dir.glob(f"url_ref_{idx + 1}.*"), key=lambda p: p.stat().st_size, reverse=True)
    valid = [p for p in candidates if p.is_file() and p.stat().st_size > 1024 and p.suffix.lower() not in (".part", ".ytdl")]
    if not valid:
        raise RuntimeError(f"File video tidak ditemukan setelah mengunduh: {cleaned_url[:60]}")

    return valid[0], title


def analyze_reference_videos(
    video_paths: list[Path],
    source_filenames: list[str],
    name: str,
    api_key: str,
    model_name: str = DEFAULT_GEMINI_MODEL,
) -> StyleBlueprint:
    """Watch 1-3 uploaded viral TikTok/Shorts clips via Gemini Native Video and save an actionable StyleBlueprint."""
    if not api_key or not api_key.strip():
        raise ValueError("Gemini API Key wajib diisi di Pengaturan AI untuk mempelajari video referensi TikTok.")
    if not video_paths:
        raise ValueError("Upload minimal 1 video contoh klip TikTok/Shorts.")

    from google import genai  # type: ignore
    from google.genai import types  # type: ignore

    batch_id = uuid.uuid4().hex[:8]
    batch_dir = STYLES_WORK_DIR / batch_id
    batch_dir.mkdir(parents=True, exist_ok=True)

    compressed_paths: list[Path] = []
    try:
        for idx, vp in enumerate(video_paths[:3]):
            out_p = batch_dir / f"ref_{idx + 1}.mp4"
            compress_reference_video(vp, out_p, max_duration=95.0)
            compressed_paths.append(out_p)

        prompt = _build_style_extraction_prompt(name.strip() or "Standar TikTok Saya", source_filenames[:3])

        client = genai.Client(api_key=api_key.strip())
        contents: list[Any] = [prompt]
        uploaded_files: list[Any] = []
        total_bytes = sum(p.stat().st_size for p in compressed_paths)

        try:
            # Inline bytes when <= 17 MB total (instant, zero File API polling!)
            if total_bytes <= 17 * 1024 * 1024:
                for p in compressed_paths:
                    contents.append(types.Part.from_bytes(data=p.read_bytes(), mime_type="video/mp4"))
            else:
                for p in compressed_paths:
                    f_obj = client.files.upload(file=str(p))
                    for _ in range(40):
                        st = getattr(getattr(f_obj, "state", None), "name", None) or str(getattr(f_obj, "state", ""))
                        if "ACTIVE" in st.upper():
                            break
                        if "FAILED" in st.upper():
                            raise RuntimeError("Gemini gagal memproses upload video referensi.")
                        time.sleep(1.5)
                        f_obj = client.files.get(name=f_obj.name)
                    uploaded_files.append(f_obj)
                    contents.append(f_obj)

            target_model = (model_name or DEFAULT_GEMINI_MODEL).strip()
            gen_cfg = types.GenerateContentConfig(
                response_mime_type="application/json",
                temperature=0.3,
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
                        time.sleep(2.5)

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
                raise last_err or RuntimeError("Gagal menganalisis video referensi via Gemini.")
        finally:
            for uf in uploaded_files:
                try:
                    client.files.delete(name=uf.name)
                except Exception:
                    pass

        rec_min = max(8, min(60, int(payload.get("recommended_min_duration") or 15)))
        rec_max = max(rec_min + 5, min(90, int(payload.get("recommended_max_duration") or 40)))
        rec_cpv = max(1, min(5, int(payload.get("recommended_clips_per_video") or 1)))

        bp = StyleBlueprint(
            id=uuid.uuid4().hex[:10],
            name=(name.strip() or f"Standar TikTok ({len(source_filenames)} klip)")[:60],
            source_filenames=source_filenames[:3],
            created_at=_utc_now(),
            summary=str(payload.get("summary") or "Standar klip gaming cepat & padat berdasarkan video referensi.")[:280],
            target_clip_duration=str(payload.get("target_clip_duration") or f"{rec_min}-{rec_max} detik")[:80],
            hook_style=str(payload.get("hook_style") or "")[:240],
            pacing_rules=str(payload.get("pacing_rules") or "")[:320],
            moment_criteria=[str(x)[:140] for x in (payload.get("moment_criteria") or []) if str(x).strip()][:6],
            reject_criteria=[str(x)[:140] for x in (payload.get("reject_criteria") or []) if str(x).strip()][:6],
            title_hook_tone=str(payload.get("title_hook_tone") or "")[:180],
            ai_prompt_instructions=str(payload.get("ai_prompt_instructions") or "")[:1200],
            recommended_min_duration=rec_min,
            recommended_max_duration=rec_max,
            recommended_clips_per_video=rec_cpv,
        )

        with _STYLES_LOCK:
            existing = list_style_blueprints() if False else []
            if STYLES_FILE.exists():
                try:
                    raw = json.loads(STYLES_FILE.read_text(encoding="utf-8"))
                    existing = [StyleBlueprint.model_validate(x) for x in (raw if isinstance(raw, list) else raw.get("styles", []))]
                except Exception:
                    existing = []
            existing.insert(0, bp)
            _save_style_blueprints(existing)

        return bp
    finally:
        # Clean up temporary compressed proxy files
        for p in compressed_paths:
            try:
                p.unlink()
            except Exception:
                pass
        try:
            batch_dir.rmdir()
        except Exception:
            pass
