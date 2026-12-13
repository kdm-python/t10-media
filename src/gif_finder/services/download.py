"""Fetch a direct HTTPS media URL into a caller-owned temporary file."""

import ipaddress
import socket
from typing import BinaryIO
from urllib.parse import unquote

import anyio
import httpx

from gif_finder.config import Settings
from gif_finder.media.inspection import MediaInputError, MediaTooLargeError


class DownloadError(RuntimeError):
    """The remote server could not provide the original."""


class DownloadTimeoutError(DownloadError):
    """The download exceeded its deadline."""


async def _public_addresses(host: str) -> list[str]:
    try:
        answers = await anyio.getaddrinfo(host, 443, type=socket.SOCK_STREAM)
    except OSError as exc:
        raise DownloadError("Could not resolve the download host") from exc

    addresses = list(dict.fromkeys(answer[4][0] for answer in answers))
    if not addresses:
        raise DownloadError("Could not resolve the download host")
    for address in addresses:
        ip = ipaddress.ip_address(address)
        if (
            not ip.is_global
            or ip.is_multicast
            or (
                isinstance(ip, ipaddress.IPv6Address)
                and (ip.scope_id or ip not in ipaddress.IPv6Network("2000::/3") or ip.sixtofour)
            )
        ):
            raise MediaInputError("Download host must resolve only to public addresses")
    return addresses


async def _copy_response(response: httpx.Response, destination: BinaryIO, limit: int) -> None:
    if response.status_code != 200:
        raise DownloadError(f"Remote server returned HTTP {response.status_code}; expected 200")
    if response.headers.get("content-encoding", "identity").lower() != "identity":
        raise DownloadError("Remote server must return the original without HTTP compression")

    length = response.headers.get("content-length")
    if length is not None:
        try:
            expected = int(length)
        except ValueError as exc:
            raise DownloadError("Remote server returned an invalid content length") from exc
        if expected > limit:
            raise MediaTooLargeError(f"Media exceeds the configured {limit}-byte limit")
    else:
        expected = None

    received = 0
    async for chunk in response.aiter_raw():
        received += len(chunk)
        if received > limit:
            raise MediaTooLargeError(f"Media exceeds the configured {limit}-byte limit")
        await anyio.to_thread.run_sync(destination.write, chunk)
    if expected is not None and received != expected:
        raise DownloadError("Remote server returned an incomplete download")


async def download_original(
    url_value: str, destination: BinaryIO, settings: Settings
) -> str | None:
    """Keep DNS, connection, TLS, and streaming within one download deadline."""
    try:
        url = httpx.URL(url_value)
    except (httpx.InvalidURL, ValueError) as exc:
        raise MediaInputError("Invalid download URL") from exc
    if url.scheme != "https" or not url.host or url.userinfo or url.port not in (None, 443):
        raise MediaInputError("Use a direct HTTPS URL on port 443 without credentials")

    host = url.raw_host.decode("ascii")
    try:
        with anyio.fail_after(settings.import_download_timeout_seconds):
            addresses = await _public_addresses(host)
            async with httpx.AsyncClient(
                follow_redirects=False,
                trust_env=False,
                timeout=httpx.Timeout(settings.import_download_timeout_seconds, connect=5),
            ) as client:
                for address in addresses:
                    try:
                        # Pin the socket to the approved IP. TLS and HTTP still see the
                        # original hostname, so the certificate check and vhost both work.
                        async with client.stream(
                            "GET",
                            url.copy_with(host=address, fragment=None),
                            headers={
                                "Host": url.netloc.decode("ascii"),
                                "Accept-Encoding": "identity",
                            },
                            extensions={"sni_hostname": host},
                        ) as response:
                            await _copy_response(response, destination, settings.media_max_bytes)
                        break
                    except (httpx.ConnectError, httpx.ConnectTimeout):
                        if address == addresses[-1]:
                            raise
    except (TimeoutError, httpx.TimeoutException) as exc:
        raise DownloadTimeoutError("Media download timed out") from exc
    except httpx.RequestError as exc:
        raise DownloadError("Could not download media from the remote server") from exc

    await anyio.to_thread.run_sync(destination.seek, 0)
    return unquote(url.raw_path.split(b"?", 1)[0].rsplit(b"/", 1)[-1].decode("ascii")) or None
