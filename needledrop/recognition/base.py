from pathlib import Path
from typing import Protocol

from needledrop.models import TrackInfo


class RecognitionRefused(Exception):
    """The service is refusing requests for now, so sending more of them would not help."""


class Recognizer(Protocol):
    async def recognize(self, wav_path: Path) -> TrackInfo | None: ...

    async def close(self) -> None: ...
