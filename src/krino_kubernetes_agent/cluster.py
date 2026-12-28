"""Listing a cluster's pods, trimmed to what Krino uses.

Environment variables, arguments and annotations can hold secrets, so they are dropped as each page
arrives and never leave the cluster. Krino works out what the pods mean. These are only the facts.
"""

import urllib.parse
from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from krino_kubernetes_agent.web import AgentError, Web

type Record = dict[str, Any]

LABELS = frozenset(
    {
        "app",
        "app.kubernetes.io/component",
        "app.kubernetes.io/instance",
        "app.kubernetes.io/name",
        "app.kubernetes.io/part-of",
        "env",
        "environment",
        "team",
        "tier",
    }
)
"""The labels sent, which say what a workload is. The rest stay in the cluster."""

_SYSTEM = frozenset({"gke-gmp-system", "gke-system", "gmp-public", "gmp-system"})
_SYSTEM_PREFIXES = ("kube-", "gke-managed-")

_METADATA_ONLY = "application/json;as=PartialObjectMetadataList;g=meta.k8s.io;v=v1"
_PAGE = 500


@dataclass(frozen=True)
class Namespaces:
    """Which namespaces to report."""

    only: tuple[str, ...] = ()
    """If any are named, they alone are read, so the agent needs no rights to the rest."""
    excluded: frozenset[str] = frozenset()
    system: bool = False
    """Whether to report the ones Kubernetes and GKE run their own parts in."""

    def leaves_out(self, namespace: str) -> bool:
        if namespace in self.excluded:
            return True
        if self.system or namespace in self.only:
            return False
        return namespace in _SYSTEM or namespace.startswith(_SYSTEM_PREFIXES)


class Cluster:
    def __init__(self, web: Web, address: str, token_file: Path) -> None:
        self._web = web
        self._address = address
        self._token_file = token_file

    def pods(self, namespaces: Namespaces) -> list[Record]:
        """Every pod to report, with its workload as its owner. Pods that Jobs own are left out."""
        places = [f"/namespaces/{urllib.parse.quote(n, safe='')}" for n in namespaces.only] or [""]
        # Pods come first, so that every ReplicaSet they name already exists when those are listed.
        pods = [
            pod
            for place in places
            for pod in self._list(f"/api/v1{place}/pods", _pod)
            if not namespaces.leaves_out(pod["namespace"])
        ]
        # Only the metadata is asked for, so the pod templates are never read.
        owners = dict(
            pair
            for place in places
            for pair in self._list(f"/apis/apps/v1{place}/replicasets", _owned, _METADATA_ONLY)
        )
        for pod in pods:
            owner = pod["owner"]
            if owner and owner["kind"] == "ReplicaSet":
                pod["owner"] = owners.get((pod["namespace"], owner["name"])) or owner
        return [pod for pod in pods if not pod["owner"] or pod["owner"]["kind"] != "Job"]

    def _list[T](
        self, path: str, trim: Callable[[Record], T], accept: str = "application/json"
    ) -> list[T]:
        """Every item, trimmed as its page arrives, so a large cluster is never held whole. The
        pages are one view, which the cluster keeps for a few minutes. If it expires part way, the
        list starts again."""
        for _ in range(3):
            items: list[T] = []
            token = ""
            while True:
                page = self._page(path, token, accept)
                if page is None:
                    break
                items += [trim(item) for item in page.get("items") or ()]
                token = (page.get("metadata") or {}).get("continue") or ""
                if not token:
                    return items
        raise AgentError(f"The list of {path} expired before its last page, three times.")

    def _page(self, path: str, token: str, accept: str) -> Record | None:
        """One page, or None if the view it belongs to has expired."""
        query = {"limit": str(_PAGE), **({"continue": token} if token else {})}
        try:
            # Read each time, since Kubernetes replaces it.
            bearer = self._token_file.read_text().strip()
            response = self._web.send(
                f"{self._address}{path}?{urllib.parse.urlencode(query)}",
                {"Authorization": f"Bearer {bearer}", "Accept": accept},
            )
        except OSError as error:
            raise AgentError(f"Couldn't reach the cluster's API: {error}.") from error
        if response.status == 410 and token:
            return None
        if response.status in (401, 403):
            raise AgentError(
                f"The cluster refused to list {path} with {response.status}. Check that the agent's"
                " ServiceAccount may get and list pods and ReplicaSets."
            )
        page = response.json()
        if response.status != 200 or not isinstance(page, dict):
            raise AgentError(f"The cluster answered {response.status} for {path}.")
        return page


def _controller(metadata: Mapping[str, Any]) -> Record | None:
    for reference in metadata.get("ownerReferences") or ():
        if reference.get("controller"):
            return {"kind": reference["kind"], "name": reference["name"]}
    return None


def _owned(item: Record) -> tuple[tuple[str, str], Record | None]:
    metadata = item["metadata"]
    return (metadata["namespace"], metadata["name"]), _controller(metadata)


def _pod(item: Record) -> Record:
    metadata, spec, status = item["metadata"], item["spec"], item.get("status") or {}
    return {
        "namespace": metadata["namespace"],
        "name": metadata["name"],
        "restart_policy": spec.get("restartPolicy") or "Always",
        "owner": _controller(metadata),
        "labels": {k: v for k, v in (metadata.get("labels") or {}).items() if k in LABELS},
        "deleting": bool(metadata.get("deletionTimestamp")),
        "finished": status.get("phase") in ("Failed", "Succeeded"),
        # Debugging containers aren't part of the workload.
        "containers": [
            *_containers(spec.get("initContainers"), status.get("initContainerStatuses"), True),
            *_containers(spec.get("containers"), status.get("containerStatuses"), False),
        ],
    }


def _containers(
    specs: Iterable[Record] | None, statuses: Iterable[Record] | None, init: bool
) -> list[Record]:
    policies = {spec["name"]: spec.get("restartPolicy") for spec in specs or ()}
    return [_container(status, policies.get(status["name"]), init) for status in statuses or ()]


def _container(status: Record, policy: str | None, init: bool) -> Record:
    now = status.get("state") or {}
    ended = now.get("terminated") or (status.get("lastState") or {}).get("terminated")
    return {
        "image_id": status.get("imageID") or "",
        # A container with no state is one that is waiting, as Kubernetes defines it.
        "state": next((state for state in ("running", "terminated") if state in now), "waiting"),
        "exit_code": ended.get("exitCode", 0) if ended else None,
        "restart_policy": policy,
        "init": init,
    }
