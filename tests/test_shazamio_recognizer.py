import random
from pathlib import Path
from unittest.mock import AsyncMock, patch

import pytest
from aiohttp import web
from aiohttp.test_utils import TestServer
from shazamio.misc import ShazamUrl

from needledrop.audio.capture import write_wav
from needledrop.recognition.base import RecognitionRefused
from needledrop.recognition.shazamio_recognizer import ShazamIORecognizer

SHAZAM_RESPONSE = {
    "track": {
        "title": "Let Your Love Grow Tall",
        "subtitle": "Passion Pit",
        "sections": [
            {"type": "SONG", "metadata": [{"title": "Album", "text": "Manners"}]}
        ],
        "images": {"coverart": "https://example.com/art.jpg"},
    }
}


@patch("needledrop.recognition.shazamio_recognizer.Shazam")
async def test_successful_recognition(mock_shazam_cls):
    mock_shazam = AsyncMock()
    mock_shazam.recognize.return_value = SHAZAM_RESPONSE
    mock_shazam_cls.return_value = mock_shazam

    recognizer = ShazamIORecognizer()
    track = await recognizer.recognize(Path("/tmp/test.wav"))

    assert track is not None
    assert track.title == "Let Your Love Grow Tall"
    assert track.artist == "Passion Pit"
    assert track.album == "Manners"
    assert track.artwork_url == "https://example.com/art.jpg"


@patch("needledrop.recognition.shazamio_recognizer.Shazam")
async def test_no_track_in_response(mock_shazam_cls):
    mock_shazam = AsyncMock()
    mock_shazam.recognize.return_value = {}
    mock_shazam_cls.return_value = mock_shazam

    recognizer = ShazamIORecognizer()
    track = await recognizer.recognize(Path("/tmp/test.wav"))
    assert track is None


@patch("needledrop.recognition.shazamio_recognizer.Shazam")
async def test_missing_title(mock_shazam_cls):
    mock_shazam = AsyncMock()
    mock_shazam.recognize.return_value = {
        "track": {"subtitle": "Artist", "sections": [], "images": {}}
    }
    mock_shazam_cls.return_value = mock_shazam

    recognizer = ShazamIORecognizer()
    track = await recognizer.recognize(Path("/tmp/test.wav"))
    assert track is None


@patch("needledrop.recognition.shazamio_recognizer.Shazam")
async def test_missing_artist(mock_shazam_cls):
    mock_shazam = AsyncMock()
    mock_shazam.recognize.return_value = {
        "track": {"title": "Song", "sections": [], "images": {}}
    }
    mock_shazam_cls.return_value = mock_shazam

    recognizer = ShazamIORecognizer()
    track = await recognizer.recognize(Path("/tmp/test.wav"))
    assert track is None


@patch("needledrop.recognition.shazamio_recognizer.Shazam")
async def test_no_song_section_album_is_none(mock_shazam_cls):
    mock_shazam = AsyncMock()
    mock_shazam.recognize.return_value = {
        "track": {
            "title": "Song",
            "subtitle": "Artist",
            "sections": [{"type": "OTHER"}],
            "images": {"coverart": "https://example.com/art.jpg"},
        }
    }
    mock_shazam_cls.return_value = mock_shazam

    recognizer = ShazamIORecognizer()
    track = await recognizer.recognize(Path("/tmp/test.wav"))
    assert track is not None
    assert track.album is None


@patch("needledrop.recognition.shazamio_recognizer.Shazam")
async def test_missing_images_artwork_is_none(mock_shazam_cls):
    mock_shazam = AsyncMock()
    mock_shazam.recognize.return_value = {
        "track": {
            "title": "Song",
            "subtitle": "Artist",
            "sections": [],
        }
    }
    mock_shazam_cls.return_value = mock_shazam

    recognizer = ShazamIORecognizer()
    track = await recognizer.recognize(Path("/tmp/test.wav"))
    assert track is not None
    assert track.artwork_url is None


@patch("needledrop.recognition.shazamio_recognizer.HTTPClient")
async def test_close_closes_the_http_client(mock_client_cls):
    # It keeps one HTTP session, which aiohttp reports as unclosed at exit unless it's closed.
    mock_client_cls.return_value.close = AsyncMock()

    await ShazamIORecognizer().close()

    mock_client_cls.return_value.close.assert_awaited_once_with()


@pytest.fixture
async def shazam(tmp_path):
    """Recognizes a sample against a local stand-in for Shazam, which gives each request the next status."""

    async def recognize(*statuses):
        statuses, requests = list(statuses), []

        async def answer(request):
            requests.append(request.path)
            status = statuses.pop(0)
            return web.json_response(SHAZAM_RESPONSE) if status == 200 else web.Response(status=status)

        app = web.Application()
        app.router.add_post("/tag", answer)
        sample = tmp_path / "sample.wav"
        write_wav(sample, random.Random(1).randbytes(16000 * 4 * 3), 16000)
        recognizer = ShazamIORecognizer()
        async with TestServer(app) as server:
            with patch.object(ShazamUrl, "SEARCH_FROM_FILE", str(server.make_url("/tag"))):
                try:
                    return await recognizer.recognize(sample), len(requests)
                except RecognitionRefused:
                    return RecognitionRefused, len(requests)
                finally:
                    await recognizer.close()

    return recognize


async def test_a_refused_request_is_not_repeated(shazam):
    assert await shazam(429, 200) == (RecognitionRefused, 1)


async def test_a_server_error_is_tried_again(shazam):
    track, requests = await shazam(503, 200)
    assert (track.title, requests) == ("Let Your Love Grow Tall", 2)
