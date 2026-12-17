from io import BytesIO

from fastapi.testclient import TestClient
from PIL import Image

from gif_finder.app import create_app
from gif_finder.web import views


def test_homepage_uses_local_assets_in_the_requested_order(settings, engine):
    with TestClient(create_app(settings)) as client:
        home = client.get("/")
        assert home.status_code == 200
        title = home.text.index("<h1>T10 Media Finder</h1>")
        feature = home.text.index("/images/streamer_games_win.jpeg")
        intro = home.text.index('class="intro prose"')
        assert title < feature < intro
        assert home.text.index("/images/grey_rat.avif") < home.text.index("/images/yt_smile.jpg")
        assert client.get("/static/images/grey_rat.avif").headers["content-type"] == "image/avif"
        assert client.get("/static/images/sat.html").status_code == 404
        assert client.get("/add").status_code == 200
        assert "Trash is empty" in client.get("/trash").text


def test_gallery_pagination_and_private_static_preview(settings, engine, monkeypatch):
    monkeypatch.setattr(views, "PAGE_SIZE", 1)
    with TestClient(create_app(settings)) as client:
        for name, color in [("a-dance.gif", "red"), ("b-dance.gif", "blue")]:
            with BytesIO() as original, Image.new("RGB", (40, 40), color) as frame:
                with Image.new("RGB", (40, 40), "green") as second_frame:
                    frame.save(
                        original, "GIF", save_all=True, append_images=[second_frame], duration=100
                    )
                imported = client.post(
                    "/api/v1/media",
                    files={"file": (name, original.getvalue())},
                    data={"tags": ["dance", "reaction"]},
                )
                assert imported.status_code == 201
        media_id = imported.json()["media_id"]

        browse = client.get(
            "/browse",
            params={"tag": ["dance", "reaction"], "sort": "filename", "direction": "asc"},
        )
        assert browse.status_code == 200 and "a-dance.gif" in browse.text
        next_href = browse.text.split('rel="next"')[0].rsplit('href="', 1)[1].split('"', 1)[0]
        assert "tag=dance&amp;tag=reaction" in next_href
        assert "b-dance.gif" in client.get(next_href.replace("&amp;", "&")).text

        thumbnail = f"/media/{media_id}/thumbnail"
        preview = client.get(thumbnail)
        assert preview.status_code == 200 and preview.headers["content-type"] == "image/webp"
        with Image.open(BytesIO(preview.content)) as image:
            assert image.n_frames == 1
            red, green, blue = image.getpixel((20, 20))
            assert blue > 245 and max(red, green) < 10
        assert list((settings.media_root / "thumbnails").rglob("*.webp"))

        api_path = f"/api/v1/media/{media_id}"
        assert client.delete(api_path).status_code == 204
        assert client.get(thumbnail).status_code == 404
        assert "b-dance.gif" in client.get("/trash").text
        assert "Restore to library" in client.get(f"/media/{media_id}").text
        assert client.post(f"{api_path}/restore").status_code == 200
        assert client.get(thumbnail).content == preview.content
