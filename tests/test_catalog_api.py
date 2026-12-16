from datetime import datetime, timedelta, timezone
from io import BytesIO
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from PIL import Image

from gif_finder.app import create_app

MEDIA = "/api/v1/media"
TAGS = "/api/v1/tags"
AUTHORS = "/api/v1/authors"


@pytest.fixture
def client(engine, settings):
    with TestClient(create_app(settings)) as api:
        yield api


def upload(client, filename, *, tags, size=(20, 10), color="blue", animate=False, **metadata):
    format = filename.rsplit(".", 1)[-1].upper()
    with BytesIO() as buffer, Image.new("RGB", size, color) as first:
        if animate:
            with Image.new("RGB", size, "yellow") as second:
                first.save(
                    buffer, format=format, save_all=True, append_images=[second], duration=100
                )
        else:
            first.save(buffer, format=format)
        original = buffer.getvalue()
    response = client.post(
        MEDIA, files={"file": (filename, original)}, data={"tags": tags, **metadata}
    )
    assert response.status_code == 201, response.text
    return response.json(), original


def test_search_filters_and_pagination(client):
    author = client.post(AUTHORS, json={"discord_username": "CreatorOne"}).json()
    gif, _ = upload(
        client,
        "dance.gif",
        tags=["Dance", "Laugh"],
        size=(30, 20),
        animate=True,
        author_id=author["id"],
        title="Happy moment",
    )
    webp, _ = upload(
        client,
        "literal%_clip.webp",
        tags=["dance"],
        size=(20, 10),
        description="Stream highlight",
    )
    other, _ = upload(client, "other.webp", tags=["laugh"], size=(20, 10), color="green")

    def search(params):
        response = client.get(MEDIA, params=params)
        assert response.status_code == 200, response.text
        return response.json()

    def ids(page):
        return [item["media_id"] for item in page["items"]]

    assert ids(search({"tag": ["DANCE", "laugh", "dance"]})) == [gif["media_id"]]
    assert ids(search({"tag": ["dance", "unrecognized"], "tag_mode": "any"})) == [
        webp["media_id"],
        gif["media_id"],
    ]
    assert search({"tag": ["dance", "unrecognized"]})["total"] == 0
    for term, result in [
        ("happy", gif),
        ("creatorone", gif),
        ("highlight", webp),
        ("%_", webp),
    ]:
        assert ids(search({"q": term})) == [result["media_id"]]
    assert search({"q": "laugh"})["total"] == 2
    assert ids(
        search(
            {
                "author_id": author["id"],
                "format": "gif",
                "is_animated": True,
                "has_transparency": False,
                "min_width": 30,
                "max_height": 20,
                "min_duration_ms": 200,
                "max_duration_ms": 200,
                "min_average_fps": 10,
                "max_average_fps": 10,
                "min_file_size_bytes": gif["file_size_bytes"],
            }
        )
    ) == [gif["media_id"]]
    assert (
        search({"created_to": (datetime.now(timezone.utc) - timedelta(days=1)).isoformat()})[
            "total"
        ]
        == 0
    )
    assert ids(search({"format": "webp", "is_animated": False})) == [
        other["media_id"],
        webp["media_id"],
    ]
    page = search({"sort": "resolution", "direction": "asc", "limit": 1})
    assert (page["limit"], page["offset"], page["total"]) == (1, 0, 3)
    order = ids(page) + ids(
        search({"sort": "resolution", "direction": "asc", "limit": 1, "offset": 1})
    )
    assert order == sorted([webp["media_id"], other["media_id"]])
    assert ids(search({"sort": "average_fps", "direction": "asc", "limit": 1})) == [gif["media_id"]]
    assert search({"offset": 100})["items"] == []
    for invalid in ({"limit": 101}, {"min_width": 50, "max_width": 10}, {"sort": "sha256"}):
        assert client.get(MEDIA, params=invalid).status_code == 422


def test_edit_catalog_metadata_and_preserve_technical_snapshot(client):
    original, _ = upload(client, "before.webp", tags=["old"])
    url = f"{MEDIA}/{original['media_id']}"
    author = client.post(AUTHORS, json={"discord_username": "ClipMaker"}).json()
    response = client.patch(
        url,
        json={
            "title": "New title",
            "description": "New notes",
            "source_url": "https://example.com/clip",
            "author_id": author["id"],
            "tags": [" Straße ", "STRASSE", "laugh"],
        },
    )
    assert response.status_code == 200, response.text
    result = response.json()
    assert result["author"] == author
    assert result["tags"] == ["laugh", "Straße"]
    assert result["updated_at"] > original["created_at"]
    assert result["source_url"] == "https://example.com/clip"
    for name in ("sha256", "original_filename", "file_size_bytes", "format", "width", "created_at"):
        assert result[name] == original[name]
    for bad_edit in (
        {"tags": []},
        {"tags": None},
        {"tags": ["a", "b", "c", "d", "e", "f"]},
        {"width": 1},
        {"original_filename": "new.webp"},
        {"title": "Rolled back", "author_id": str(uuid4()), "tags": ["also rolled back"]},
    ):
        assert client.patch(url, json=bad_edit).status_code == 422
    assert client.get(url).json() == result
    assert client.get(MEDIA, params={"tag": "old"}).json()["total"] == 0
    assert client.get(MEDIA, params={"tag": "STRASSE"}).json()["total"] == 1
    cleared = client.patch(url, json={"title": None, "description": None, "author_id": None}).json()
    assert cleared["title"] is None and cleared["description"] is None and cleared["author"] is None
    assert cleared["tags"] == result["tags"]


def test_tag_and_author_management(client):
    tag = client.post(TAGS, json={"name": " Dance "}).json()
    unused = client.post(TAGS, json={"name": "unused"}).json()
    tag_url = f"{TAGS}/{tag['id']}"
    assert client.get(tag_url).json()["normalized_name"] == "dance"
    assert client.post(TAGS, json={"name": "ＤＡＮＣＥ"}).status_code == 409
    assert client.patch(tag_url, json={"name": "unused"}).status_code == 409
    author_body = {"discord_username": "Editor", "discord_user_id": "123456"}
    author = client.post(AUTHORS, json=author_body).json()
    author_url = f"{AUTHORS}/{author['id']}"
    assert client.post(AUTHORS, json=author_body).status_code == 409
    assert client.get(author_url).json() == author
    assert client.patch(author_url, json={"discord_username": None}).status_code == 422
    record, _ = upload(client, "clip.webp", tags=["dance"], author_id=author["id"])

    assert client.patch(tag_url, json={"name": "Reaction"}).json()["id"] == tag["id"]
    assert (
        client.patch(author_url, json={"discord_username": "NewName"}).json()["discord_user_id"]
        == "123456"
    )
    detail = client.get(f"{MEDIA}/{record['media_id']}").json()
    assert detail["tags"] == ["Reaction"]
    assert detail["author"]["discord_username"] == "NewName"
    assert client.get(TAGS, params={"q": "reaction", "limit": 1}).json()["total"] == 1
    assert client.get(AUTHORS, params={"q": "newname"}).json()["total"] == 1
    assert client.delete(tag_url).status_code == 409
    assert client.delete(author_url).status_code == 409
    assert client.delete(f"{TAGS}/{unused['id']}").status_code == 204
    client.patch(f"{MEDIA}/{record['media_id']}", json={"author_id": None, "tags": ["replacement"]})
    assert client.delete(author_url).status_code == 204
    assert client.delete(tag_url).status_code == 204
    assert client.get(tag_url).status_code == 404
    assert client.get(author_url).status_code == 404


def test_original_delivery_and_trash_restore(client):
    record, original = upload(client, "preview.gif", tags=["watch"])
    url = f"{MEDIA}/{record['media_id']}"
    content = url + "/content"
    inline = client.get(content)
    assert inline.content == original
    assert inline.headers["Content-Type"] == "image/gif"
    assert inline.headers["Content-Disposition"] == 'inline; filename="preview.gif"'
    assert client.head(content).headers["Content-Length"] == str(len(original))
    span = client.get(content, headers={"Range": "bytes=0-5"})
    assert span.status_code == 206 and span.content == original[:6]
    assert client.get(content, headers={"Range": "bytes=9999999-"}).status_code == 416
    renamed = client.get(content, params={"download": "true", "filename": "Custom name.gif"})
    assert renamed.content == original
    assert (
        renamed.headers["Content-Disposition"] == "attachment; filename*=utf-8''Custom%20name.gif"
    )
    assert (
        client.get(content, params={"download": "true", "filename": "../file.gif"}).status_code
        == 422
    )
    assert client.get(url).json()["original_filename"] == "preview.gif"

    assert client.delete(url).status_code == 204
    assert client.get(url).status_code == 404
    assert client.get(content).status_code == 404
    assert client.patch(url, json={"title": "hidden"}).status_code == 404
    assert client.get(MEDIA).json()["total"] == 0
    trashed = client.get(url, params={"include_trashed": "true"}).json()
    assert trashed["deleted_at"] and trashed["content_url"] is None
    assert client.delete(url).status_code == 204
    assert client.get(MEDIA, params={"state": "trashed", "tag": "watch"}).json()["items"] == [
        trashed
    ]
    assert client.get(MEDIA, params={"state": "all"}).json()["total"] == 1
    duplicate = client.post(
        MEDIA, files={"file": ("preview.gif", original)}, data={"tags": "watch"}
    )
    assert duplicate.status_code == 409
    assert duplicate.json()["detail"]["media_id"] == record["media_id"]
    restored = client.post(url + "/restore").json()
    assert restored["deleted_at"] is None and restored["content_url"] == content
    assert client.post(url + "/restore").json() == restored
    assert client.get(content).content == original
    assert client.post(f"{MEDIA}/{uuid4()}/restore").status_code == 404


def test_content_with_missing_original_returns_404(client, settings, tmp_path):
    record, _ = upload(client, "stored.webp", tags=["watch"])
    digest = record["sha256"]
    path = settings.media_root / "originals" / digest[:2] / digest[2:4] / f"{digest}.webp"
    path.unlink()
    url = f"{MEDIA}/{record['media_id']}"
    assert client.get(url + "/content").status_code == 404
    outside = tmp_path / "outside.webp"
    outside.write_bytes(b"private file")
    path.symlink_to(outside)
    assert client.get(url + "/content").status_code == 404
    assert client.get(url).status_code == 200


def test_editable_filename_search_and_download(client, settings):
    first, original = upload(client, "same.webp", tags=["dance"])
    second, _ = upload(client, "same.webp", tags=["dance"], color="green")
    assert first["media_id"] != second["media_id"]
    assert first["author_id"] is None and second["author_id"] is None
    assert first["filename"] == first["original_filename"] == "same.webp"
    stored = sorted(settings.media_root.glob("originals/*/*/*"))

    url = f"{MEDIA}/{first['media_id']}"
    renamed = client.patch(url, json={"filename": "Renamed.webp"})
    assert renamed.status_code == 200, renamed.text
    assert renamed.json()["original_filename"] == "same.webp"
    assert renamed.json()["filename"] == "Renamed.webp"
    assert sorted(settings.media_root.glob("originals/*/*/*")) == stored
    assert client.get(MEDIA, params={"filename": "same", "tag": "dance"}).json()["total"] == 2
    assert client.get(MEDIA, params={"filename": "RENAMED"}).json()["items"] == [renamed.json()]
    assert client.get(MEDIA, params={"q": "renamed"}).json()["total"] == 1
    assert client.get(MEDIA, params={"filename": "dance"}).json()["total"] == 0

    content = url + "/content"
    default = client.get(content, params={"download": True})
    assert default.headers["Content-Disposition"] == 'attachment; filename="Renamed.webp"'
    one_off = client.get(content, params={"download": True, "filename": "copy.webp"})
    assert one_off.headers["Content-Disposition"] == 'attachment; filename="copy.webp"'
    assert default.content == one_off.content == original
    assert client.get(url).json() == renamed.json()
    assert client.patch(url, json={"filename": "../bad.webp"}).status_code == 422
    assert client.patch(url, json={"filename": None}).json()["filename"] == "same.webp"
