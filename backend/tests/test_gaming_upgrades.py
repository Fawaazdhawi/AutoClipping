"""Automated verification tests for gaming autoclipping upgrades:
1. Gaming slang polish & strict timestamp preservation
2. Punchy gaming subtitle pacing (1-4 words & tight pause split)
3. Gaming-safe zone subtitle layout positioning
4. Audio reaction burst / spike detection
5. Smart boundary snapping with pre/post-roll buffers
6. Overlapping sliding-window context building for long VODs
"""

from __future__ import annotations

import sys
import tempfile
from pathlib import Path

BACKEND_DIR = Path(__file__).resolve().parent.parent
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from app.models.schemas import (
    AnalysisConfig,
    LayoutConfig,
    SignalTimeline,
    SubtitleStyle,
    TranscriptSegment,
    WordToken,
)
from app.services.ai_curator import (
    _build_annotated_context,
    smart_snap_gaming_boundaries,
)
from app.services.signal_analyzer import find_sudden_reaction_spikes
from app.services.subtitle_engine import _chunk_words, _format_ass_time, generate_ass_file
from app.services.transcriber import (
    GAMING_INITIAL_PROMPT,
    polish_gaming_transcript,
    polish_gaming_words,
)


def test_gaming_vocabulary_and_timestamp_preservation():
    """Verify gaming slang normalization strictly preserves token start and end timestamps."""
    raw_words = [
        WordToken(start=1.20, end=1.55, word="bro"),
        WordToken(start=1.58, end=1.85, word="dia"),
        WordToken(start=1.90, end=2.30, word="di nok!"),
        WordToken(start=2.45, end=2.80, word="bisa"),
        WordToken(start=2.85, end=3.40, word="klat"),
        WordToken(start=3.60, end=3.85, word="en"),
        WordToken(start=3.86, end=4.10, word="ti"),
        WordToken(start=4.30, end=4.75, word="ge ge"),
    ]

    polished = polish_gaming_words(raw_words)

    # 1. Check words are normalized
    words_text = [w.word for w in polished]
    assert any("di-knock" in w for w in words_text), f"Expected 'di-knock', got {words_text}"
    assert any("clutch" in w for w in words_text), f"Expected 'clutch', got {words_text}"
    assert any("NT" in w for w in words_text), f"Expected 'NT', got {words_text}"

    # 2. Check strict timestamp preservation (every token timestamp corresponds to an original token)
    orig_starts = {w.start for w in raw_words}
    for pw in polished:
        assert pw.start in orig_starts, f"Timestamp shifted! {pw.start} not in original starts"
        assert pw.end > pw.start, "End must be strictly greater than start"

    print("PASS: Gaming vocabulary polish & timestamp preservation verified.")


def test_punchy_subtitle_pacing():
    """Verify high-energy gaming chunking splits into 1-4 words and respects speech pauses."""
    words = [
        WordToken(start=0.0, end=0.3, word="RUSH"),
        WordToken(start=0.32, end=0.6, word="SITE"),
        WordToken(start=0.62, end=0.9, word="B"),
        WordToken(start=1.50, end=1.8, word="SMOKE"),  # Gap of 0.60s (> 0.42s pause threshold)
        WordToken(start=1.82, end=2.1, word="HEAVEN"),
    ]

    chunks = _chunk_words(words, max_words=3)
    assert len(chunks) == 2, f"Expected 2 chunks due to speech pause, got {len(chunks)}"
    assert [w.word for w in chunks[0]] == ["RUSH", "SITE", "B"]
    assert [w.word for w in chunks[1]] == ["SMOKE", "HEAVEN"]
    print("PASS: Punchy gaming subtitle pacing verified.")


def test_gaming_safe_zone_layout():
    """Verify subtitle positioning adapts to safe zones avoiding crosshair & HUD."""
    words = [WordToken(start=0.0, end=1.0, word="CLUTCH")]
    style = SubtitleStyle(position_y=0.37)  # default split position

    with tempfile.TemporaryDirectory() as td:
        p_split = Path(td) / "sub_split.ass"
        p_full = Path(td) / "sub_full.ass"

        # Split layout: stays at 0.37 (between facecam & gameplay)
        generate_ass_file(p_split, words, style, clip_duration=5.0, layout=LayoutConfig(mode="split"))
        content_split = p_split.read_text(encoding="utf-8")
        assert r"\pos(540,710)" in content_split or r"\pos(540,711)" in content_split

        # Full/Blur gameplay layout: automatically adapts to lower-third (0.80 -> pos_y ~ 1536) to clear crosshair
        generate_ass_file(p_full, words, style, clip_duration=5.0, layout=LayoutConfig(mode="full"))
        content_full = p_full.read_text(encoding="utf-8")
        assert r"\pos(540,1536)" in content_full

    print("PASS: Gaming safe-zone layout adaptation verified.")


def test_audio_reaction_spikes():
    """Verify sudden reaction spikes (screams, laughter, jumpscares) are properly detected."""
    # Simulate a timeline: quiet baseline (0.15) jumping to loud reaction at t=10s (0.88)
    audio = [0.15] * 20
    audio[10] = 0.88
    audio[11] = 0.85
    audio[12] = 0.70

    timeline = SignalTimeline(audio_hype=audio, combined_hype=audio)
    spikes = find_sudden_reaction_spikes(timeline, duration=20.0, threshold=0.35)

    assert len(spikes) >= 1, "Expected at least 1 reaction spike"
    assert spikes[0][0] == 10.0, f"Expected spike at 10.0s, got {spikes[0][0]}"
    assert "SCREAM" in spikes[0][2] or "LOUD REACTION" in spikes[0][2]
    print("PASS: Sudden audio reaction burst detection verified.")


def test_smart_boundary_snapping():
    """Verify boundary snapping adds pre-roll & post-roll buffers without chopping speech."""
    words = [
        WordToken(start=10.50, end=11.20, word="Tolong"),
        WordToken(start=11.25, end=11.80, word="Cover"),
        WordToken(start=12.00, end=12.50, word="Mid"),
        WordToken(start=14.00, end=14.80, word="WIPED"),
    ]
    seg = TranscriptSegment(start=10.5, end=14.8, text="Tolong Cover Mid WIPED", words=words)

    # Cut requested inside a word at 10.8s and ending mid-word at 14.3s
    snapped_s, snapped_e = smart_snap_gaming_boundaries(
        start=10.8,
        end=14.3,
        transcript=[seg],
        duration=30.0,
        pre_roll_pad=0.40,
        post_roll_pad=0.50,
    )

    # Start should snap before "Cover" (w.start=11.25 - 0.40 = 10.85 or before 10.5)
    assert snapped_s < 10.8, f"Start should snap back with pre-roll buffer, got {snapped_s}"
    # End should snap after "WIPED" with post-roll padding (14.80 + 0.50 = 15.30)
    assert snapped_e >= 15.25, f"End should snap forward with reaction padding, got {snapped_e}"

    print("PASS: Smart gaming boundary snapping verified.")


def test_sliding_window_context_building():
    """Verify overlapping sliding window prioritizes peak reaction windows for long VODs."""
    segs = []
    # Build 400 segments spanning 1200 seconds (20 minutes VOD)
    for i in range(400):
        t = i * 3.0
        segs.append(
            TranscriptSegment(
                start=t,
                end=t + 2.5,
                text=f"Comm dialogue line {i}",
                words=[WordToken(start=t, end=t + 1.2, word=f"Comm{i}"), WordToken(start=t + 1.3, end=t + 2.5, word="team")],
            )
        )

    # Spike audio around 600s
    ah = [0.1] * 1200
    for s in range(590, 630):
        ah[s] = 0.95
    signals = SignalTimeline(audio_hype=ah, combined_hype=ah)

    ctx = _build_annotated_context(segs, signals, duration=1200.0, max_chars=15000)
    assert "HYPE" in ctx
    assert "Comm" in ctx
    assert len(ctx) <= 15500
    print("PASS: Overlapping sliding window context building verified.")


if __name__ == "__main__":
    print("=== Running AutoClipping Gaming Upgrade Test Suite ===")
    test_gaming_vocabulary_and_timestamp_preservation()
    test_punchy_subtitle_pacing()
    test_gaming_safe_zone_layout()
    test_audio_reaction_spikes()
    test_smart_boundary_snapping()
    test_sliding_window_context_building()
    print("=== ALL TESTS PASSED SUCCESSFULLY! ===")
