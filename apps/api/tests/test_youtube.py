import httpx
import pytest

from app.core.errors import ApiError
from app.services import youtube


@pytest.mark.parametrize(
    "url,expected",
    [
        ("https://www.youtube.com/watch?v=dQw4w9WgXcQ", "dQw4w9WgXcQ"),
        ("youtube.com/watch?v=dQw4w9WgXcQ&t=42s", "dQw4w9WgXcQ"),
        ("https://youtu.be/dQw4w9WgXcQ?si=abc", "dQw4w9WgXcQ"),
        ("https://www.youtube.com/shorts/dQw4w9WgXcQ", "dQw4w9WgXcQ"),
        ("https://www.youtube.com/live/dQw4w9WgXcQ", "dQw4w9WgXcQ"),
        ("https://m.youtube.com/embed/dQw4w9WgXcQ", "dQw4w9WgXcQ"),
        ("https://vimeo.com/123", None),
        ("https://www.youtube.com/watch?v=short", None),
        ("https://www.youtube.com/@channel", None),
        ("", None),
    ],
)
def test_parse_video_id(url, expected):
    assert youtube.parse_video_id(url) == expected


@pytest.mark.parametrize("iso,sec", [("PT1H2M3S", 3723), ("PT45S", 45), ("P1DT1M", 86460), ("PT10M", 600), ("bogus", 0)])
def test_parse_iso_duration(iso, sec):
    assert youtube.parse_iso_duration(iso) == sec


def _item(**over):
    item = {
        "snippet": {"title": "T", "channelTitle": "C", "liveBroadcastContent": "none", "thumbnails": {}},
        "contentDetails": {"duration": "PT20M"},
        "status": {"privacyStatus": "public", "uploadStatus": "processed"},
    }
    for path, value in over.items():
        section, key = path.split("__")
        item[section][key] = value
    return item


def test_assess_rules():
    assert youtube._assess(_item())[0] is True
    assert youtube._assess(_item(status__privacyStatus="private"))[0] is False
    assert youtube._assess(_item(snippet__liveBroadcastContent="live"))[0] is False
    assert youtube._assess(_item(contentDetails__duration="PT10S"))[0] is False
    assert youtube._assess(_item(contentDetails__duration="PT9H"))[0] is False
    ok, reasons, _ = youtube._assess(_item(contentDetails__contentRating={"ytRating": "ytAgeRestricted"}))
    assert ok and any("Age-restricted" in r for r in reasons)


class _Resp:
    def __init__(self, status, data=None):
        self.status_code, self._data = status, data or {}

    def json(self):
        return self._data

    def raise_for_status(self):
        if self.status_code >= 400:
            raise httpx.HTTPStatusError("err", request=None, response=None)


def test_validate_with_api_key(monkeypatch):
    monkeypatch.setattr(youtube.get_settings(), "youtube_api_key", "k")
    monkeypatch.setattr(youtube.httpx, "get", lambda *a, **k: _Resp(200, {"items": [_item()]}))
    v = youtube.validate("https://youtu.be/dQw4w9WgXcQ")
    assert v.processable and v.duration_sec == 1200 and v.title == "T"
    assert v.media_access == "upload_required"


def test_validate_missing_video(monkeypatch):
    monkeypatch.setattr(youtube.get_settings(), "youtube_api_key", "k")
    monkeypatch.setattr(youtube.httpx, "get", lambda *a, **k: _Resp(200, {"items": []}))
    with pytest.raises(ApiError) as e:
        youtube.validate("https://youtu.be/dQw4w9WgXcQ")
    assert e.value.code == "video_unavailable"


def test_validate_oembed_fallback(monkeypatch):
    monkeypatch.setattr(youtube.httpx, "get", lambda *a, **k: _Resp(200, {"title": "Hello", "author_name": "Me"}))
    v = youtube.validate("https://youtu.be/dQw4w9WgXcQ")
    assert v.title == "Hello" and v.channel == "Me" and v.duration_sec == 0
    monkeypatch.setattr(youtube.httpx, "get", lambda *a, **k: _Resp(401))
    with pytest.raises(ApiError) as e:
        youtube.validate("https://youtu.be/dQw4w9WgXcQ")
    assert e.value.code == "video_restricted"


def test_invalid_url_rejected():
    with pytest.raises(ApiError) as e:
        youtube.validate("https://example.com")
    assert e.value.status == 422
