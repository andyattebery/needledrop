import logging
from pathlib import Path

from shazamio import Shazam
from shazamio.client import HTTPClient
from shazamio.exceptions import RateLimited

from needledrop.models import TrackInfo
from needledrop.recognition.base import RecognitionRefused

logger = logging.getLogger(__name__)


class ShazamIORecognizer:
    def __init__(self) -> None:
        # The client Shazam() makes itself repeats a refused request (HTTP 429) for a minute. This one, by default,
        # repeats only server errors, twice.
        self._http = HTTPClient()
        self._shazam = Shazam(http_client=self._http)

    async def close(self) -> None:
        """Close the client's HTTP session, which it opens with the first recognition."""
        await self._http.close()

    async def recognize(self, wav_path: Path) -> TrackInfo | None:
        try:
            result = await self._shazam.recognize(str(wav_path))
        except RateLimited as e:
            raise RecognitionRefused("too many requests to Shazam") from e
        track = result.get("track")
        if not track:
            return None

        title = track.get("title")
        artist = track.get("subtitle")
        if not title or not artist:
            return None

        album = self._extract_album(track)
        artwork_url = track.get("images", {}).get("coverart")

        return TrackInfo(
            title=title,
            artist=artist,
            album=album,
            artwork_url=artwork_url,
        )

    def _extract_album(self, track: dict) -> str | None:
        for section in track.get("sections", []):
            if section.get("type") != "SONG":
                continue
            for item in section.get("metadata", []):
                if item.get("title") == "Album":
                    return item.get("text")
        return None
