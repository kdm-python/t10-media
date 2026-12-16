from io import BytesIO
from uuid import UUID

from alembic import command
from fastapi.testclient import TestClient
from PIL import Image

from gif_finder.app import create_app


def test_documented_catalog_lifecycle_from_empty_database(settings, migration_config):
    assert not settings.sqlite_db_path.exists()
    command.upgrade(migration_config, "head")
    command.check(migration_config)

    with BytesIO() as data, Image.new("RGB", (16, 9), "green") as image:
        image.save(data, format="WEBP")
        original = data.getvalue()

    app = create_app(settings)
    with TestClient(app) as client:
        docs = client.get("/docs")
        assert docs.status_code == 200 and "/openapi.json" in docs.text
        operations = client.get("/openapi.json").json()["paths"]
        for path, methods in {
            "/api/v1/media": {"get", "post"},
            "/api/v1/media/import-url": {"post"},
            "/api/v1/media/{media_id}": {"get", "patch", "delete"},
            "/api/v1/media/{media_id}/content": {"get"},
            "/api/v1/media/{media_id}/restore": {"post"},
            "/api/v1/authors": {"get", "post"},
            "/api/v1/tags": {"get", "post"},
        }.items():
            assert methods <= operations[path].keys()

        media = "/api/v1/media"
        upload_body = operations[media]["post"]["requestBody"]["content"]["multipart/form-data"]
        assert upload_body["encoding"]["tags"] == {"style": "form", "explode": True}
        assert client.get(media).json()["total"] == 0
        created = client.post(
            media, files={"file": ("acceptance.webp", original)}, data={"tags": ["dance", "test"]}
        )
        assert created.status_code == 201
        record = created.json()
        media_id = UUID(record["media_id"])
        detail = f"{media}/{media_id}"
        content = f"{detail}/content"
        assert (record["width"], record["height"], record["frame_count"]) == (16, 9, 1)
        assert record["original_filename"] == "acceptance.webp"
        assert record["author_id"] is None
        assert record["tags"] == ["dance", "test"]

        author = client.post("/api/v1/authors", json={"discord_username": "clipmaker"})
        assert author.status_code == 201
        author_id = author.json()["id"]
        edited = client.patch(
            detail,
            json={
                "filename": "renamed.webp",
                "author_id": author_id,
                "tags": ["dance", "reaction"],
            },
        )
        assert edited.status_code == 200
        results = client.get(
            media,
            params={
                "filename": "renamed",
                "author_id": author_id,
                "tag": ["dance", "reaction"],
            },
        ).json()
        assert [item["media_id"] for item in results["items"]] == [str(media_id)]
        assert client.get(detail).json()["sha256"] == record["sha256"]

        copy = client.get(content, params={"download": True, "filename": "copy.webp"})
        assert copy.content == original
        assert copy.headers["Content-Disposition"] == 'attachment; filename="copy.webp"'
        assert client.get(detail).json()["filename"] == "renamed.webp"
        assert client.delete(detail).status_code == 204
        assert client.get(content).status_code == 404
        assert client.get(media).json()["total"] == 0
        trashed = client.get(media, params={"state": "trashed"}).json()
        assert [item["media_id"] for item in trashed["items"]] == [str(media_id)]
        restored = client.post(f"{detail}/restore")
        assert restored.status_code == 200 and restored.json()["deleted_at"] is None

    with TestClient(create_app(settings)) as client:
        persisted = client.get(detail).json()
        assert persisted["author"]["id"] == author_id
        assert persisted["tags"] == ["dance", "reaction"]
        assert client.get(content, params={"download": True}).headers["Content-Disposition"] == (
            'attachment; filename="renamed.webp"'
        )
        assert client.get(content).content == original
