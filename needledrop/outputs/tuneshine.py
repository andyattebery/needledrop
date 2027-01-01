import asyncio
import io
import json
import logging

import aiohttp
from PIL import Image

from needledrop.models import TrackInfo

logger = logging.getLogger(__name__)

TIMEOUT = aiohttp.ClientTimeout(total=5)


def _to_webp(raw: bytes) -> bytes:
    img = Image.open(io.BytesIO(raw))
    img = img.resize((64, 64), Image.LANCZOS)
    buf = io.BytesIO()
    img.save(buf, format="WebP")
    return buf.getvalue()


class TuneshineOutput:
    def __init__(self, host: str, session: aiohttp.ClientSession) -> None:
        self._url = f"http://{host}"
        self._session = session

    async def on_track_recognized(self, track: TrackInfo) -> None:
        metadata = {
            "trackName": track.title,
            "artistName": track.artist,
        }
        if track.album:
            metadata["albumName"] = track.album

        if track.artwork_url:
            image_bytes = await self._download_and_convert(track.artwork_url)
            if image_bytes:
                await self._post_multipart(image_bytes, metadata)
                return

        await self._post_json(metadata)

    async def on_playback_started(self) -> None:
        pass

    async def on_playback_stopped(self) -> None:
        try:
            await self._session.delete(
                f"{self._url}/image", timeout=TIMEOUT
            )
        except Exception as e:
            logger.warning("Tuneshine DELETE /image failed: %s", e)

    async def _download_and_convert(self, url: str) -> bytes | None:
        try:
            async with self._session.get(url, timeout=TIMEOUT) as resp:
                if resp.status != 200:
                    return None
                raw = await resp.read()
        except Exception as e:
            logger.warning("Artwork download failed: %s", e)
            return None

        try:
            # On a thread, so that the capture is still read meanwhile. The first conversion also loads Pillow's
            # plugins: 4 s from a Pi's SD card, twice what its sound card buffers.
            return await asyncio.to_thread(_to_webp, raw)
        except Exception as e:
            logger.warning("Artwork conversion failed: %s", e)
            return None

    async def _post_multipart(self, image: bytes, metadata: dict) -> None:
        data = aiohttp.FormData()
        # The filename keeps the artwork a file field: aiohttp 4 sends bytes without one as a plain field.
        data.add_field("image", image, filename="image", content_type="image/webp")
        data.add_field("metadata", json.dumps(metadata))
        try:
            await self._session.post(
                f"{self._url}/image", data=data, timeout=TIMEOUT
            )
        except Exception as e:
            logger.warning("Tuneshine POST /image (multipart) failed: %s", e)

    async def _post_json(self, metadata: dict) -> None:
        try:
            await self._session.post(
                f"{self._url}/image", json=metadata, timeout=TIMEOUT
            )
        except Exception as e:
            logger.warning("Tuneshine POST /image (json) failed: %s", e)
