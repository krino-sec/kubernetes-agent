import pytest

from krino_kubernetes_agent.cli import SettingsError, settings, wait_after

ENV = {
    "KRINO_ADDRESS": "https://krino.example.com/v1/connections/9:pushInventory",
    "KUBERNETES_SERVICE_HOST": "10.0.0.1",
    "KUBERNETES_SERVICE_PORT": "6443",
}


def test_the_defaults_report_every_namespace_but_the_systems_own():
    given = settings(ENV)

    assert given.krino == ENV["KRINO_ADDRESS"]
    assert given.cluster == "https://10.0.0.1:6443"
    assert given.namespaces.only == ()
    assert given.namespaces.leaves_out("kube-system")
    assert not given.namespaces.leaves_out("shop")


def test_namespaces_are_lists_with_commas():
    given = settings(
        {**ENV, "KRINO_NAMESPACES": "shop, tills,,shop", "KRINO_EXCLUDE_NAMESPACES": "tills"}
    )

    assert given.namespaces.only == ("shop", "tills")
    assert given.namespaces.leaves_out("tills")


def test_an_ipv6_cluster_address_is_bracketed():
    assert (
        settings({**ENV, "KUBERNETES_SERVICE_HOST": "fd00::1"}).cluster == "https://[fd00::1]:6443"
    )


@pytest.mark.parametrize(
    "change",
    [
        {"KRINO_ADDRESS": ""},
        {"KRINO_ADDRESS": "http://krino.example.com"},
        {"KUBERNETES_SERVICE_HOST": ""},
        {"KRINO_SYSTEM_NAMESPACES": "maybe"},
    ],
)
def test_a_setting_that_cannot_be_right_stops_the_agent(change):
    with pytest.raises(SettingsError):
        settings({**ENV, **change})


def test_failures_are_retried_soon_then_less_often_up_to_the_usual_wait():
    assert [wait_after(n) for n in range(7)] == [900, 60, 120, 240, 480, 900, 900]
