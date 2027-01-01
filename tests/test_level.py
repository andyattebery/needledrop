import math
import struct

import pytest

from needledrop.audio.level import PlaybackDetector, RumbleFilter, Transition, chunk_dbfs

RATE = 48000
CHUNK_FRAMES = 960  # 20 ms at 48 kHz


def stereo_pcm(amplitude: int, frames: int = CHUNK_FRAMES) -> bytes:
    """A square wave at ``amplitude`` on both channels, S16_LE."""
    samples = []
    for i in range(frames):
        value = amplitude if i % 2 == 0 else -amplitude
        samples += [value, value]
    return struct.pack(f"<{len(samples)}h", *samples)


def test_chunk_dbfs_of_silence_is_minus_infinity():
    assert chunk_dbfs(bytes(CHUNK_FRAMES * 4)) == -math.inf


def test_chunk_dbfs_of_full_scale_is_zero():
    assert chunk_dbfs(stereo_pcm(32767)) == pytest.approx(0.0, abs=0.01)


def test_chunk_dbfs_of_half_scale_is_minus_six():
    assert chunk_dbfs(stereo_pcm(16384)) == pytest.approx(-6.02, abs=0.01)


def make_detector() -> PlaybackDetector:
    return PlaybackDetector(
        threshold_dbfs=-50.0, sample_rate=RATE, start_seconds=0.1, stop_seconds=5.0
    )


def feed(detector: PlaybackDetector, dbfs: float, chunks: int, audible_dbfs: float | None = None) -> list[Transition]:
    """Feed chunks of one level, with no rumble in it unless ``audible_dbfs`` says so."""
    transitions = []
    for _ in range(chunks):
        transition = detector.update(dbfs, dbfs if audible_dbfs is None else audible_dbfs, CHUNK_FRAMES)
        if transition is not None:
            transitions.append(transition)
    return transitions


def feed_groove(detector: PlaybackDetector, seconds: float) -> list[tuple[float, Transition]]:
    """Feed a run-out groove as measured on a Pi: steady rumble, and one chunk in 25 a thump that can be heard."""
    transitions = []
    for i in range(round(seconds * 50)):
        transitions += [(i / 50, t) for t in feed(detector, -46.0, 1, audible_dbfs=-30.0 if i % 25 == 0 else -58.0)]
    return transitions


def test_starts_after_start_seconds_of_sound():
    detector = make_detector()
    assert feed(detector, -20.0, 4) == []
    assert detector.update(-20.0, -20.0, CHUNK_FRAMES) is Transition.STARTED
    assert detector.playing is True


def test_brief_sound_does_not_start():
    detector = make_detector()
    assert feed(detector, -20.0, 4) == []
    assert feed(detector, -70.0, 1) == []
    assert feed(detector, -20.0, 4) == []
    assert detector.playing is False


def test_level_at_threshold_counts_as_sound():
    detector = make_detector()
    assert feed(detector, -50.0, 5) == [Transition.STARTED]


def test_stops_after_stop_seconds_of_silence():
    detector = make_detector()
    feed(detector, -20.0, 5)
    assert feed(detector, -70.0, 249) == []
    assert detector.update(-70.0, -70.0, CHUNK_FRAMES) is Transition.STOPPED
    assert detector.playing is False


def test_gap_between_tracks_does_not_stop():
    detector = make_detector()
    feed(detector, -20.0, 5)
    assert feed(detector, -70.0, 200) == []  # 4 s
    assert feed(detector, -20.0, 1) == []
    assert feed(detector, -70.0, 249) == []
    assert detector.playing is True


def test_restarts_after_a_stop():
    detector = make_detector()
    feed(detector, -20.0, 5)
    feed(detector, -70.0, 250)
    assert feed(detector, -20.0, 5) == [Transition.STARTED]


def test_reset_reports_whether_it_was_playing():
    detector = make_detector()
    assert detector.reset() is False
    feed(detector, -20.0, 5)
    assert detector.reset() is True
    assert detector.playing is False
    assert feed(detector, -20.0, 4) == []


def test_stops_within_15_seconds_in_the_run_out_groove_and_stays_stopped():
    detector = make_detector()
    feed(detector, -20.0, 50 * 60)
    [(after, transition)] = feed_groove(detector, 120)
    assert transition is Transition.STOPPED
    assert 13 < after < 15


def test_quiet_music_over_the_rumble_does_not_stop():
    detector = make_detector()
    feed(detector, -20.0, 5)
    for _ in range(50 * 60 // 5):  # a minute with a fifth of it audible
        assert feed(detector, -46.0, 1, audible_dbfs=-45.0) == []
        assert feed(detector, -46.0, 4, audible_dbfs=-58.0) == []


def test_music_after_a_groove_stop_starts_playback():
    detector = make_detector()
    feed(detector, -20.0, 5)
    feed_groove(detector, 20)
    assert feed(detector, -30.0, 49) == []
    assert feed(detector, -30.0, 1) == [Transition.STARTED]
    assert feed(detector, -30.0, 50 * 20) == []


def test_lifting_the_needle_out_of_the_groove_does_not_start_playback():
    detector = make_detector()
    feed(detector, -20.0, 5)
    feed_groove(detector, 20)
    for _ in range(3):  # as measured: bursts of 0.12 s
        assert feed(detector, -35.0, 6) == []
        assert feed(detector, -46.0, 2, audible_dbfs=-58.0) == []
    assert feed(detector, -70.0, 500) == []


def test_once_the_needle_is_lifted_its_next_drop_starts_playback():
    # The rumble of the lead-in starts playback before the music does, which gives the players a head start.
    detector = make_detector()
    feed(detector, -20.0, 5)
    feed_groove(detector, 20)
    assert feed(detector, -70.0, 250) == []
    assert feed(detector, -40.0, 5, audible_dbfs=-58.0) == [Transition.STARTED]


def sine(hertz: float, amplitude: int, seconds: float) -> bytes:
    samples = (round(amplitude * math.sin(2 * math.pi * hertz * i / RATE)) for i in range(round(RATE * seconds)))
    return b"".join(struct.pack("<2h", s, s) for s in samples)


@pytest.mark.parametrize(("hertz", "change"), [(12, -48), (1000, 0)])
def test_rumble_filter_takes_out_rumble_and_leaves_music(hertz, change):
    pcm = sine(hertz, 16000, 1.0)
    half = len(pcm) // 2
    filtered = RumbleFilter(RATE)(pcm)
    assert chunk_dbfs(filtered[half:]) - chunk_dbfs(pcm[half:]) == pytest.approx(change, abs=1.5)


def test_rumble_filter_carries_over_between_chunks():
    pcm = sine(300, 16000, 0.1)
    rumble_filter = RumbleFilter(RATE)
    assert b"".join(rumble_filter(pcm[i : i + 3840]) for i in range(0, len(pcm), 3840)) == RumbleFilter(RATE)(pcm)
