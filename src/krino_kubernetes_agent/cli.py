"""Runs until it is stopped, sending Krino what the cluster runs every 15 minutes."""

import logging
import os
import signal
import sys
import time
import urllib.parse
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

from krino_kubernetes_agent.cluster import Cluster, Namespaces
from krino_kubernetes_agent.krino import Krino
from krino_kubernetes_agent.web import AgentError, Web

INTERVAL = 15 * 60
"""Seconds between inventories. Krino calls a cluster quiet after an hour without one."""
_FIRST_RETRY = 60

_ACCOUNT = Path("/var/run/secrets/kubernetes.io/serviceaccount")
_KRINO_TOKEN = "/var/run/secrets/krino/token"

log = logging.getLogger("krino-kubernetes-agent")


class SettingsError(Exception):
    """The agent can't start until a setting is changed."""


@dataclass(frozen=True)
class Settings:
    krino: str
    krino_token: Path
    cluster: str
    namespaces: Namespaces


def settings(env: Mapping[str, str]) -> Settings:
    krino = env.get("KRINO_ADDRESS", "").strip()
    url = urllib.parse.urlsplit(krino)
    if url.scheme != "https" or not url.hostname:
        raise SettingsError(
            "Set KRINO_ADDRESS to the address the cluster's connection in Krino gives, which starts"
            " with https://."
        )
    host = env.get("KUBERNETES_SERVICE_HOST")
    if not host:
        raise SettingsError("KUBERNETES_SERVICE_HOST isn't set, so this isn't running in a pod.")
    host = f"[{host}]" if ":" in host else host
    only, excluded = _names(env, "KRINO_NAMESPACES"), _names(env, "KRINO_EXCLUDE_NAMESPACES")
    system = env.get("KRINO_SYSTEM_NAMESPACES", "false").strip().lower()
    if system not in ("true", "false"):
        raise SettingsError("Set KRINO_SYSTEM_NAMESPACES to true or false.")
    return Settings(
        krino=krino,
        krino_token=Path(env.get("KRINO_TOKEN_FILE") or _KRINO_TOKEN),
        cluster=f"https://{host}:{env.get('KUBERNETES_SERVICE_PORT') or '443'}",
        namespaces=Namespaces(only, frozenset(excluded), system == "true"),
    )


def _names(env: Mapping[str, str], name: str) -> tuple[str, ...]:
    return tuple(dict.fromkeys(n.strip() for n in env.get(name, "").split(",") if n.strip()))


def report(cluster: Cluster, krino: Krino, namespaces: Namespaces) -> None:
    """Send one inventory."""
    # Taken before listing, so a slow list is never thought newer than it is.
    listed_at = datetime.now(UTC)
    pods = cluster.pods(namespaces)
    made = krino.push(listed_at, pods)
    log.info(
        "Sent %d pods. Krino found %s images, %s of them live, and %s containers with no digest.",
        len(pods),
        *(int(made.get(name) or 0) for name in ("images", "live", "unmatchable")),
    )


def wait_after(failures: int) -> int:
    """Seconds until the next try, sooner after a failure, and longer each time it fails again."""
    return min(_FIRST_RETRY * 2 ** (failures - 1), INTERVAL) if failures else INTERVAL


def main() -> None:
    logging.basicConfig(format="%(asctime)s %(levelname)s %(message)s", level=logging.INFO)
    # The agent is the container's first process, which ignores SIGTERM unless told otherwise.
    signal.signal(signal.SIGTERM, lambda *_: sys.exit(0))
    try:
        given = settings(os.environ)
        cluster = Cluster(
            Web(ca_file=str(_ACCOUNT / "ca.crt"), proxies=False), given.cluster, _ACCOUNT / "token"
        )
    except (SettingsError, OSError) as error:
        log.error("%s", error)
        sys.exit(1)
    krino = Krino(Web(), given.krino, given.krino_token)
    failures = 0
    while True:
        try:
            report(cluster, krino, given.namespaces)
            failures = 0
        except AgentError as error:
            failures += 1
            log.error("%s Trying again in %d seconds.", error, wait_after(failures))
        time.sleep(wait_after(failures))
