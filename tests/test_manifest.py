"""The manifest gives the agent the rights its code uses, and no others."""

from pathlib import Path

import yaml

from krino_kubernetes_agent.cluster import Cluster, Namespaces
from krino_kubernetes_agent.web import Web

MANIFEST = Path(__file__).parents[1] / "deploy" / "agent.yaml"


def rules() -> list[dict[str, list[str]]]:
    documents = yaml.safe_load_all(MANIFEST.read_text())
    [role] = [document for document in documents if document["kind"] == "ClusterRole"]
    return role["rules"]


def test_the_cluster_role_allows_what_the_agent_lists_and_nothing_else(serve, tmp_path):
    token = tmp_path / "token"
    token.write_text("cluster-token")
    server = serve(lambda _request: (200, {"items": []}))

    Cluster(Web(proxies=False), server.address, token).pods(Namespaces())

    # /api/v1/pods is in the core group, which has no name. /apis/apps/v1/replicasets is in apps.
    paths = [request.path.strip("/").split("/") for request in server.asked]
    listed = {("" if root == "api" else rest[0], rest[-1]) for root, *rest in paths}
    allowed = {
        (group, resource)
        for rule in rules()
        for group in rule["apiGroups"]
        for resource in rule["resources"]
    }
    assert allowed == listed
    assert all(set(rule["verbs"]) == {"get", "list"} for rule in rules())
