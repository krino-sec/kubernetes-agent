"""The chart installs what the manifests do, which are checked against Kubernetes and the code."""

import json
import os
import shutil
import subprocess
from pathlib import Path
from typing import Any

import pytest
import yaml

DEPLOY = Path(__file__).parents[1] / "deploy"
ADDRESS = "https://krino.example/v1/connections/1:pushInventory"
REQUIRED = {"address": ADDRESS, "audience": "krino-audience"}

HELM = shutil.which("helm")
# The test image has Helm and sets this, so CI can never skip these.
pytestmark = pytest.mark.skipif(
    not HELM and not os.environ.get("REQUIRE_HELM"), reason="Helm isn't installed"
)

type Documents = list[dict[str, Any]]


def helm(values: dict[str, Any], namespace: str) -> subprocess.CompletedProcess[str]:
    assert HELM, "Helm isn't installed"
    command = [HELM, "template", "krino-agent", str(DEPLOY / "chart"), "-n", namespace, "-f", "-"]
    return subprocess.run(command, input=json.dumps(values), capture_output=True, text=True)


def render(namespace: str = "krino", **values: Any) -> Documents:
    made = helm(REQUIRED | values, namespace)
    assert made.returncode == 0, made.stderr
    return in_order(yaml.safe_load_all(made.stdout))


def refusal(**values: Any) -> str:
    made = helm(values, "krino")
    assert made.returncode != 0
    return made.stderr


def manifest(file: str) -> Documents:
    text = (DEPLOY / file).read_text()
    text = text.replace("value: CHANGE", f"value: {ADDRESS}")
    text = text.replace("audience: CHANGE", "audience: krino-audience")
    return list(yaml.safe_load_all(text))


def in_order(documents: Any) -> Documents:
    return sorted(documents, key=lambda d: (d["kind"], d["metadata"].get("namespace", "")))


def container(documents: Documents) -> dict[str, Any]:
    [deployment] = [d for d in documents if d["kind"] == "Deployment"]
    [found] = deployment["spec"]["template"]["spec"]["containers"]
    return found


def env(documents: Documents) -> dict[str, str]:
    return {e["name"]: e["value"] for e in container(documents)["env"]}


def test_the_chart_installs_what_the_manifest_does_but_the_namespace():
    expected = [d for d in manifest("agent.yaml") if d["kind"] != "Namespace"]
    assert render() == in_order(expected)


def test_named_namespaces_each_get_the_role_in_place_of_the_cluster_role():
    made = render(namespaces=["shop", "billing"])

    roles = [
        {**d, "metadata": {**d["metadata"], "namespace": namespace}}
        for namespace in ("shop", "billing")
        for d in manifest("namespace-role.yaml")
    ]
    assert [d for d in made if d["kind"] in ("Role", "RoleBinding")] == in_order(roles)
    assert not [d for d in made if d["kind"].startswith("ClusterRole")]
    assert env(made)["KRINO_NAMESPACES"] == "shop,billing"


def test_another_namespace_and_account_are_used_throughout():
    made = render("123", serviceAccount="reader", namespaces=["shop"])

    [account] = [d["metadata"] for d in made if d["kind"] == "ServiceAccount"]
    assert account == {"name": "reader", "namespace": "123"}
    [binding] = [d for d in made if d["kind"] == "RoleBinding"]
    assert binding["subjects"] == [{"kind": "ServiceAccount", "name": "reader", "namespace": "123"}]
    [deployment] = [d for d in made if d["kind"] == "Deployment"]
    assert deployment["metadata"]["namespace"] == "123"
    assert deployment["spec"]["template"]["spec"]["serviceAccountName"] == "reader"


def test_settings_reach_the_agent():
    made = render(
        excludeNamespaces=["scratch", "sandbox"],
        systemNamespaces=True,
        httpsProxy="http://proxy.example:3128",
        caConfigMap="proxy-ca",
    )

    assert env(made) == {
        "KRINO_ADDRESS": ADDRESS,
        "KRINO_EXCLUDE_NAMESPACES": "scratch,sandbox",
        "KRINO_SYSTEM_NAMESPACES": "true",
        "HTTPS_PROXY": "http://proxy.example:3128",
        "SSL_CERT_FILE": "/etc/krino/ca.crt",
    }
    assert {"name": "ca", "mountPath": "/etc/krino", "readOnly": True} in container(made)[
        "volumeMounts"
    ]


def test_where_and_how_the_pod_runs_can_be_chosen():
    chosen = {
        "nodeSelector": {"kubernetes.io/arch": "arm64"},
        "tolerations": [{"key": "dedicated", "operator": "Exists"}],
    }
    made = render(
        **chosen,
        image="mirror.example/agent@sha256:1",
        imagePullSecrets=["mirror"],
        resources={"limits": {"memory": "512Mi"}},
    )

    [deployment] = [d for d in made if d["kind"] == "Deployment"]
    pod = deployment["spec"]["template"]["spec"]
    assert {name: pod[name] for name in chosen} == chosen
    assert pod["imagePullSecrets"] == [{"name": "mirror"}]
    assert container(made)["image"] == "mirror.example/agent@sha256:1"
    assert container(made)["resources"]["limits"] == {"memory": "512Mi"}


def test_a_missing_or_misspelt_value_is_refused():
    assert "Set address to the one the connection in Krino gives" in refusal(audience="a")
    assert "Set audience to the one the connection in Krino gives" in refusal(address=ADDRESS)
    assert "address" in refusal(address="http://krino.example", audience="a")
    # Ignored, this would read the whole cluster.
    assert "namespace" in refusal(**REQUIRED, namespace=["shop"])
