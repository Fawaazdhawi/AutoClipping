from __future__ import annotations

import difflib
import re
from pathlib import Path
from typing import Optional

from app.models.schemas import LayoutConfig, SubtitleStyle, WordToken


def hex_to_ass_color(hex_color: str, alpha: int = 0) -> str:
    """Convert #RRGGBB to ASS &HAABBGGRR format."""
    cleaned = (hex_color or "#FFFFFF").strip().lstrip("#")
    if len(cleaned) == 3:
        cleaned = "".join(c * 2 for c in cleaned)
    if len(cleaned) != 6:
        cleaned = "FFFFFF"
    try:
        r = int(cleaned[0:2], 16)
        g = int(cleaned[2:4], 16)
        b = int(cleaned[4:6], 16)
    except ValueError:
        r, g, b = 255, 255, 255
    a = max(0, min(255, alpha))
    return f"&H{a:02X}{b:02X}{g:02X}{r:02X}"


def _format_ass_time(sec: float) -> str:
    sec = max(0.0, sec)
    h = int(sec // 3600)
    m = int((sec % 3600) // 60)
    s = int(sec % 60)
    cs = int(round((sec - int(sec)) * 100))
    if cs >= 100:
        cs = 0
        s += 1
        if s >= 60:
            s = 0
            m += 1
            if m >= 60:
                m = 0
                h += 1
    return f"{h}:{m:02d}:{s:02d}.{cs:02d}"


def _escape_ass_text(text: str) -> str:
    return (
        text.replace("\\", r"\\")
        .replace("{", r"\{")
        .replace("}", r"\}")
        .replace("\n", " ")
        .strip()
    )


def _norm_tok(word: str) -> str:
    return re.sub(r"[^a-z0-9]", "", (word or "").lower())


def _distribute_tokens_in_span(
    tokens: list[str],
    span_start: float,
    span_end: float,
    clip_duration: float,
) -> list[WordToken]:
    if not tokens:
        return []
    span_start = max(0.0, min(clip_duration - 0.05, span_start))
    span_end = max(span_start + 0.06 * len(tokens), min(clip_duration, span_end))
    total_chars = sum(max(1, len(t)) for t in tokens)
    span = max(0.08, span_end - span_start)
    cursor = span_start
    out: list[WordToken] = []
    for idx, tok in enumerate(tokens):
        if idx == len(tokens) - 1:
            w_end = max(cursor + 0.05, min(clip_duration, span_end))
        else:
            dur = max(0.06, span * (max(1, len(tok)) / total_chars))
            w_end = min(clip_duration, cursor + dur)
        out.append(WordToken(start=round(cursor, 3), end=round(max(cursor + 0.04, w_end), 3), word=tok))
        cursor = w_end
    return out


def sync_edited_text_to_words(
    edited_text: str,
    original_words: list[WordToken],
    clip_duration: float,
) -> list[WordToken]:
    """Diff-aligned reconciliation of user-edited subtitle text onto original word-level timings.

    CRITICAL: Uses SequenceMatcher so unchanged words 100% PRESERVE their exact original
    timestamps and silence gaps! Only replaced/inserted words are interpolated inside their
    local neighborhood (never smearing all words uniformly across long silences!).
    """
    tokens = [t for t in re.split(r"\s+", (edited_text or "").strip()) if t]
    if not tokens:
        return []

    if not original_words:
        span_start = 0.2
        span_end = max(0.8, min(clip_duration - 0.2, 0.2 + len(tokens) * 0.42))
        return _distribute_tokens_in_span(tokens, span_start, span_end, clip_duration)

    orig_norm = [_norm_tok(w.word) for w in original_words]
    new_norm = [_norm_tok(t) for t in tokens]

    if orig_norm == new_norm:
        return [
            WordToken(start=w.start, end=w.end, word=tok)
            for tok, w in zip(tokens, original_words)
        ]

    matcher = difflib.SequenceMatcher(a=orig_norm, b=new_norm, autojunk=False)
    opcodes = matcher.get_opcodes()

    # Check if the user completely rewrote everything (zero matching words)
    has_any_anchor = any(tag == "equal" for tag, _, _, _, _ in opcodes)
    if not has_any_anchor:
        if len(tokens) == len(original_words):
            return [
                WordToken(start=w.start, end=w.end, word=tok)
                for tok, w in zip(tokens, original_words)
            ]
        span_start = original_words[0].start
        span_end = max(span_start + 0.4, original_words[-1].end)
        return _distribute_tokens_in_span(tokens, span_start, span_end, clip_duration)

    result: list[WordToken] = []
    n_orig = len(original_words)

    for tag, i1, i2, j1, j2 in opcodes:
        if tag == "equal":
            for oi, nj in zip(range(i1, i2), range(j1, j2)):
                ow = original_words[oi]
                result.append(WordToken(start=ow.start, end=ow.end, word=tokens[nj]))
        elif tag == "replace":
            # Distribute replacement tokens STRICTLY inside the exact time span of the replaced original words!
            seg_start = original_words[i1].start
            seg_end = original_words[i2 - 1].end
            # Keep natural speech pacing if user replaced 1 short word with 3 words (don't squish below 0.14s/word if gap allows)
            min_needed = (j2 - j1) * 0.14
            if seg_end - seg_start < min_needed:
                next_limit = original_words[i2].start - 0.03 if i2 < n_orig else clip_duration
                seg_end = min(next_limit, max(seg_end, seg_start + min_needed))
            result.extend(_distribute_tokens_in_span(tokens[j1:j2], seg_start, seg_end, clip_duration))
        elif tag == "delete":
            # Deleted words are simply omitted; surrounding words keep their exact timestamps!
            continue
        elif tag == "insert":
            # Place inserted words neatly adjacent to their neighbors without stretching over huge silence gaps
            ins_toks = tokens[j1:j2]
            est_dur = min(2.2, max(0.22, len(ins_toks) * 0.28))
            if i1 > 0 and i1 < n_orig:
                prev_end = original_words[i1 - 1].end
                next_start = original_words[i1].start
                avail = next_start - prev_end
                if avail >= 0.18:
                    # Place right after prev word (or centered if tiny gap)
                    s_ins = prev_end + min(0.05, avail * 0.1)
                    e_ins = min(next_start - 0.02, s_ins + est_dur)
                else:
                    # Tight gap: borrow slightly from prev word end
                    s_ins = max(0.0, prev_end - 0.05)
                    e_ins = min(clip_duration, next_start + 0.05)
            elif i1 == 0:
                first_start = original_words[0].start
                e_ins = max(0.15, first_start - 0.04)
                s_ins = max(0.0, e_ins - est_dur)
            else:
                last_end = original_words[-1].end
                s_ins = min(clip_duration - 0.1, last_end + 0.04)
                e_ins = min(clip_duration, s_ins + est_dur)
            result.extend(_distribute_tokens_in_span(ins_toks, s_ins, e_ins, clip_duration))

    # Ensure strictly monotonic non-overlapping timestamps
    for idx in range(1, len(result)):
        if result[idx].start < result[idx - 1].end:
            result[idx].start = result[idx - 1].end
            if result[idx].end <= result[idx].start:
                result[idx].end = round(min(clip_duration, result[idx].start + 0.06), 3)

    return result


def _chunk_words(words: list[WordToken], max_words: int = 3) -> list[list[WordToken]]:
    """Split subtitle words into punchy high-energy gaming chunks (1-4 words)."""
    if not words:
        return []
    target_max = max(1, min(4, max_words))
    chunks: list[list[WordToken]] = []
    current: list[WordToken] = []
    for w in words:
        if current:
            gap = w.start - current[-1].end
            prev_ends_sentence = bool(re.search(r"[.!?]$", current[-1].word))
            total_chars = sum(len(x.word) for x in current) + len(w.word)
            # Tighter gap (0.42s) for rapid gaming comms & high-energy reaction cuts
            if len(current) >= target_max or gap > 0.42 or prev_ends_sentence or total_chars > 20:
                chunks.append(current)
                current = []
        current.append(w)
    if current:
        chunks.append(current)
    return chunks


def generate_ass_file(
    out_path: Path,
    words: list[WordToken],
    style: SubtitleStyle,
    clip_duration: float,
    layout: Optional[LayoutConfig] = None,
    canvas_w: int = 1080,
    canvas_h: int = 1920,
) -> Path:
    """Build an ASS subtitle file with CapCut/TikTok word-by-word pop-up highlight and optional watermark."""
    primary_ass = hex_to_ass_color(style.primary_color, 0)
    highlight_ass = hex_to_ass_color(style.highlight_color, 0)
    outline_ass = hex_to_ass_color(style.outline_color, 0)
    shadow_ass = "&H70000000"

    # Gaming-safe zone: in split mode, 0.37 is between facecam & gameplay.
    # In blur/full modes, adapt default 0.37 to lower-third (0.80) to avoid crosshair & killfeed.
    effective_pos_y = style.position_y
    if layout and layout.mode in ("blur", "full") and abs(style.position_y - 0.37) < 0.02:
        effective_pos_y = 0.80

    pos_x = canvas_w // 2
    pos_y = int(round(canvas_h * effective_pos_y))
    pos_y = max(120, min(canvas_h - 140, pos_y))

    font_name = style.font_name or "Arial Black"
    shadow_depth = 3 if style.preset != "minimal" else 1
    outline_w = style.outline_width if style.preset != "minimal" else max(2, style.outline_width // 2)

    lines = [
        "[Script Info]",
        "Title: AutoClipping Subtitles",
        "ScriptType: v4.00+",
        f"PlayResX: {canvas_w}",
        f"PlayResY: {canvas_h}",
        "WrapStyle: 2",
        "ScaledBorderAndShadow: yes",
        "",
        "[V4+ Styles]",
        "Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding",
        f"Style: Caption,{font_name},{style.font_size},{primary_ass},{highlight_ass},{outline_ass},{shadow_ass},-1,0,0,0,100,100,0,0,1,{outline_w},{shadow_depth},5,40,40,40,1",
        f"Style: Watermark,Arial,34,&H45FFFFFF,&H45FFFFFF,&H90000000,&H60000000,-1,0,0,0,100,100,1,0,1,3,1,9,36,36,36,1",
        "",
        "[Events]",
        "Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text",
    ]

    # Optional watermark rendered safely via libass (never fails due to Windows drawtext font paths)
    if layout and layout.watermark_text and layout.watermark_text.strip():
        wm = _escape_ass_text(layout.watermark_text.strip())
        if layout.watermark_position == "top_left":
            wm_pos = r"{\an7\pos(38,44)}"
        elif layout.watermark_position == "bottom_center":
            wm_pos = rf"{{\an2\pos({canvas_w // 2},{canvas_h - 56})}}"
        else:
            wm_pos = rf"{{\an9\pos({canvas_w - 38},44)}}"
        lines.append(
            f"Dialogue: 2,0:00:00.00,{_format_ass_time(clip_duration)},Watermark,,0,0,0,,{wm_pos}{wm}"
        )

    if style.enabled and words:
        chunks = _chunk_words(words, max_words=style.words_per_line)

        for chunk in chunks:
            # Ensure chunk timestamps are strictly positive & within clip duration
            chunk_end_cap = min(clip_duration, chunk[-1].end + 0.12)

            if style.preset in ("classic_bold", "minimal") and not style.pop_animation:
                # Render whole chunk cleanly without word-by-word flicker
                c_start = max(0.0, chunk[0].start)
                c_end = max(c_start + 0.12, chunk_end_cap)
                raw_phrase = " ".join(w.word for w in chunk)
                if style.uppercase:
                    raw_phrase = raw_phrase.upper()
                phrase = _escape_ass_text(raw_phrase)
                lines.append(
                    f"Dialogue: 1,{_format_ass_time(c_start)},{_format_ass_time(c_end)},Caption,,0,0,0,,"
                    rf"{{\an5\pos({pos_x},{pos_y})}}{phrase}"
                )
                continue

            # Word-by-word CapCut / TikTok active highlight + pop animation!
            for active_idx, active_word in enumerate(chunk):
                w_start = max(0.0, active_word.start)
                if active_idx + 1 < len(chunk):
                    next_start = chunk[active_idx + 1].start
                    w_end = max(w_start + 0.05, min(clip_duration, next_start))
                else:
                    w_end = max(w_start + 0.08, chunk_end_cap)

                if w_start >= clip_duration:
                    continue

                rendered_tokens: list[str] = []
                for j, tok in enumerate(chunk):
                    txt = tok.word.upper() if style.uppercase else tok.word
                    esc = _escape_ass_text(txt)
                    if j == active_idx:
                        if style.pop_animation:
                            rendered_tokens.append(
                                rf"{{\c{highlight_ass}\fscx116\fscy116\t(0,85,\fscx106\fscy106)}}{esc}{{\rCaption}}"
                            )
                        else:
                            rendered_tokens.append(rf"{{\c{highlight_ass}}}{esc}{{\rCaption}}")
                    else:
                        rendered_tokens.append(rf"{{\c{primary_ass}}}{esc}")

                body = " ".join(rendered_tokens)
                # Subtle chunk-entry pop on the very first word of a chunk
                chunk_tag = (
                    rf"{{\an5\pos({pos_x},{pos_y})\fscx92\fscy92\t(0,65,\fscx100\fscy100)}}"
                    if (active_idx == 0 and style.pop_animation)
                    else rf"{{\an5\pos({pos_x},{pos_y})}}"
                )
                lines.append(
                    f"Dialogue: 1,{_format_ass_time(w_start)},{_format_ass_time(w_end)},Caption,,0,0,0,,{chunk_tag}{body}"
                )

    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return out_path
