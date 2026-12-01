"""GIF Finder package and local development entry point."""


def main() -> None:
    import uvicorn

    from gif_finder.config import get_settings
    from gif_finder.logging import configure_logging

    settings = get_settings()
    configure_logging(settings.log_level)
    uvicorn.run(
        "gif_finder.app:create_app",
        factory=True,
        host="127.0.0.1",
        port=8050,
        log_config=None,
        access_log=False,
    )
