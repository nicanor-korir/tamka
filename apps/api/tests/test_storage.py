"""tamka.storage: key layout, the in-memory fake, and signed URLs (no network needed)."""

from urllib.parse import parse_qs, urlparse

import pytest
from botocore.stub import Stubber

from tamka.core.settings import Settings
from tamka.storage import InMemoryObjectStore, ObjectStore, S3ObjectStore, audio_key

SHA = "ab12cd34ef56" + "0" * 52


def test_audio_key_layout() -> None:
    assert audio_key("ki", "ki.u01.l01.i01", "synthetic", SHA) == (
        "audio/ki/ki.u01.l01.i01/synthetic-ab12cd34ef56.opus"
    )
    assert audio_key("kln-nandi", "kln-nandi.chamgei", "native", SHA).startswith(
        "audio/kln-nandi/kln-nandi.chamgei/native-"
    )


@pytest.mark.parametrize(
    ("lang", "target", "sha"),
    [("ki", "../etc", SHA), ("ki", "a/b", SHA), ("", "x", SHA), ("ki", "x", "nothex")],
)
def test_audio_key_rejects_unsafe_parts(lang: str, target: str, sha: str) -> None:
    with pytest.raises(ValueError):
        audio_key(lang, target, "native", sha)


def test_in_memory_store_round_trip() -> None:
    store: ObjectStore = InMemoryObjectStore()
    assert store.head_metadata("k") is None
    store.put("k", b"x", content_type="audio/ogg", metadata={"model": "m"})
    assert store.head_metadata("k") == {"model": "m"}


def test_presigned_url_is_signed_for_an_hour() -> None:
    settings = Settings(
        s3_endpoint_url="http://localhost:9000",
        s3_bucket="tamka-local",
        s3_access_key_id="tamka",
        s3_secret_access_key="tamka-local-secret",
    )
    url = S3ObjectStore.from_settings(settings).presigned_get_url("audio/ki/x/native-a.opus")
    parsed = urlparse(url)
    assert parsed.path == "/tamka-local/audio/ki/x/native-a.opus"  # path-style for SeaweedFS
    query = parse_qs(parsed.query)
    assert query["X-Amz-Expires"] == ["3600"]
    assert "X-Amz-Signature" in query


def test_signed_urls_use_the_public_endpoint_when_set() -> None:
    """Staging on one server: the API talks to storage internally, browsers get media.<host>."""
    internal = S3ObjectStore.from_settings(
        Settings(s3_endpoint_url="http://storage:9000", s3_bucket="tamka-staging")
    )
    assert internal.presigned_get_url("a/b.opus").startswith(
        "http://storage:9000/tamka-staging/a/b.opus?"
    )
    public = S3ObjectStore.from_settings(
        Settings(
            s3_endpoint_url="http://storage:9000",
            s3_bucket="tamka-staging",
            s3_public_endpoint_url="https://media.staging.example.com",
        )
    )
    url = public.presigned_get_url("a/b.opus")
    assert url.startswith("https://media.staging.example.com/tamka-staging/a/b.opus?")
    assert public.client.meta.endpoint_url == "http://storage:9000"


def test_audio_key_carries_the_recording_extension() -> None:
    """Browser recordings are stored as recorded (M7-08): the key says what the file is."""
    assert audio_key("sw", "sw.u01.l01.i01", "native", SHA, "webm") == (
        "audio/sw/sw.u01.l01.i01/native-ab12cd34ef56.webm"
    )
    assert audio_key("sw", "x", "native", SHA, "m4a").endswith(".m4a")
    with pytest.raises(ValueError, match="extension"):
        audio_key("sw", "x", "native", SHA, "exe")


def test_in_memory_store_delete_is_idempotent() -> None:
    store = InMemoryObjectStore()
    store.put("k", b"x", content_type="audio/webm")
    store.delete("k")
    assert store.head_metadata("k") is None
    store.delete("k")  # a missing key is not an error
    assert store.deletes == 2


def test_s3_delete_calls_delete_object() -> None:
    store = S3ObjectStore.from_settings(
        Settings(s3_endpoint_url="http://localhost:9000", s3_bucket="tamka-local")
    )
    with Stubber(store.client) as stub:
        stub.add_response(
            "delete_object", {}, {"Bucket": "tamka-local", "Key": "audio/sw/x/native-a.webm"}
        )
        store.delete("audio/sw/x/native-a.webm")
        stub.assert_no_pending_responses()
