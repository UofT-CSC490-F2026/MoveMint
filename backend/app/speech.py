"""Spoken coaching in a natural voice: text in, MP3 out, from Amazon Polly's neural voices.

  POST /api/speech      anyone signed in: {text} -> audio/mpeg

The frontend (frontend/src/lib/speech/speech.js) plays this audio and falls back to the browser's own voice
when it's off, slow or fails, so coaching never goes silent.

Most of what the app says is the same few hundred lines ("Hold.", "3.", an exercise's instructions),
so each clip is made once and kept in SPEECH_CACHE_URI (a folder, or s3://bucket/prefix). Clips are
named by a hash of the voice, engine and text, so the text itself never appears in a key or the log.

The text is sent in the body, not the address, so nothing a patient hears ends up in CloudFront or
Lambda request logs.

SPEECH_MODE:
  off (default)  503 speech_off: the frontend uses the browser voice
  aws            Polly (needs polly:SynthesizeSpeech, and s3:GetObject/PutObject on the cache)
"""

from hashlib import sha256
from http import HTTPStatus
import logging
from pathlib import Path
from xml.sax.saxutils import escape

from fastapi import APIRouter, Depends, Request
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import Response
from pydantic import BaseModel, Field

from .deps import ApiError, get_claims

LOGGER = logging.getLogger("movemint.speech")
router = APIRouter(prefix="/api")

MAX_TEXT = 1500  # the longest line now (the safety check) is well under this; Polly takes 3000
# A little slower than normal, as the browser voice was (rate 0.9), for older listeners.
RATE = "90%"


class SpeechIn(BaseModel):
    text: str = Field(min_length=1, max_length=MAX_TEXT)


def ssml(text):
    return f'<speak><prosody rate="{RATE}">{escape(text)}</prosody></speak>'


def clip_key(engine, voice, text):
    return sha256(f"{engine}|{voice}|{RATE}|{text}".encode()).hexdigest() + ".mp3"


# ------------------------------------------------------------------------------------------------- caches

class NoCache:
    def get(self, key):
        return None

    def put(self, key, audio):
        pass


class FolderCache:
    def __init__(self, folder):
        self.folder = Path(folder)

    def get(self, key):
        path = self.folder / key
        return path.read_bytes() if path.exists() else None

    def put(self, key, audio):
        self.folder.mkdir(parents=True, exist_ok=True)
        tmp = self.folder / f".{key}.tmp"
        tmp.write_bytes(audio)
        tmp.replace(self.folder / key)


class S3Cache:
    def __init__(self, uri, client=None):
        bucket, _, prefix = uri.removeprefix("s3://").partition("/")
        self.bucket, self.prefix = bucket, prefix.strip("/")
        self._s3 = client

    def _client(self):
        if self._s3 is None:
            import boto3
            from botocore.config import Config

            self._s3 = boto3.client("s3", config=Config(connect_timeout=2, read_timeout=3,
                                                        retries={"max_attempts": 2}))
        return self._s3

    def _key(self, key):
        return f"{self.prefix}/{key}" if self.prefix else key

    def get(self, key):
        s3 = self._client()
        try:
            return s3.get_object(Bucket=self.bucket, Key=self._key(key))["Body"].read()
        except s3.exceptions.NoSuchKey:
            return None

    def put(self, key, audio):
        self._client().put_object(Bucket=self.bucket, Key=self._key(key), Body=audio,
                                  ContentType="audio/mpeg")


def make_cache(uri):
    if not uri:
        return NoCache()
    if uri.startswith("s3://"):
        return S3Cache(uri)
    return FolderCache(uri)


# ------------------------------------------------------------------------------------------------- voices

class SpeechOff(Exception):
    pass


class OffVoice:
    mode = "off"

    def synthesize(self, text):
        raise SpeechOff()


class PollyVoice:
    """Amazon Polly. The client is made on first use (boto3 comes with the Lambda runtime)."""

    mode = "aws"

    def __init__(self, voice, engine, cache, *, polly=None):
        self.voice, self.engine, self.cache = voice, engine, cache
        self._polly = polly

    def _client(self):
        if self._polly is None:
            import boto3
            from botocore.config import Config

            self._polly = boto3.client("polly", config=Config(connect_timeout=2, read_timeout=5,
                                                              retries={"max_attempts": 2}))
        return self._polly

    def synthesize(self, text):
        key = clip_key(self.engine, self.voice, text)
        try:
            audio = self.cache.get(key)
        except Exception as exc:  # a broken cache only costs a fresh clip
            LOGGER.warning("speech cache read failed (%s): %s", key, type(exc).__name__)
            audio = None
        if audio:
            return audio
        result = self._client().synthesize_speech(
            Text=ssml(text), TextType="ssml", OutputFormat="mp3", VoiceId=self.voice, Engine=self.engine)
        audio = result["AudioStream"].read()
        try:
            self.cache.put(key, audio)
        except Exception as exc:
            LOGGER.warning("speech cache write failed (%s): %s", key, type(exc).__name__)
        return audio


def make_voice(settings):
    if settings.speech_mode == "aws":
        return PollyVoice(settings.speech_voice, settings.speech_engine, make_cache(settings.speech_cache_uri))
    return OffVoice()


# ----------------------------------------------------------------------------------------------- endpoint

@router.post("/speech")
async def speech(body: SpeechIn, request: Request, claims=Depends(get_claims)):
    text = " ".join(body.text.split())
    if not text:
        raise ApiError(HTTPStatus.UNPROCESSABLE_ENTITY, "There's nothing to say.", "invalid_request")
    voice = request.app.state.voice
    try:
        audio = await run_in_threadpool(voice.synthesize, text)
    except SpeechOff:
        raise ApiError(HTTPStatus.SERVICE_UNAVAILABLE, "The coaching voice is off.", "speech_off") from None
    except Exception as exc:  # Polly errors and timeouts: the browser voice takes over
        LOGGER.warning("speech failed: %s: %s", type(exc).__name__, exc)
        raise ApiError(HTTPStatus.BAD_GATEWAY, "The coaching voice isn't available right now.",
                       "speech_failed") from None
    # Private: it's behind sign-in. A clip never changes for the same text, so the browser may keep it.
    return Response(audio, media_type="audio/mpeg", headers={"Cache-Control": "private, max-age=86400"})
