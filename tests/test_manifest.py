"""The manifests give the agent the rights its code uses, and no others."""

from pathlib import Path
from typing import Any

import pytest
import yaml

from krino_kubernetes_agent.cluster import Cluster, Namespaces
from krino_kubernetes_agent.web import Web

DEPLOY = Path(__file__).parents[1] / "deploy"


def document(file: str, kind: str) -> dict[str, Any]:
    documents = yaml.safe_load_all((DEPLOY / file).read_text())
    [found] = [document for document in documents if document["kind"] == kind]
    return found


@pytest.mark.parametrize(
    ("file", "kind", "namespaces"),
    [
        ("agent.yaml", "ClusterRole", Namespaces()),
        ("namespace-role.yaml", "Role", Namespaces(only=("shop",))),
    ],
)
def test_a_role_allows_what_the_agent_lists_and_nothing_else(
    serve, tmp_path, file, kind, namespaces
):
    token = tmp_path / "token"
    token.write_text("cluster-token")
    server = serve(lambda _request: (200, {"items": []}))

    Cluster(Web(proxies=False), server.address, token).pods(namespaces)

    rules = document(file, kind)["rules"]
    # /api/v1/pods is in the core group, which has no name. /apis/apps/v1/replicasets is in apps.
    paths = [request.path.strip("/").split("/") for request in server.asked]
    listed = {("" if root == "api" else rest[0], rest[-1]) for root, *rest in paths}
    allowed = {
        (group, resource)
        for rule in rules
        for group in rule["apiGroups"]
        for resource in rule["resources"]
    }
    assert allowed == listed
    assert all(set(rule["verbs"]) == {"get", "list"} for rule in rules)


def test_a_namespaces_role_is_bound_to_the_account_the_agent_runs_as():
    [subject] = document("namespace-role.yaml", "RoleBinding")["subjects"]
    account = document("agent.yaml", "ServiceAccount")["metadata"]
    assert subject == {
        "kind": "ServiceAccount",
        "name": account["name"],
        "namespace": account["namespace"],
    }


def test_a_namespaces_role_goes_wherever_it_is_applied():
    for kind in ("Role", "RoleBinding"):
        assert "namespace" not in document("namespace-role.yaml", kind)["metadata"]
