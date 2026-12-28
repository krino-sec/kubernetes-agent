"""Sending an inventory to Krino, and saying plainly why one is refused."""

import json
from datetime import datetime
from pathlib import Path
from typing import Any

from krino_kubernetes_agent.web import AgentError, Response, Web

VERSION = 1
"""The version of the inventory's schema, which Krino's docs define."""
_ANSWER = 64 * 1024

_REFUSED = {
    401: "Krino refused the agent's token. The cluster's connection in Krino says why.",
    404: "There is nothing at Krino's address. Copy it again from the cluster's connection.",
    409: "Krino already has a newer inventory. Check that only one agent uses this connection.",
    413: "The inventory is too large for Krino. Leave out some namespaces.",
    429: "Krino has had too many inventories from this connection in a minute.",
}


class Krino:
    def __init__(self, web: Web, address: str, token_file: Path) -> None:
        self._web = web
        self._address = address
        self._token_file = token_file

    def push(self, listed_at: datetime, pods: list[dict[str, Any]]) -> dict[str, Any]:
        """Replace what Krino holds for this cluster. Returns what Krino made of it."""
        body = {"version": VERSION, "listed_at": listed_at.isoformat(), "pods": pods}
        try:
            # Read each time, since it lasts ten minutes and Kubernetes replaces it.
            token = self._token_file.read_text().strip()
            response = self._web.send(
                self._address,
                {"Authorization": f"Bearer {token}", "Content-Type": "application/json"},
                json.dumps(body, separators=(",", ":")).encode(),
                _ANSWER,
            )
        except OSError as error:
            raise AgentError(f"Couldn't reach Krino: {error}.") from error
        answer = response.json()
        if response.status != 200 or not isinstance(answer, dict):
            raise AgentError(_why(response, answer))
        return answer


def _why(response: Response, answer: Any) -> str:
    if response.status in _REFUSED:
        return _REFUSED[response.status]
    if 300 <= response.status < 400:
        return "Krino's address redirects elsewhere, which the agent doesn't follow. Check it."
    said = answer.get("detail") if isinstance(answer, dict) else None
    # Quoted, so that whatever answered can't write lines of its own in the log.
    return f"Krino answered {response.status}." + (f" {json.dumps(said)[:500]}" if said else "")
