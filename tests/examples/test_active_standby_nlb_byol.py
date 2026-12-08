"""Test fixture for active-standby-nlb-byol example using local module sources."""

import ipaddress
from typing import TYPE_CHECKING, Any, cast
lazy import pathlib

import pytest
import requests
lazy from google.cloud import compute_v1

from tests import (
    DEFAULT_REQUESTS_TIMEOUT,
    DEFAULT_TARGET_SIZE,
    default_assert_address,
    default_assert_data_sync_firewall,
    default_assert_mgt_sync_firewall,
    run_tf_in_workspace,
)

if TYPE_CHECKING:
    from collections.abc import Callable, Generator

FIXTURE_NAME = "ex-as-nlb-byol"


@pytest.fixture(scope="module")
def fixture_name(prefix: str) -> str:
    """Return the name to use for resources in this module."""
    return f"{prefix}-{FIXTURE_NAME}"


@pytest.fixture(scope="module")
def fixture_labels(fixture_name: str, labels: dict[str, str]) -> dict[str, str]:
    """Return a dict of labels for this test module."""
    return {"fixture": fixture_name} | labels


@pytest.fixture(scope="module")
def subnet_ranges(
    subnet_ranges_builder: Callable[[int | None], list[ipaddress.IPv4Network]],
) -> list[ipaddress.IPv4Network]:
    """Return a list of subnet CIDRs for this test case."""
    return subnet_ranges_builder(3)


@pytest.fixture(scope="module")
def subnet_self_links(
    fixture_name: str,
    subnet_ranges: list[ipaddress.IPv4Network],
    network_builder: Callable[..., str],
    subnet_builder: Callable[..., str],
    allow_iap_ingress_firewall_builder: Callable[..., str],
) -> list[str]:
    """Create testing VPC subnets for external, management, and internal interfaces, returning their self-links."""
    subnets: list[str] = []
    for i, cidr in enumerate(subnet_ranges):
        vpc_name = f"{fixture_name}-{i}"
        network_self_link = network_builder(name=vpc_name, enable_nat=i == 1)
        subnets.append(subnet_builder(name=vpc_name, cidr=str(cidr), network_self_link=network_self_link))
        # Add support for IAP tunneling to management VPC
        if i == 1:
            allow_iap_ingress_firewall_builder(network=network_self_link, name=vpc_name)
    return subnets


@pytest.fixture(scope="module")
def ssh_config(
    fixture_name: str,
    ssh_config_builder: Callable[[str], Generator[pathlib.Path]],
) -> Generator[pathlib.Path]:
    """Return the path of an SSH config file to use for this test scenario."""
    yield from ssh_config_builder(f"{fixture_name}-1")


@pytest.fixture(scope="module")
def fixture_output(  # noqa: PLR0917
    project_id: str,
    region: str,
    source_cidr: str,
    fixture_dir: Callable[..., pathlib.Path],
    fixture_name: str,
    fixture_labels: dict[str, str],
    license_keys_retriever: Callable[[str], list[str]],
    subnet_self_links: list[str],
    project_metadata_ssh_key: None,  # noqa: ARG001 # Test case depends on SSH public key being in project metadata
) -> Generator[dict[str, Any]]:
    """Create the example resources."""
    with run_tf_in_workspace(
        fixture=fixture_dir(name=fixture_name, example_name="active-standby-nlb-byol"),
        tfvars={
            "name": fixture_name,
            "project_id": project_id,
            "region": region,
            "labels": fixture_labels,
            "interfaces": [
                {
                    "subnet_id": self_link,
                }
                for self_link in subnet_self_links
            ],
            "allowlist_cidrs": [
                source_cidr,
            ],
            "license_keys": license_keys_retriever(FIXTURE_NAME),
            "metadata": {
                "block-project-ssh-keys": "FALSE",
                "enable-guest-attributes": "TRUE",
            },
        },
    ) as output:
        yield output


@pytest.fixture(scope="module")
def instances(
    instances_builder: Callable[[list[str]], list[compute_v1.Instance]],
    wait_for_onboarding_complete: Callable[..., compute_v1.Instance],
    fixture_output: dict[str, Any],
) -> list[compute_v1.Instance]:
    """Return a list of Compute Engine Instances from Terraform output."""
    self_links = cast("dict[str, str]", fixture_output["self_links"])
    assert self_links
    instances = [
        wait_for_onboarding_complete(instance)
        for instance in instances_builder([self_link for _, self_link in self_links.items()])
    ]
    assert len(instances) == DEFAULT_TARGET_SIZE
    return instances


@pytest.fixture(scope="module")
def admin_password(
    secret_retriever: Callable[..., bytes],
    fixture_output: dict[str, Any],
) -> str:
    """Return the BIG-IP admin password from Secret Manager."""
    secret_id = cast("str", fixture_output["admin_password_secret_id"])
    assert secret_id
    return secret_retriever(name=secret_id).decode(encoding="utf-8")


def test_output_values(
    fixture_output: dict[str, Any],
) -> None:
    """Verify the fixture output meets expectations."""
    assert fixture_output is not None
    vip = cast("str", fixture_output["vip"])
    assert vip
    address = ipaddress.IPv4Address(vip)
    assert address
    assert address.is_global
    secret_id = cast("str", fixture_output["admin_password_secret_id"])
    assert secret_id


def test_instances(
    wait_for_is_ready: Callable[..., None],
    active_standby_asserter: Callable[..., None],
    instances: list[compute_v1.Instance],
    ssh_config: pathlib.Path,
) -> None:
    """Raise an AssertionError if the instances do not match expectations."""
    for instance in instances:
        wait_for_is_ready(instance=instance, ssh_config=ssh_config)
    active_standby_asserter(instances=instances, ssh_config=ssh_config)


def test_vip(
    project_id: str,
    region: str,
    fixture_name: str,
    wait_for_target_pool_healthy: Callable[..., None],
    fixture_output: dict[str, Any],
) -> None:
    """Verify that the VIP returns data."""
    assert fixture_output is not None
    vip = cast("str", fixture_output["vip"])
    assert vip
    # The example does not output the target pool self-link, but it should match the fixture_name
    wait_for_target_pool_healthy(self_link=f"projects/{project_id}/regions/{region}/targetPools/{fixture_name}")
    response = requests.get(url=f"https://{vip}/", verify=False, timeout=DEFAULT_REQUESTS_TIMEOUT)
    assert response.status_code == requests.codes["ok"]
    assert response.json()


def test_dsc_control_plane_addresses(
    subnet_self_links: list[str],
    fixture_output: dict[str, Any],
    address_retriever: Callable[[str], compute_v1.Address],
) -> None:
    """Raise an AssertionError if the expected reserved address does not meet expectations."""
    assert fixture_output is not None
    self_links = cast("dict[str, str]", fixture_output["self_links"])
    assert self_links
    assert len(self_links) == DEFAULT_TARGET_SIZE
    for name in [self_link.split("/")[-1] for self_link in self_links]:
        address = address_retriever(f"{name}-dsc-cp")
        default_assert_address(address, expected_subnet=subnet_self_links[1])


def test_dsc_data_plane_addresses(
    subnet_self_links: list[str],
    fixture_output: dict[str, Any],
    address_retriever: Callable[[str], compute_v1.Address],
) -> None:
    """Raise an AssertionError if the expected reserved address does not meet expectations."""
    assert fixture_output is not None
    self_links = cast("dict[str, str]", fixture_output["self_links"])
    assert self_links
    assert len(self_links) == DEFAULT_TARGET_SIZE
    for name in [self_link.split("/")[-1] for self_link in self_links]:
        address = address_retriever(f"{name}-dsc-dp")
        default_assert_address(address, expected_subnet=subnet_self_links[0])


def test_mgt_sync_firewall(
    fixture_name: str,
    firewall_retriever: Callable[[str], compute_v1.Firewall],
) -> None:
    """Raise an AssertionError if the mgt_sync firewall rule does not meet expectations."""
    firewall = firewall_retriever(f"{fixture_name}-allow-dsc-mgmt")
    default_assert_mgt_sync_firewall(firewall, expected_network=f"{fixture_name}-1")


def test_data_sync_firewall(
    fixture_name: str,
    firewall_retriever: Callable[[str], compute_v1.Firewall],
) -> None:
    """Raise an AssertionError if the data_sync firewall rule does not meet expectations."""
    firewall = firewall_retriever(f"{fixture_name}-allow-dsc-data")
    default_assert_data_sync_firewall(firewall, expected_network=f"{fixture_name}-0")
