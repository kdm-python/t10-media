from io import BytesIO
from socket import AF_INET, SOCK_STREAM

import httpx
import pytest
from fastapi.testclient import TestClient
from PIL import Image

from gif_finder.app import create_app
from gif_finder.services import download

MEDIA = "/api/v1/media"


@pytest.fixture
def webp():
    with BytesIO() as output, Image.new("RGB", (16, 9), "green") as image:
        image.save(output, format="WEBP")
        return output.getvalue()


def test_upload_and_duplicate(engine, settings, webp):
    with TestClient(create_app(settings)) as client:
        response = client.post(
            MEDIA,
            files={"file": ("hello.webp", webp, "application/octet-stream")},
            data={"tags": ["Dance", "dance", "laugh"], "title": "Hello"},
        )
        assert response.status_code == 201, response.text
        result = response.json()
        assert result["original_filename"] == "hello.webp"
        assert result["format"] == "webp"
        assert result["file_size_bytes"] == len(webp)
        assert result["tags"] == ["Dance", "laugh"]

        duplicate = client.post(
            MEDIA, files={"file": ("different.webp", webp)}, data={"tags": "other"}
        )
        assert duplicate.status_code == 409
        assert duplicate.json()["detail"]["media_id"] == result["media_id"]
    assert not list((settings.media_root / ".incoming").iterdir())


def test_invalid_uploads_do_not_publish_files(engine, settings, webp):
    with TestClient(create_app(settings)) as client:
        assert client.post(MEDIA, files={"file": ("hello.webp", webp)}).status_code == 422
        assert (
            client.post(
                MEDIA, files={"file": ("fake.webp", b"text")}, data={"tags": "dance"}
            ).status_code
            == 415
        )
        assert (
            client.post(
                MEDIA, files={"file": ("bad.webp", webp[:-4])}, data={"tags": "dance"}
            ).status_code
            == 422
        )
    assert not (settings.media_root / "originals").exists()
    assert not list((settings.media_root / ".incoming").iterdir())


def test_file_and_request_body_limits(engine, settings):
    settings.media_max_bytes = 10
    with TestClient(create_app(settings)) as client:
        assert (
            client.post(
                MEDIA, files={"file": ("hello.webp", b"x" * 11)}, data={"tags": "dance"}
            ).status_code
            == 413
        )
        response = client.post(
            MEDIA,
            content=(b"x" * 35000 for _ in range(2)),
            headers={"Content-Type": "multipart/form-data; boundary=boundary"},
        )
        assert response.status_code == 413
    assert not settings.media_root.exists()


def mock_dns(monkeypatch, *addresses):
    async def resolve(host, port, *, type):
        return [(AF_INET, SOCK_STREAM, 6, "", (address, port)) for address in addresses]

    monkeypatch.setattr(download.anyio, "getaddrinfo", resolve)


class RemoteBody(httpx.AsyncByteStream):
    def __init__(self, content):
        self.content = content
        self.closed = False

    async def __aiter__(self):
        yield self.content

    async def aclose(self):
        self.closed = True


def mock_remote(monkeypatch, handler):
    original = httpx.AsyncClient
    transport = httpx.MockTransport(handler)

    def client(**kwargs):
        assert kwargs["follow_redirects"] is False
        assert kwargs["trust_env"] is False
        return original(transport=transport, **kwargs)

    monkeypatch.setattr(download.httpx, "AsyncClient", client)


def test_url_import_pins_address_and_shares_upload_duplicates(
    engine, settings, monkeypatch, webp, capsys
):
    mock_dns(monkeypatch, "93.184.216.34")
    body = RemoteBody(webp)

    def remote(request):
        assert request.url.host == "93.184.216.34"
        assert request.headers["host"] == "media.example"
        assert request.extensions["sni_hostname"] == "media.example"
        assert request.url.query == b"token=private-query"
        return httpx.Response(200, stream=body)

    mock_remote(monkeypatch, remote)
    with TestClient(create_app(settings)) as client:
        response = client.post(
            f"{MEDIA}/import-url",
            json={
                "url": "https://media.example/my%20file.webp?token=private-query",
                "tags": ["URL"],
            },
        )
        assert response.status_code == 201, response.text
        result = response.json()
        assert result["original_filename"] == "my file.webp"
        assert result["source_url"] is None
        duplicate = client.post(
            MEDIA, files={"file": ("upload.webp", webp)}, data={"tags": "other"}
        )
        assert duplicate.status_code == 409
        assert duplicate.json()["detail"]["media_id"] == result["media_id"]
    assert body.closed
    assert "private-query" not in capsys.readouterr().err


def test_non_public_destination_rejected_before_connect(engine, settings, monkeypatch):
    mock_dns(monkeypatch, "93.184.216.34", "127.0.0.1")

    def unexpected_request(request):
        pytest.fail("An unsafe DNS response must prevent any connection")

    mock_remote(monkeypatch, unexpected_request)
    with TestClient(create_app(settings)) as client:
        for url in ("http://media.example/media.webp", "https://media.example/media.webp"):
            response = client.post(f"{MEDIA}/import-url", json={"url": url, "tags": ["test"]})
            assert response.status_code == 422
    assert not settings.media_root.exists()


@pytest.mark.parametrize(
    ("failure", "expected"), [("redirect", 502), ("size", 413), ("timeout", 504)]
)
def test_download_failures_do_not_publish_files(engine, settings, monkeypatch, failure, expected):
    settings.media_max_bytes = 10
    mock_dns(monkeypatch, "93.184.216.34")
    body = RemoteBody(b"x" * 11)

    def remote(request):
        if failure == "redirect":
            return httpx.Response(302, headers={"Location": "https://media.example/redirect"})
        if failure == "timeout":
            raise httpx.ReadTimeout("Simulated timeout", request=request)
        return httpx.Response(200, stream=body)

    mock_remote(monkeypatch, remote)
    with TestClient(create_app(settings)) as client:
        response = client.post(
            f"{MEDIA}/import-url", json={"url": "https://media.example/file.webp", "tags": ["test"]}
        )
        assert response.status_code == expected
    if failure == "size":
        assert body.closed
    assert not settings.media_root.exists()
