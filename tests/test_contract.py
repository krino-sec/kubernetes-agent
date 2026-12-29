"""The agent and Krino agree on one example. For what a cluster answers in `cluster.json`, the agent
sends exactly `inventory.json`. Krino's tests hold its endpoint to copies of the same two files."""

import json
from datetime import datetime
from pathlib import Path

from krino_kubernetes_agent.cluster import Cluster, Namespaces
from krino_kubernetes_agent.krino import Krino
from krino_kubernetes_agent.web import Web

CONTRACT = Path(__file__).parent / "contract"


def test_the_agent_sends_the_inventory_the_contract_gives(serve, tmp_path):
    lists = json.loads((CONTRACT / "cluster.json").read_text())
    expected = json.loads((CONTRACT / "inventory.json").read_text())
    token = tmp_path / "token"
    token.write_text("a-token")
    kubernetes = serve(lambda request: (200, {"items": lists[request.path.rsplit("/", 1)[-1]]}))
    receiver = serve(lambda _request: (200, {}))

    pods = Cluster(Web(proxies=False), kubernetes.address, token).pods(Namespaces())
    krino = Krino(Web(proxies=False), f"{receiver.address}/v1/connections/1:pushInventory", token)
    krino.push(datetime.fromisoformat(expected["listed_at"]), pods)

    (request,) = receiver.asked
    assert json.loads(request.body) == expected
