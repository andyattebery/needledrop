import audioop
import math
from collections import deque
from enum import Enum

# Full scale of a signed 16-bit sample, as pydub measured dBFS before this module replaced it.
FULL_SCALE = 32768

# A run-out groove is rumble, strongest at 10 to 18 Hz on the turntable measured, with a thump now and then.
RUMBLE_HZ = 200
# Playback ends when less than GROOVE_SHARE of the last GROOVE_SECONDS can be heard over the rumble. Measured on three
# sides at the default threshold, two at 33⅓ and one at 45: their grooves 6 % at most, their music 55 % at least, and
# that between two songs.
GROOVE_SECONDS = 15.0
GROOVE_SHARE = 0.1
# Unbroken sound that starts playback again from the groove. Lifting the needle makes bursts of 0.12 s.
GROOVE_RESTART_SECONDS = 1.0


def chunk_dbfs(pcm: bytes) -> float:
    """RMS level of S16_LE PCM in dBFS; -inf for digital silence."""
    rms = audioop.rms(pcm, 2)
    if rms == 0:
        return -math.inf
    return 20 * math.log10(rms / FULL_SCALE)


class RumbleFilter:
    """Takes the rumble out of consecutive chunks of S16_LE stereo PCM: 48 dB at 12 Hz, and next to nothing at 1 kHz.

    Each of its two stages subtracts a one-pole low-pass, which is what audioop.ratecv's weights make when the rate
    stays the same.
    """

    def __init__(self, sample_rate: int) -> None:
        self._rate = sample_rate
        self._weight = round(1 / (1 - math.exp(-2 * math.pi * RUMBLE_HZ / sample_rate))) - 1
        self._states = [None, None]

    def __call__(self, pcm: bytes) -> bytes:
        for stage, state in enumerate(self._states):
            low, self._states[stage] = audioop.ratecv(pcm, 2, 2, self._rate, self._rate, state, 1, self._weight)
            pcm = audioop.add(pcm, audioop.mul(low, 2, -1), 2)
        return pcm


class Transition(Enum):
    STARTED = "started"
    STOPPED = "stopped"


class PlaybackDetector:
    """Turns per-chunk levels into playback start and stop transitions.

    Playback starts after ``start_seconds`` of continuous sound and stops after ``stop_seconds`` of
    continuous silence, as the sox silence filter that fed OwnTone's pipe did. A level at the threshold
    counts as sound. Durations are counted in frames, so the thresholds are exact.

    It also stops in a run-out groove, which is never silent for long. From then until the needle is lifted,
    which leaves silence, only a second of sound that can be heard over the rumble starts playback again.
    """

    def __init__(
        self,
        threshold_dbfs: float,
        sample_rate: int,
        start_seconds: float,
        stop_seconds: float,
    ) -> None:
        self._threshold = threshold_dbfs
        self._start_frames = round(start_seconds * sample_rate)
        self._stop_frames = round(stop_seconds * sample_rate)
        self._groove_frames = round(GROOVE_SECONDS * sample_rate)
        self._restart_frames = round(GROOVE_RESTART_SECONDS * sample_rate)
        self.playing = False
        self._clear()

    def update(self, dbfs: float, audible_dbfs: float, frames: int) -> Transition | None:
        """Take one chunk's level, and its level without the rumble."""
        loud = dbfs >= self._threshold
        audible = audible_dbfs >= self._threshold
        self._silent_frames = 0 if loud else self._silent_frames + frames
        if self._silent_frames >= self._stop_frames:
            self._in_groove = False

        if (audible if self._in_groove else loud) != self.playing:
            self._run_frames += frames
        else:
            self._run_frames = 0

        if not self.playing:
            if self._run_frames < (self._restart_frames if self._in_groove else self._start_frames):
                return None
            self._clear()
            self.playing = True
            return Transition.STARTED

        silent = self._run_frames >= self._stop_frames
        if not silent and not self._groove_reached(audible, frames):
            return None
        self._clear()
        self.playing = False
        self._in_groove = not silent
        return Transition.STOPPED

    def _groove_reached(self, audible: bool, frames: int) -> bool:
        self._recent.append((frames, audible))
        self._recent_frames += frames
        self._audible_frames += frames * audible
        while self._recent_frames - self._recent[0][0] >= self._groove_frames:
            oldest, was_audible = self._recent.popleft()
            self._recent_frames -= oldest
            self._audible_frames -= oldest * was_audible
        return (
            self._recent_frames >= self._groove_frames
            and self._audible_frames < GROOVE_SHARE * self._recent_frames
        )

    def reset(self) -> bool:
        """Forget all state, returning whether playback was in progress."""
        was_playing = self.playing
        self.playing = False
        self._clear()
        return was_playing

    def _clear(self) -> None:
        self._in_groove = False
        self._run_frames = 0
        self._silent_frames = 0
        # The chunks of the last GROOVE_SECONDS of playback, as (frames, audible), and their totals.
        self._recent: deque[tuple[int, bool]] = deque()
        self._recent_frames = 0
        self._audible_frames = 0
