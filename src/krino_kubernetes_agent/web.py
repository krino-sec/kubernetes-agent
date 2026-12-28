"""HTTP for both sides, the cluster's API and Krino. It follows no redirects, so a token is only
ever sent to the address it was meant for."""

import http.client
import json
import ssl
import urllib.error
import urllib.request
from dataclasses import dataclass
from email.message import Message
from typing import Any

TIMEOUT = 30
"""Seconds to wait to connect, and for each read."""


class AgentError(Exception):
    """Something went wrong that may be right next time. The message says what to check."""


@dataclass(frozen=True)
class Response:
    status: int
    headers: Message
    body: bytes

    def json(self) -> Any:
        """The body, or None if it isn't JSON."""
        try:
            return json.loads(self.body)
        except ValueError, RecursionError:
            return None


class _NoRedirects(urllib.request.HTTPRedirectHandler):
    def redirect_request(
        self, req: Any, fp: Any, code: Any, msg: Any, headers: Any, newurl: Any
    ) -> None:
        return None


class Web:
    def __init__(self, *, ca_file: str | None = None, proxies: bool = True) -> None:
        """Trusts the system's certificate authorities, or only those in `ca_file`. With `proxies`,
        it uses the proxy the environment names, as HTTPS_PROXY does."""
        context = ssl.create_default_context(cafile=ca_file)
        if ca_file:
            # Clusters make their own authorities, which can lack extensions Python's strict checks
            # want. The signature, the dates and the host are checked regardless.
            context.verify_flags &= ~ssl.VERIFY_X509_STRICT
        self._opener = urllib.request.build_opener(
            _NoRedirects,
            urllib.request.HTTPSHandler(context=context),
            urllib.request.ProxyHandler(None if proxies else {}),
        )

    def send(
        self, url: str, headers: dict[str, str], body: bytes | None = None, limit: int = -1
    ) -> Response:
        """The response, whatever its status, read no further than `limit` bytes.
        Raises OSError if there is none."""
        request = urllib.request.Request(url, data=body, headers=headers)
        try:
            with self._opener.open(request, timeout=TIMEOUT) as answer:
                return Response(answer.status, answer.headers, answer.read(limit))
        except urllib.error.HTTPError as error:
            with error:
                return Response(error.code, error.headers, error.read(limit))
        except urllib.error.URLError as error:
            raise OSError(f"{error.reason}") from error
        except http.client.HTTPException as error:
            raise OSError(f"the answer was cut short or garbled, {type(error).__name__}") from error
