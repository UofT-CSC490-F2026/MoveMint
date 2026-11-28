import io

import pytest

from backend.app.config import Settings
from backend.app.speech import FolderCache, OffVoice, PollyVoice, S3Cache, clip_key, make_cache, make_voice, ssml


class FakePolly:
    def __init__(self, fail=False):
        self.calls, self.fail = [], fail

    def synthesize_speech(self, **kwargs):
        if self.fail:
            raise TimeoutError("read timed out")
        self.calls.append(kwargs)
        return {"AudioStream": io.BytesIO(b"ID3 mp3 of " + kwargs["Text"].encode())}


def test_speech_needs_sign_in(client):
    response = client.post("/api/speech", json={"text": "Hold."})
    assert response.status_code == 401
    assert response.json()["code"] == "signed_out"


def test_speech_off_by_default(app, patient_client):
    assert isinstance(app.state.voice, OffVoice)
    response = patient_client.post("/api/speech", json={"text": "Hold."})
    assert response.status_code == 503
    assert response.json()["code"] == "speech_off"


def test_speech_returns_polly_audio_and_caches_it(app, patient_client, tmp_path):
    polly = FakePolly()
    app.state.voice = PollyVoice("Joanna", "neural", FolderCache(tmp_path), polly=polly)

    first = patient_client.post("/api/speech", json={"text": "  Rest  for a\nmoment. "})
    assert first.status_code == 200
    assert first.headers["content-type"] == "audio/mpeg"
    assert first.headers["cache-control"].startswith("private")
    assert first.content.startswith(b"ID3")
    assert polly.calls == [{"Text": '<speak><prosody rate="90%">Rest for a moment.</prosody></speak>',
                            "TextType": "ssml", "OutputFormat": "mp3", "VoiceId": "Joanna", "Engine": "neural"}]
    # Named by a hash: the words never appear in the cache.
    assert [p.name for p in tmp_path.iterdir()] == [clip_key("neural", "Joanna", "Rest for a moment.")]

    again = patient_client.post("/api/speech", json={"text": "Rest for a moment."})
    assert again.content == first.content
    assert len(polly.calls) == 1


def test_clinicians_can_use_it_too(app, clinician_client):
    app.state.voice = PollyVoice("Joanna", "neural", make_cache(None), polly=FakePolly())
    assert clinician_client.post("/api/speech", json={"text": "Read this to me"}).status_code == 200


def test_polly_failure_is_a_plain_502(app, patient_client):
    app.state.voice = PollyVoice("Joanna", "neural", make_cache(None), polly=FakePolly(fail=True))
    response = patient_client.post("/api/speech", json={"text": "Hold."})
    assert response.status_code == 502
    assert response.json()["code"] == "speech_failed"


def test_broken_cache_still_speaks(app, patient_client):
    class Broken:
        def get(self, key):
            raise OSError("disk")

        def put(self, key, audio):
            raise OSError("disk")

    app.state.voice = PollyVoice("Joanna", "neural", Broken(), polly=FakePolly())
    assert patient_client.post("/api/speech", json={"text": "Hold."}).status_code == 200


@pytest.mark.parametrize("text", ["", "   ", "x" * 1501])
def test_bad_text(app, patient_client, text):
    app.state.voice = PollyVoice("Joanna", "neural", make_cache(None), polly=FakePolly())
    response = patient_client.post("/api/speech", json={"text": text})
    assert response.status_code == 422


def test_ssml_escapes_text():
    assert ssml("Feet & knees <apart>") == \
        '<speak><prosody rate="90%">Feet &amp; knees &lt;apart&gt;</prosody></speak>'


def test_clip_key_depends_on_voice():
    assert clip_key("neural", "Joanna", "Hold.") != clip_key("neural", "Matthew", "Hold.")


def test_settings():
    settings = Settings.from_env({"SPEECH_MODE": "aws", "SPEECH_VOICE": "Matthew",
                                  "SPEECH_CACHE_URI": "s3://clips/speech/"})
    voice = make_voice(settings)
    assert isinstance(voice, PollyVoice)
    assert (voice.voice, voice.engine) == ("Matthew", "neural")
    assert isinstance(voice.cache, S3Cache)
    assert (voice.cache.bucket, voice.cache.prefix) == ("clips", "speech")
    assert isinstance(make_voice(Settings.from_env({})), OffVoice)
    with pytest.raises(ValueError):
        Settings.from_env({"SPEECH_MODE": "loud"})
    with pytest.raises(ValueError):
        Settings.from_env({"SPEECH_ENGINE": "robot"})
