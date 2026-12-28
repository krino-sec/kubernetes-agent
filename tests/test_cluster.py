import json
from typing import Any

import pytest

from krino_kubernetes_agent.cluster import Cluster, Namespaces
from krino_kubernetes_agent.web import AgentError, Web

DIGEST = "registry.example.com/shop/api@sha256:" + "a" * 64
PODS, REPLICASETS = "/api/v1/pods", "/apis/apps/v1/replicasets"


def owned(kind: str, name: str) -> list[dict[str, Any]]:
    return [
        {"kind": "Other", "name": "not-in-charge"},
        {"kind": kind, "name": name, "controller": True},
    ]


def pod(name: str = "api-1", namespace: str = "shop", **changes: Any) -> dict[str, Any]:
    metadata = {"name": name, "namespace": namespace, **changes.pop("metadata", {})}
    return {
        "metadata": metadata,
        "spec": {"restartPolicy": "Always", "containers": [{"name": "main"}]},
        "status": {
            "phase": "Running",
            "containerStatuses": [{"name": "main", "imageID": DIGEST, "state": {"running": {}}}],
        },
        **changes,
    }


@pytest.fixture
def read(serve, tmp_path):
    """Lists the pods of a cluster that answers with what it is given."""
    token = tmp_path / "token"
    token.write_text("cluster-token\n")

    def start(answers: dict[str, Any] | Any, namespaces: Namespaces | None = None):
        def answer(request):
            if callable(answers):
                return answers(request)
            return 200, {"items": answers.get(request.path, [])}

        server = serve(answer)
        cluster = Cluster(Web(proxies=False), server.address, token)
        return server, lambda: cluster.pods(namespaces or Namespaces())

    return start


def test_a_pod_is_trimmed_to_what_krino_uses(read):
    secret = "do-not-send"
    given = pod(
        metadata={
            "labels": {"app": "api", "pod-template-hash": secret},
            "annotations": {"note": secret},
            "ownerReferences": owned("StatefulSet", "api"),
        },
        spec={
            "restartPolicy": "OnFailure",
            "initContainers": [{"name": "proxy", "restartPolicy": "Always"}],
            "containers": [
                {"name": "main", "args": [secret], "env": [{"name": "A", "value": secret}]}
            ],
        },
        status={
            "phase": "Running",
            "initContainerStatuses": [
                {"name": "proxy", "imageID": DIGEST, "state": {"running": {}}}
            ],
            "containerStatuses": [
                {
                    "name": "main",
                    "imageID": DIGEST,
                    "state": {"waiting": {"message": secret}},
                    "lastState": {"terminated": {"exitCode": 3, "message": secret}},
                }
            ],
            "ephemeralContainerStatuses": [{"name": "debug", "imageID": DIGEST}],
        },
    )
    _, pods = read({PODS: [given]})

    assert pods() == [
        {
            "namespace": "shop",
            "name": "api-1",
            "restart_policy": "OnFailure",
            "owner": {"kind": "StatefulSet", "name": "api"},
            "labels": {"app": "api"},
            "deleting": False,
            "finished": False,
            "containers": [
                {
                    "image_id": DIGEST,
                    "state": "running",
                    "exit_code": None,
                    "restart_policy": "Always",
                    "init": True,
                },
                {
                    "image_id": DIGEST,
                    "state": "waiting",
                    "exit_code": 3,
                    "restart_policy": None,
                    "init": False,
                },
            ],
        }
    ]
    assert secret not in json.dumps(pods())


def test_a_pod_belongs_to_its_replicasets_deployment(read):
    replicaset = {
        "metadata": {
            "name": "api-5d9",
            "namespace": "shop",
            "ownerReferences": owned("Deployment", "api"),
        }
    }
    _, pods = read(
        {
            PODS: [
                pod(metadata={"ownerReferences": owned("ReplicaSet", "api-5d9")}),
                pod("lone-1", metadata={"ownerReferences": owned("ReplicaSet", "lone")}),
            ],
            REPLICASETS: [replicaset],
        }
    )

    assert [p["owner"] for p in pods()] == [
        {"kind": "Deployment", "name": "api"},
        {"kind": "ReplicaSet", "name": "lone"},
    ]


def test_a_new_or_ending_pod_says_so(read):
    _, pods = read(
        {
            PODS: [
                pod("new", status={}),
                pod("deleting", metadata={"deletionTimestamp": "2099-01-01T00:00:00Z"}),
                pod("evicted", status={"phase": "Failed"}),
            ]
        }
    )

    said = {p["name"]: (p["deleting"], p["finished"], len(p["containers"])) for p in pods()}
    assert said == {
        "new": (False, False, 0),
        "deleting": (True, False, 1),
        "evicted": (False, True, 0),
    }


def test_pods_of_jobs_and_system_namespaces_stay_in_the_cluster(read):
    everything = [
        pod("job-1", metadata={"ownerReferences": owned("Job", "nightly")}),
        pod("dns", "kube-system"),
        pod("metrics", "gmp-system"),
        pod("till", "tills"),
        pod("api"),
    ]

    def names(**choice: Any) -> list[str]:
        _, pods = read({PODS: everything}, Namespaces(**choice))
        return [p["name"] for p in pods()]

    assert names() == ["till", "api"]
    assert names(excluded=frozenset({"tills"})) == ["api"]
    assert names(system=True, excluded=frozenset({"kube-system"})) == ["metrics", "till", "api"]


def test_only_the_named_namespaces_are_read_even_a_system_one(read):
    paths = {
        "/api/v1/namespaces/shop/pods": [pod()],
        "/api/v1/namespaces/kube-system/pods": [pod("dns", "kube-system")],
    }
    server, pods = read(paths, Namespaces(only=("shop", "kube-system")))

    assert [p["name"] for p in pods()] == ["api-1", "dns"]
    assert all("/namespaces/" in request.path for request in server.asked)


def test_the_token_is_sent_and_replicasets_are_read_as_metadata_alone(read):
    server, pods = read({PODS: [pod()]})
    pods()

    listed, replicasets = server.asked
    assert listed.headers["Authorization"] == "Bearer cluster-token"
    assert "PartialObjectMetadataList" in replicasets.headers["Accept"]


def test_every_page_is_read_and_an_expired_list_starts_again(read):
    expired = iter([True, False])

    def answer(request):
        if request.path != PODS:
            return 200, {"items": []}
        if "continue" not in request.query:
            return 200, {"items": [pod("one")], "metadata": {"continue": "a b&c"}}
        assert request.query["continue"] == "a b&c"
        return (410, {}) if next(expired) else (200, {"items": [pod("two")], "metadata": {}})

    _, pods = read(answer)

    assert [p["name"] for p in pods()] == ["one", "two"]


def test_a_list_that_keeps_expiring_is_given_up_on(read):
    _, pods = read(
        lambda request: (
            (410, {}) if "continue" in request.query else (200, {"metadata": {"continue": "x"}})
        )
    )

    with pytest.raises(AgentError, match="expired"):
        pods()


@pytest.mark.parametrize(
    ("answer", "says"),
    [
        ((403, {}), "may get and list pods"),
        ((500, {}), "answered 500"),
        ((200, b"<html>"), "answered 200"),
        ((200, {}, {"Content-Length": "500"}), "cut short"),
        ((302, {}, {"Location": "http://127.0.0.1:1/"}), "answered 302"),
    ],
)
def test_a_cluster_that_will_not_answer_is_an_error_that_says_what_to_check(read, answer, says):
    _, pods = read(lambda _request: answer)

    with pytest.raises(AgentError, match=says):
        pods()


def test_a_cluster_that_cannot_be_reached_is_an_error(tmp_path):
    (tmp_path / "token").write_text("x")
    cluster = Cluster(Web(proxies=False), "http://127.0.0.1:1", tmp_path / "token")

    with pytest.raises(AgentError, match="Couldn't reach the cluster"):
        cluster.pods(Namespaces())
