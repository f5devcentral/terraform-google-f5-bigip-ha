"""Common testing fixtures that can be added to individual test modules."""

import ipaddress
import os
import pathlib
import re
import shutil
import tempfile
import time
from collections import Counter
from datetime import UTC, datetime, timedelta
from typing import Any, cast
lazy from collections.abc import Callable, Generator, Mapping

import cryptography.hazmat.primitives.serialization
import google.auth
import google.auth.credentials
import google.auth.transport
import google.auth.transport.requests
import google.oauth2
import google.oauth2.credentials
import google.oauth2.id_token
import pytest
import requests
import requests.auth
import testinfra
import testinfra.host
from cryptography.hazmat.primitives.asymmetric import ed25519
from filelock import FileLock
from google.api_core import exceptions
from google.cloud import compute_v1, iam_admin_v1, iap_v1, secretmanager_v1, storage
from google.iam.v1 import iam_policy_pb2, policy_pb2

from tests import (
    DEFAULT_INSTANCE_SELF_LINK_PATTERN,
    DEFAULT_REQUESTS_TIMEOUT,
    DEFAULT_WAIT_FOR_TIMEOUT,
    MAX_NIC_COUNT,
    WAIT_FOR_SLEEP_SECS,
    handle_extended_operation,
    skip_destroy_phase,
)
from tests.stateless import DEFAULT_INSTANCE_GROUP_MANAGER_SELF_LINK_PATTERN

DEFAULT_PREFIX = "bigip-ha"
DEFAULT_LABELS = {
    "use_case": "automated-tofu-testing",
    "module": "terraform-google-f5-bigip-ha",
    "driver": "pytest",
}
DEFAULT_REGION = "us-central1"
DEFAULT_TF_STATE_PREFIX = "tests/terraform-google-f5-bigip-ha"
DEFAULT_ADMIN_USER = "admin"
ALL_NETWORKS_CIDR = ipaddress.IPv4Network("172.16.0.0/12")


@pytest.fixture(scope="session")
def subnet_ranges_builder() -> Callable[[int | None], list[ipaddress.IPv4Network]]:
    """Return a builder that will return range of CIDRs to use for test scenario subnets."""
    ranges = list(ALL_NETWORKS_CIDR.subnets(new_prefix=24))[:8]

    def _builder(count: int | None = None) -> list[ipaddress.IPv4Network]:
        if count is None:
            count = MAX_NIC_COUNT
        assert count >= 1
        assert count <= len(ranges)
        return ranges[:count]

    return _builder


@pytest.fixture(scope="session")
def prefix() -> str:
    """Return the prefix to use for test resources.

    Preference will be given to the environment variable TEST_PREFIX with default value of 'bigip-ha'.
    """
    prefix = os.getenv("TEST_PREFIX", DEFAULT_PREFIX)
    if prefix:
        prefix = prefix.strip()
    if not prefix:
        prefix = DEFAULT_PREFIX
    assert prefix
    return prefix


@pytest.fixture(scope="session")
def project_id() -> str:
    """Return the project id to use for tests.

    Preference will be given to the environment variables TEST_GOOGLE_CLOUD_PROJECT and GOOGLE_CLOUD_PROJECT followed by
    the default project identifier associated with local ADC credentials.
    """
    project_id = os.getenv("TEST_GOOGLE_CLOUD_PROJECT") or os.getenv("GOOGLE_CLOUD_PROJECT")
    if project_id:
        project_id = project_id.strip()
    if not project_id:
        _, project_id = google.auth.default()
    assert project_id
    return project_id


@pytest.fixture(scope="session")
def labels() -> dict[str, str]:
    """Return a dict of labels to apply to resources from environment variable TEST_GOOGLE_LABELS.

    If the environment variable TEST_GOOGLE_LABELS is not empty and can be parsed as a comma-separated list of key:value
    pairs then return a dict of keys to values.
    """
    raw = os.getenv("TEST_GOOGLE_LABELS")
    if not raw:
        return DEFAULT_LABELS
    return DEFAULT_LABELS | dict([x.split(":") for x in raw.split(",")])


@pytest.fixture(scope="session")
def region() -> str:
    """Return the Compute Engine region to use for tests.

    Preference will be given to the environment variable TEST_GOOGLE_REGION with fallback to the default value of
    'us-central1'.
    """
    region = os.getenv("TEST_GOOGLE_REGION", DEFAULT_REGION)
    if region:
        region = region.strip()
    if not region:
        region = DEFAULT_REGION
    assert region
    return region


@pytest.fixture(scope="session")
def tf_state_bucket() -> str:
    """Return the Google Cloud Storage bucket name to use for tofu/terraform state files."""
    bucket = os.getenv("TEST_GOOGLE_TF_STATE_BUCKET")
    if bucket:
        bucket = bucket.strip()
    assert bucket
    return bucket


@pytest.fixture(scope="session")
def tf_state_prefix() -> str:
    """Return the prefix to use for tofu/terraform state files in bucket.

    Preference will be given to the variable TEST_GOOGLE_TF_STATE_PREFIX with fallback to the default value of
    'tests/terraform-google-f5-bigip-ha'.
    """
    prefix = os.getenv("TEST_GOOGLE_TF_STATE_PREFIX", DEFAULT_TF_STATE_PREFIX)
    if prefix:
        prefix = prefix.strip()
    if not prefix:
        prefix = DEFAULT_TF_STATE_PREFIX
    assert prefix
    return prefix


@pytest.fixture(scope="session")
def license_keys_retriever() -> Callable[[str], list[str]]:
    """Return a function that can retrieve license keys for a fixture from environment variable."""

    def _retriever(fixture_name: str) -> list[str]:
        keys = os.getenv(f"TEST_{fixture_name.upper().replace('-', '_')}_LICENSE_KEYS")
        assert keys
        return keys.split(",")

    return _retriever


@pytest.fixture(scope="session")
def backend_tf_builder(tf_state_bucket: str, tf_state_prefix: str) -> Callable[[pathlib.Path, str], None]:
    """Create or overwrite a _backend.tf file in the provided fixture_dir that configures GCS backend for state."""

    def _backend_tf(fixture_dir: pathlib.Path, name: str) -> None:
        assert fixture_dir.exists()
        assert name
        fixture_dir.joinpath("_backend.tf").write_text(
            "\n".join(
                [
                    "terraform {",
                    '  backend "gcs" {',
                    f'    bucket = "{tf_state_bucket}"',
                    f'    prefix = "{tf_state_prefix}/{name}"',
                    "  }",
                    "}",
                ],
            ),
        )

    return _backend_tf


@pytest.fixture(scope="session")
def common_fixture_dir_ignores() -> Callable[[Any, list[str]], set[str]]:
    """Return a set of ignore patterns that are unrelated to module sources or supporting files."""
    return shutil.ignore_patterns(".*", "*.md", "*.tfstate*", "*.toml", "uv.lock", "tests")


@pytest.fixture(scope="session")
def root_module_dir() -> pathlib.Path:
    """Return the Path of the root module."""
    root_module_dir = pathlib.Path(__file__).parent.parent.resolve()
    assert root_module_dir.exists()
    assert root_module_dir.is_dir()
    assert root_module_dir.joinpath("main.tf").exists()
    assert root_module_dir.joinpath("outputs.tf").exists()
    assert root_module_dir.joinpath("variables.tf").exists()
    return root_module_dir


@pytest.fixture(scope="session")
def fixture_dir(
    tmp_path_factory: pytest.TempPathFactory,
    backend_tf_builder: Callable[..., None],
    common_fixture_dir_ignores: Callable[[Any, list[str]], set[str]],
    root_module_dir: pathlib.Path,
) -> Callable[[str], pathlib.Path]:
    """Return a builder that makes a copy of the root module with backend configured appropriately."""

    def _builder(name: str) -> pathlib.Path:
        fixture_dir = tmp_path_factory.mktemp(name)
        shutil.copytree(
            src=root_module_dir,
            dst=fixture_dir,
            dirs_exist_ok=True,
            ignore=common_fixture_dir_ignores,
        )
        backend_tf_builder(
            fixture_dir=fixture_dir,
            name=name,
        )
        return fixture_dir

    return _builder


@pytest.fixture(scope="session")
def template_module_dir() -> pathlib.Path:
    """Return the Path of the template module."""
    module_dir = pathlib.Path(__file__).parent.parent.joinpath("modules/template").resolve()
    assert module_dir.exists()
    assert module_dir.is_dir()
    assert module_dir.joinpath("main.tf").exists()
    assert module_dir.joinpath("outputs.tf").exists()
    assert module_dir.joinpath("variables.tf").exists()
    return module_dir


@pytest.fixture(scope="session")
def template_fixture_dir(
    tmp_path_factory: pytest.TempPathFactory,
    backend_tf_builder: Callable[..., None],
    common_fixture_dir_ignores: Callable[[Any, list[str]], set[str]],
    template_module_dir: pathlib.Path,
) -> Callable[[str], pathlib.Path]:
    """Return a builder that makes a copy of the template sub-module source with backend configured appropriately."""

    def _builder(name: str) -> pathlib.Path:
        fixture_dir = tmp_path_factory.mktemp(name)
        shutil.copytree(
            src=template_module_dir,
            dst=fixture_dir,
            dirs_exist_ok=True,
            ignore=common_fixture_dir_ignores,
        )
        backend_tf_builder(
            fixture_dir=fixture_dir,
            name=name,
        )
        return fixture_dir

    return _builder


@pytest.fixture(scope="session")
def instances_client() -> compute_v1.InstancesClient:
    """Return a reusable Compute Engine v1 Instances API client."""
    return compute_v1.InstancesClient()


@pytest.fixture(scope="session")
def instances_builder(instances_client: compute_v1.InstancesClient) -> Callable[[list[str]], list[compute_v1.Instance]]:
    """Return a Instances list builder that takes a list of self-link strings."""

    def _builder(self_links: list[str] | None) -> list[compute_v1.Instance]:
        assert self_links is not None
        instances: list[compute_v1.Instance] = []
        for match in [re.search(DEFAULT_INSTANCE_SELF_LINK_PATTERN, self_link) for self_link in self_links]:
            assert match
            project, zone, name = match.groups()
            instances.append(
                instances_client.get(
                    request=compute_v1.GetInstanceRequest(
                        project=project,
                        zone=zone,
                        instance=name,
                    ),
                ),
            )
        return instances

    return _builder


def get_public_address(instance: compute_v1.Instance, interface_index: int | None = None) -> str:
    """Extract the public IP address of the instance's interface at index."""
    assert instance.network_interfaces
    if interface_index is None:
        # Default to expected management interface
        interface_index = min(len(instance.network_interfaces) - 1, 1)
    interface = instance.network_interfaces[interface_index]
    assert interface
    assert interface.access_configs
    assert interface.access_configs[0]
    assert interface.access_configs[0].nat_i_p
    return interface.access_configs[0].nat_i_p


def get_private_address(instance: compute_v1.Instance, interface_index: int | None = None) -> str:
    """Extract the private IP address of the instance's interface at index."""
    assert instance.network_interfaces
    if interface_index is None:
        # Default to expected management interface
        interface_index = min(len(instance.network_interfaces) - 1, 1)
    interface = instance.network_interfaces[interface_index]
    assert interface
    return interface.network_i_p


@pytest.fixture(scope="session")
def host_builder() -> Callable[[compute_v1.Instance, pathlib.Path, int | None], testinfra.host.Host]:
    """Return a function that will create a testinfra Host for a BIG-IP instance, with custom SSH configuration."""

    def _builder(
        instance: compute_v1.Instance,
        ssh_config: pathlib.Path,
        interface_index: int | None = None,
    ) -> testinfra.host.Host:
        assert instance
        host = get_private_address(instance=instance, interface_index=interface_index)
        # NOTE: Native paramiko fails to close fd's on error, leading to false positive failures and termination of
        # tests. Using wrapped ssh command works correctly.
        return testinfra.get_host(hostspec=f"ssh://admin@{host}", ssh_config=ssh_config.as_posix())

    return _builder


@pytest.fixture(scope="session")
def failover_status_retriever() -> Callable[[testinfra.host.Host], str | None]:
    """Return a retriever of failover status."""

    def _retriever(host: testinfra.host.Host) -> str | None:
        try:
            result = host.run("tmsh show /cm failover-status")
            if result.failed:
                result = host.run("show /cm failover-status")
            if result.failed:
                return None
            status = re.search(r"^Status\s+(\w+)", result.stdout, flags=re.MULTILINE)
            if not status:
                return None
            return status.group(1).lower()
        except RuntimeError, TimeoutError:
            return None

    return _retriever


@pytest.fixture(scope="session")
def wait_for_is_ready(
    host_builder: Callable[[compute_v1.Instance, pathlib.Path, int | None], testinfra.host.Host],
) -> Callable[[compute_v1.Instance, pathlib.Path, int | None, timedelta | None], None]:
    """Return a function that waits for a BIG-IP instance to be ready for use within a given timeout."""
    is_config_ready = re.compile(r"^config\s+yes$", re.MULTILINE)
    is_license_ready = re.compile(r"^license\s+yes$", re.MULTILINE)
    is_provision_ready = re.compile(r"^provision\s+yes$", re.MULTILINE)

    def _is_ready(host: testinfra.host.Host) -> bool:
        try:
            result = host.run("tmsh show /sys ready")
            if result.failed:
                result = host.run("show /sys ready")
            if result.failed:
                return False
            return (
                is_config_ready.search(result.stdout) is not None
                and is_license_ready.search(result.stdout) is not None
                and is_provision_ready.search(result.stdout) is not None
            )
        except RuntimeError, TimeoutError:
            return False

    def _wait(
        instance: compute_v1.Instance,
        ssh_config: pathlib.Path,
        interface_index: int | None = None,
        timeout: timedelta | None = None,
    ) -> None:
        assert instance
        assert ssh_config.exists()
        timeout_ts = datetime.fromisoformat(instance.creation_timestamp) + (
            timeout if timeout is not None else DEFAULT_WAIT_FOR_TIMEOUT
        )
        host = host_builder(instance, ssh_config, interface_index)
        while not _is_ready(host):
            if datetime.now(UTC) > timeout_ts:
                raise TimeoutError
            time.sleep(WAIT_FOR_SLEEP_SECS)

    return _wait


@pytest.fixture(scope="session")
def active_standby_asserter(
    host_builder: Callable[[compute_v1.Instance, pathlib.Path, int | None], testinfra.host.Host],
    failover_status_retriever: Callable[[testinfra.host.Host], str | None],
) -> Callable[[list[compute_v1.Instance], pathlib.Path, int | None, timedelta | None], None]:
    """Return an asserter function that verifies one BIG-IP is 'active' and all others are 'standby'."""

    def _wait_for_status(
        instance: compute_v1.Instance,
        ssh_config: pathlib.Path,
        interface_index: int | None = None,
        timeout: timedelta | None = None,
    ) -> str:
        assert instance
        assert len(instance.network_interfaces) > 1
        assert ssh_config.exists()
        timeout_ts = datetime.fromisoformat(instance.creation_timestamp) + (
            timeout if timeout is not None else DEFAULT_WAIT_FOR_TIMEOUT
        )
        host = host_builder(instance, ssh_config, interface_index)
        result = None
        while result is None:
            result = failover_status_retriever(host)
            if result:
                continue
            if datetime.now(UTC) > timeout_ts:
                raise TimeoutError
            time.sleep(WAIT_FOR_SLEEP_SECS)
        return result

    def _asserter(
        instances: list[compute_v1.Instance],
        ssh_config: pathlib.Path,
        interface_index: int | None = None,
        timeout: timedelta | None = None,
    ) -> None:
        states = Counter(
            [
                _wait_for_status(
                    instance=instance,
                    ssh_config=ssh_config,
                    interface_index=interface_index,
                    timeout=timeout,
                )
                for instance in instances
            ],
        )
        assert states["active"] == 1
        assert states["standby"] == len(instances) - 1
        assert [key for key in states if key not in ["active", "standby"]] == []

    return _asserter


@pytest.fixture(scope="session")
def all_active_asserter(
    host_builder: Callable[[compute_v1.Instance, pathlib.Path, int | None], testinfra.host.Host],
    failover_status_retriever: Callable[[testinfra.host.Host], str | None],
) -> Callable[[list[compute_v1.Instance], pathlib.Path, int | None, timedelta | None], None]:
    """Return an asserter function that verifies all BIG-IP's are in 'active' state."""

    def _wait_for_status(
        instance: compute_v1.Instance,
        ssh_config: pathlib.Path,
        interface_index: int | None = None,
        timeout: timedelta | None = None,
    ) -> str:
        assert instance
        assert ssh_config.exists()
        timeout_ts = datetime.fromisoformat(instance.creation_timestamp) + (
            timeout if timeout is not None else DEFAULT_WAIT_FOR_TIMEOUT
        )
        host = host_builder(instance, ssh_config, interface_index)
        result = None
        while result is None:
            result = failover_status_retriever(host)
            if result:
                continue
            if datetime.now(UTC) > timeout_ts:
                raise TimeoutError
            time.sleep(WAIT_FOR_SLEEP_SECS)
        return result

    def _asserter(
        instances: list[compute_v1.Instance],
        ssh_config: pathlib.Path,
        interface_index: int | None = None,
        timeout: timedelta | None = None,
    ) -> None:
        states = Counter(
            [
                _wait_for_status(
                    instance=instance,
                    ssh_config=ssh_config,
                    interface_index=interface_index,
                    timeout=timeout,
                )
                for instance in instances
            ],
        )
        assert states["active"] == len(instances)
        assert [key for key in states if key != "active"] == []

    return _asserter


@pytest.fixture(scope="session")
def wait_for_onboarding_complete(
    project_id: str,
    instances_client: compute_v1.InstancesClient,
) -> Callable[[compute_v1.Instance, timedelta | None], compute_v1.Instance]:
    """Return a function that will wait until the instance has been running for the duration provided."""

    def _onboarding_complete(instance: compute_v1.Instance) -> bool:
        """Return True if the instance's guest-attribute 'f5-big-ip/onboarding' is 'complete'."""
        try:
            response = instances_client.get_guest_attributes(
                request=compute_v1.GetGuestAttributesInstanceRequest(
                    instance=instance.name,
                    project=project_id,
                    zone=instance.zone.split("/")[-1],
                    variable_key="f5-big-ip/onboarding",
                ),
            )
        except exceptions.NotFound:
            return False

        return response.variable_value == "complete"

    def _wait(instance: compute_v1.Instance, timeout: timedelta | None = None) -> compute_v1.Instance:
        assert instance
        timeout_ts = datetime.fromisoformat(instance.creation_timestamp) + (
            timeout if timeout is not None else DEFAULT_WAIT_FOR_TIMEOUT
        )
        while not _onboarding_complete(instance):
            if datetime.now(UTC) > timeout_ts:
                raise TimeoutError
            time.sleep(10)
        return instances_client.get(
            request=compute_v1.GetInstanceRequest(
                instance=instance.name,
                project=project_id,
                zone=instance.zone.split("/")[-1],
            ),
        )

    return _wait


@pytest.fixture(scope="session")
def guest_attributes_asserter(
    project_id: str,
    instances_client: compute_v1.InstancesClient,
) -> Callable[[compute_v1.Instance, dict[str, str] | None], None]:
    """Return an asserter of instance guest attributes."""

    def _asserter(instance: compute_v1.Instance, expected_attributes: dict[str, str] | None = None) -> None:
        if expected_attributes is None:
            expected_attributes = {
                "mgmt-iface": "complete",
                "onboarding": "complete",
                "runtime-init-checksum": "complete",
                "runtime-init-download": "complete",
                "runtime-init-execution": "complete",
                "runtime-init-install": "complete",
                "set-db": "complete",
            }
            if len(instance.network_interfaces) <= 1:
                del expected_attributes["mgmt-iface"]
        assert instance
        try:
            attributes = instances_client.get_guest_attributes(
                request=compute_v1.GetGuestAttributesInstanceRequest(
                    instance=instance.name,
                    project=project_id,
                    zone=instance.zone.split("/")[-1],
                    query_path="f5-big-ip/",
                ),
            )
            assert attributes
            assert attributes.query_value
            attributes_dict = {entry.key: entry.value for entry in attributes.query_value.items}
            assert all(item in attributes_dict.items() for item in expected_attributes.items())
        except exceptions.NotFound:
            raise AssertionError from None

    return _asserter


@pytest.fixture(scope="session")
def instance_templates_client() -> compute_v1.InstanceTemplatesClient:
    """Return a reusable Compute Engine v1 Instance Templates API client."""
    return compute_v1.InstanceTemplatesClient()


@pytest.fixture(scope="session")
def networks_client() -> compute_v1.NetworksClient:
    """Return an initialized Compute Engine v1 Networks API client."""
    return compute_v1.NetworksClient()


@pytest.fixture(scope="session")
def routers_client() -> compute_v1.RoutersClient:
    """Return an initialized Compute Engine v1 Routers API client."""
    return compute_v1.RoutersClient()


@pytest.fixture(scope="session")
def subnetworks_client() -> compute_v1.SubnetworksClient:
    """Return an initialized Compute Engine v1 Subnetworks API client."""
    return compute_v1.SubnetworksClient()


@pytest.fixture(scope="session")
def network_builder(
    request: pytest.FixtureRequest,
    project_id: str,
    region: str,
    networks_client: compute_v1.NetworksClient,
    routers_client: compute_v1.RoutersClient,
) -> Callable[[str, str], str]:
    """Return a builder of global VPC networks."""

    def _builder(name: str, description: str | None = None, enable_nat: bool | None = None) -> str:
        """Create a VPC network with given name, returning it's self-link, with automatic deletion after use."""
        assert name
        if description is None:
            description = "VPC network for automated BIG-IP HA repo testing."

        def _cleanup() -> None:
            if not skip_destroy_phase():
                if enable_nat:
                    handle_extended_operation(
                        routers_client.delete(
                            request=compute_v1.DeleteRouterRequest(
                                router=name,
                                project=project_id,
                                region=region,
                            ),
                        ),
                    )
                handle_extended_operation(
                    networks_client.delete(
                        request=compute_v1.DeleteNetworkRequest(
                            network=name,
                            project=project_id,
                        ),
                    ),
                )

        try:
            network = networks_client.get(
                request=compute_v1.GetNetworkRequest(
                    network=name,
                    project=project_id,
                ),
            )
            self_link = network.self_link
        except exceptions.NotFound:
            handle_extended_operation(
                networks_client.insert(
                    request=compute_v1.InsertNetworkRequest(
                        network_resource=compute_v1.Network(
                            name=name,
                            auto_create_subnetworks=False,
                            description=description,
                        ),
                        project=project_id,
                    ),
                ),
            )
            self_link = f"https://www.googleapis.com/compute/v1/projects/{project_id}/global/networks/{name}"
        if enable_nat:
            try:
                routers_client.get(
                    request=compute_v1.GetRouterRequest(
                        router=name,
                        project=project_id,
                        region=region,
                    ),
                )
            except exceptions.NotFound:
                handle_extended_operation(
                    routers_client.insert(
                        request=compute_v1.InsertRouterRequest(
                            router_resource=compute_v1.Router(
                                name=name,
                                nats=[
                                    compute_v1.RouterNat(
                                        name=name,
                                        endpoint_types=[
                                            "ENDPOINT_TYPE_VM",
                                        ],
                                        nat_ip_allocate_option="AUTO_ONLY",
                                        source_subnetwork_ip_ranges_to_nat="ALL_SUBNETWORKS_ALL_IP_RANGES",
                                    ),
                                ],
                                network=self_link,
                            ),
                            project=project_id,
                            region=region,
                        ),
                    ),
                )
        request.addfinalizer(_cleanup)
        return self_link

    return _builder


@pytest.fixture(scope="session")
def subnet_builder(
    request: pytest.FixtureRequest,
    project_id: str,
    region: str,
    subnetworks_client: compute_v1.SubnetworksClient,
) -> Callable[[str, str, str], str]:
    """Return a builder of subnets."""

    def _builder(
        name: str,
        cidr: str,
        network_self_link: str,
        description: str | None = None,
    ) -> str:
        """Create a VPC subnetwork with given name, returning it's self-link, with automatic deletion after use."""
        assert name
        assert cidr
        assert network_self_link
        if description is None:
            description = "VPC subnet for automated BIG-IP HA repo testing."

        def _cleanup() -> None:
            if not skip_destroy_phase():
                handle_extended_operation(
                    subnetworks_client.delete(
                        request=compute_v1.DeleteSubnetworkRequest(
                            subnetwork=name,
                            project=project_id,
                            region=region,
                        ),
                    ),
                )

        try:
            subnet = subnetworks_client.get(
                request=compute_v1.GetSubnetworkRequest(
                    subnetwork=name,
                    project=project_id,
                    region=region,
                ),
            )
            self_link = subnet.self_link
        except exceptions.NotFound:
            handle_extended_operation(
                subnetworks_client.insert(
                    request=compute_v1.InsertSubnetworkRequest(
                        subnetwork_resource=compute_v1.Subnetwork(
                            name=name,
                            description=description,
                            network=network_self_link,
                            ip_cidr_range=cidr,
                            region=region,
                        ),
                        project=project_id,
                        region=region,
                    ),
                ),
            )
            self_link = (
                f"https://www.googleapis.com/compute/v1/projects/{project_id}/regions/{region}/subnetworks/{name}"
            )

        request.addfinalizer(_cleanup)
        return self_link

    return _builder


@pytest.fixture(scope="session")
def iam_admin_client() -> iam_admin_v1.IAMClient:
    """Return an initialized IAM Admin v1 client."""
    return iam_admin_v1.IAMClient()


@pytest.fixture(scope="session")
def service_account_builder(
    request: pytest.FixtureRequest,
    project_id: str,
    iam_admin_client: iam_admin_v1.IAMClient,
) -> Callable[[str, str, str], str]:
    """Return a builder of service accounts."""

    def _builder(
        name: str,
        display_name: str | None = None,
        description: str | None = None,
    ) -> str:
        """Create a service account with given name, returning it's email address, with automatic deletion after use."""
        if display_name is None:
            display_name = "terraform-google-f5-bigip-ha test account"
        if description is None:
            description = "A test service account for automated BIG-IP HA repo testing."

        def _cleanup() -> None:
            if not skip_destroy_phase():
                iam_admin_client.delete_service_account(
                    request=iam_admin_v1.DeleteServiceAccountRequest(
                        name=sa.name,
                    ),
                )

        try:
            sa_accounts = iam_admin_client.list_service_accounts(
                name=f"projects/{project_id}",
            )
            sa = next(sa for sa in sa_accounts if re.search(f"serviceAccounts/{name}", sa.name))
        except StopIteration, exceptions.NotFound:
            sa = iam_admin_client.create_service_account(
                request=iam_admin_v1.CreateServiceAccountRequest(
                    account_id=name,
                    name=f"projects/{project_id}",
                    service_account=iam_admin_v1.ServiceAccount(
                        display_name=display_name,
                        description=description,
                    ),
                ),
            )
        request.addfinalizer(_cleanup)
        return sa.email

    return _builder


@pytest.fixture(scope="session")
def region_instance_group_managers_client() -> compute_v1.RegionInstanceGroupManagersClient:
    """Return a reusable Compute Engine v1 Regional Instance Group Managers Client API client."""
    return compute_v1.RegionInstanceGroupManagersClient()


@pytest.fixture(scope="session")
def region_instance_groups_client() -> compute_v1.RegionInstanceGroupsClient:
    """Return a reusable Compute Engine v1 Instance Groups Client API client."""
    return compute_v1.RegionInstanceGroupsClient()


@pytest.fixture(scope="session")
def firewalls_client() -> compute_v1.FirewallsClient:
    """Return a reusable Compute Engine v1 Firewalls Client API client."""
    return compute_v1.FirewallsClient()


@pytest.fixture(scope="session")
def source_cidr() -> str:
    """Return the public IPv4 address of this testing machine, as reported by AWS, to use as testing source CIDR."""
    ip_address = requests.get("https://checkip.amazonaws.com", timeout=DEFAULT_REQUESTS_TIMEOUT).text.strip()
    assert ip_address
    return f"{ip_address}/32"


@pytest.fixture(scope="session")
def allow_iap_ingress_firewall_builder(
    request: pytest.FixtureRequest,
    project_id: str,
    firewalls_client: compute_v1.FirewallsClient,
) -> Callable[[str, str], str]:
    """Return a builder of VPC network firewalls that allow ingress to everything from IAP sources."""

    def _builder(network: str, name: str) -> str:
        """Create a Firewall Rule on the network."""

        def _cleanup() -> None:
            if not skip_destroy_phase():
                firewalls_client.delete(
                    request=compute_v1.DeleteFirewallRequest(
                        firewall=name,
                        project=project_id,
                    ),
                )

        try:
            rule = firewalls_client.get(
                request=compute_v1.GetFirewallRequest(
                    firewall=name,
                    project=project_id,
                ),
            )
        except exceptions.NotFound:
            rule = firewalls_client.insert(
                request=compute_v1.InsertFirewallRequest(
                    firewall_resource=compute_v1.Firewall(
                        name=name,
                        description="Allow ingress from IAP",
                        direction="INGRESS",
                        priority=500,
                        network=network,
                        allowed=[
                            compute_v1.Allowed(
                                I_p_protocol="all",
                            ),
                        ],
                        source_ranges=[
                            "35.235.240.0/20",
                        ],
                    ),
                    project=project_id,
                ),
            )
        request.addfinalizer(_cleanup)
        return rule.self_link

    return _builder


@pytest.fixture(scope="session")
def runtime_init_conf() -> str:
    """Return a runtime-init configuration YAML as string."""
    runtime_init_conf = pathlib.Path(__file__).parent.joinpath("files/runtime-init-conf.yaml").resolve()
    assert runtime_init_conf.exists()
    assert runtime_init_conf.is_file()
    return runtime_init_conf.read_text()


@pytest.fixture(scope="session")
def storage_client() -> storage.Client:
    """Return an initialized Storage v1 API client."""
    return storage.Client()


@pytest.fixture(scope="session")
def bucket_builder(
    request: pytest.FixtureRequest,
    pytestconfig: pytest.Config,
    project_id: str,
    storage_client: storage.Client,
) -> Callable[[str], str]:
    """Return a builder of GCS buckets."""

    def _builder(prefix: str, readers: list[str] | None = None, writers: list[str] | None = None) -> str:
        """Create a storage bucket with given prefix, returning it's name, with automatic deletion after use."""
        assert prefix
        cache_key = f"terraform-google-f5-bigip-ha/bucket-{prefix}"
        name = pytestconfig.cache.get(cache_key, None)
        if name is None:
            name = f"{prefix}-{os.urandom(2).hex()}"
            pytestconfig.cache.set(cache_key, name)

        def _cleanup() -> None:
            if not skip_destroy_phase():
                try:
                    bucket = storage_client.get_bucket(
                        bucket_or_name=name,
                    )
                    bucket.delete(force=True)
                    pytestconfig.cache.set(cache_key, None)
                except exceptions.NotFound:
                    pytestconfig.cache.set(cache_key, None)

        try:
            bucket = storage_client.get_bucket(
                bucket_or_name=name,
            )
        except exceptions.NotFound:
            bucket = storage_client.create_bucket(
                bucket_or_name=name,
                user_project=project_id,
                project=project_id,
            )
            bucket.iam_configuration.uniform_bucket_level_access_enabled = True
        assert bucket
        if readers or writers:
            policy = bucket.get_iam_policy()
            if readers:
                policy.bindings.append({"role": "roles/storage.objectViewer", "members": readers})
            if writers:
                policy.bindings.append({"role": "roles/storage.objectAdmin", "members": writers})
            bucket.set_iam_policy(policy)
        request.addfinalizer(_cleanup)
        assert bucket.name
        return bucket.name

    return _builder


@pytest.fixture(scope="session")
def wait_for_instance_group_manager_deleted(
    region_instance_group_managers_client: compute_v1.RegionInstanceGroupManagersClient,
) -> Callable[[str, timedelta | None], None]:
    """Return a function that will wait until the instance group manager no longer exists."""

    def _exists(self_link: str) -> bool:
        assert self_link
        match = re.search(DEFAULT_INSTANCE_GROUP_MANAGER_SELF_LINK_PATTERN, self_link)
        assert match
        project, region, name = match.groups()
        try:
            _ = region_instance_group_managers_client.get(
                request=compute_v1.GetRegionInstanceGroupManagerRequest(
                    project=project,
                    region=region,
                    instance_group_manager=name,
                ),
            )
        except exceptions.NotFound:
            return False
        return True

    def _wait(
        self_link: str,
        timeout: timedelta | None = None,
    ) -> None:
        # Don't wait for destruction if it isn't going to happen
        if skip_destroy_phase():
            return
        timeout_ts = datetime.now(UTC) + (timeout if timeout is not None else DEFAULT_WAIT_FOR_TIMEOUT)
        while _exists(self_link):
            if datetime.now(UTC) > timeout_ts:
                raise TimeoutError
            time.sleep(60)

    return _wait


@pytest.fixture(scope="session")
def secret_manager_client() -> secretmanager_v1.SecretManagerServiceClient:
    """Return a reusable Secret Manager v1 Target Pools API client."""
    return secretmanager_v1.SecretManagerServiceClient()


@pytest.fixture(scope="session")
def secret_retriever(
    secret_manager_client: secretmanager_v1.SecretManagerServiceClient,
    project_id: str,
) -> Callable[[str, str | None], bytes]:
    """Return a function that can retrieve the raw data from a named Secret Manager secret."""

    def _retriever(name: str, version: str | None = None) -> bytes:
        assert name
        if not version:
            version = "latest"
        value = secret_manager_client.access_secret_version(
            request=secretmanager_v1.AccessSecretVersionRequest(
                name=f"projects/{project_id}/secrets/{name}/versions/{version}",
            ),
        )
        assert value
        assert value.payload
        return value.payload.data

    return _retriever


@pytest.fixture(scope="session")
def firewall_retriever(
    firewalls_client: compute_v1.FirewallsClient,
    project_id: str,
) -> Callable[[str], compute_v1.Firewall]:
    """Return a function that will return the Firewall object for the named firewall, or raise a NotFound exception."""

    def _retriever(name: str) -> compute_v1.Firewall:
        return firewalls_client.get(
            request=compute_v1.GetFirewallRequest(
                firewall=name,
                project=project_id,
            ),
        )

    return _retriever


@pytest.fixture(scope="session")
def addresses_client() -> compute_v1.AddressesClient:
    """Return a reusable Compute Engine v1 Addresses API client."""
    return compute_v1.AddressesClient()


@pytest.fixture(scope="session")
def address_retriever(
    addresses_client: compute_v1.AddressesClient,
    project_id: str,
    region: str,
) -> Callable[[str], compute_v1.Address]:
    """Return a function that will return the Address object for the named address, or raise a NotFound exception."""

    def _retriever(name: str) -> compute_v1.Address:
        return addresses_client.get(
            request=compute_v1.GetAddressRequest(
                address=name,
                project=project_id,
                region=region,
            ),
        )

    return _retriever


@pytest.fixture(scope="session")
def ssh_key_pair(
    pytestconfig: pytest.Config,
) -> Generator[tuple[bytes, bytes]]:
    """Return a cached SSH key pair if available, or create an ed25519 SSH key pair.

    NOTE: If the environment variables TEST_SSH_PRIVATE_KEY_FILE and TEST_SSH_PUBLIC_KEY_FILE are not empty, the
    contents of those files will be used in preference to generating a key pair.
    """
    cached_key_pair = pytestconfig.cache.get("terraform-google-f5-bigip-ha/ssh", None)
    if cached_key_pair is None:
        private_key_file = os.getenv("TEST_SSH_PRIVATE_KEY_FILE")
        public_key_file = os.getenv("TEST_SSH_PUBLIC_KEY_FILE")
        if private_key_file and public_key_file:
            private_key = pathlib.Path(private_key_file).expanduser().read_bytes()
            assert cryptography.hazmat.primitives.serialization.load_ssh_private_key(private_key, password=None)
            public_key = pathlib.Path(public_key_file).expanduser().read_bytes()
            assert cryptography.hazmat.primitives.serialization.load_ssh_public_key(public_key)
        else:
            key = ed25519.Ed25519PrivateKey.generate()
            assert key
            private_key = key.private_bytes(
                encoding=cryptography.hazmat.primitives.serialization.Encoding.PEM,
                format=cryptography.hazmat.primitives.serialization.PrivateFormat.OpenSSH,
                encryption_algorithm=cryptography.hazmat.primitives.serialization.NoEncryption(),
            )
            assert private_key
            public_key = key.public_key().public_bytes(
                encoding=cryptography.hazmat.primitives.serialization.Encoding.OpenSSH,
                format=cryptography.hazmat.primitives.serialization.PublicFormat.OpenSSH,
            )
            assert public_key
        key_pair = (private_key, public_key)
        cached_key_pair = (private_key.decode("utf-8"), public_key.decode("utf-8"))
        pytestconfig.cache.set("f5-bigip-on-google-the-hard-way/ssh", cached_key_pair)
    else:
        key_pair = (
            cached_key_pair[0].encode("utf-8"),
            cached_key_pair[1].encode("utf-8"),
        )
    yield key_pair
    if not skip_destroy_phase():
        pytestconfig.cache.set("terraform-google-f5-bigip-ha/ssh", None)


@pytest.fixture(scope="session")
def ssh_private_key(ssh_key_pair: tuple[bytes, bytes]) -> bytes:
    """Return the SSH private key as bytes."""
    return ssh_key_pair[0]


@pytest.fixture(scope="session")
def ssh_public_key(ssh_key_pair: tuple[bytes, bytes]) -> bytes:
    """Return the SSH public key as bytes."""
    return ssh_key_pair[1]


@pytest.fixture(scope="session")
def ssh_private_key_file(ssh_private_key: bytes) -> Generator[pathlib.Path]:
    """Create an SSH private key file that will be removed during context exit."""
    assert ssh_private_key
    with tempfile.NamedTemporaryFile(
        mode="w+b",
        prefix="bigip-the-hard-way-key",
        suffix=None,
        delete_on_close=False,
        delete=True,
    ) as private_key:
        private_key.write(ssh_private_key)
        private_key.close()
        yield pathlib.Path(private_key.name)


@pytest.fixture(scope="session")
def iap_admin_client() -> iap_v1.IdentityAwareProxyAdminServiceClient:
    """Return a reusable IAP v1 Admin Service API client."""
    return iap_v1.IdentityAwareProxyAdminServiceClient()


@pytest.fixture(scope="session")
def iap_dest_group(
    prefix: str,
    project_id: str,
    region: str,
    current_account: str,
    iap_admin_client: iap_v1.IdentityAwareProxyAdminServiceClient,
) -> Generator[str]:
    """Create an IAP TCP tunneling dest group that encompasses all CIDRs used in tests, with cleanup after yield."""
    current_member = f"user:{current_account}"
    try:
        dest_group = iap_admin_client.get_tunnel_dest_group(
            request=iap_v1.GetTunnelDestGroupRequest(
                name=f"projects/{project_id}/iap_tunnel/locations/{region}/destGroups/{prefix}",
            ),
        )
    except exceptions.NotFound:
        dest_group = iap_admin_client.create_tunnel_dest_group(
            request=iap_v1.CreateTunnelDestGroupRequest(
                tunnel_dest_group_id=prefix,
                parent=f"projects/{project_id}/iap_tunnel/locations/{region}",
                tunnel_dest_group=iap_v1.TunnelDestGroup(
                    name=prefix,
                    cidrs=[str(ALL_NETWORKS_CIDR)],
                ),
            ),
        )
    policy = iap_admin_client.get_iam_policy(
        request=iam_policy_pb2.GetIamPolicyRequest(
            resource=dest_group.name,
        ),
    )
    try:
        binding = next(binding for binding in policy.bindings if binding.role == "roles/iap.tunnelResourceAccessor")
        if current_member not in binding.members:
            binding.members.append(current_member)
            iap_admin_client.set_iam_policy(
                request=iam_policy_pb2.SetIamPolicyRequest(
                    resource=dest_group.name,
                    policy=policy,
                ),
            )
    except StopIteration:
        policy.bindings.append(
            policy_pb2.Binding(
                role="roles/iap.tunnelResourceAccessor",
                members=[current_member],
            ),
        )
        iap_admin_client.set_iam_policy(
            request=iam_policy_pb2.SetIamPolicyRequest(
                resource=dest_group.name,
                policy=policy,
            ),
        )
    yield dest_group.name
    if not skip_destroy_phase():
        policy = iap_admin_client.get_iam_policy(
            request=iam_policy_pb2.GetIamPolicyRequest(
                resource=dest_group.name,
            ),
        )
        try:
            binding = next(binding for binding in policy.bindings if binding.role == "roles/iap.tunnelResourceAccessor")
            if current_member in binding.members:
                binding.members.remove(current_member)
                iap_admin_client.set_iam_policy(
                    request=iam_policy_pb2.SetIamPolicyRequest(
                        resource=dest_group.name,
                        policy=policy,
                    ),
                )
        except StopIteration:
            pass
        iap_admin_client.delete_tunnel_dest_group(
            request=iap_v1.DeleteTunnelDestGroupRequest(
                name=dest_group.name,
            ),
        )


@pytest.fixture(scope="session")
def ssh_config_builder(
    project_id: str,
    region: str,
    ssh_private_key_file: pathlib.Path,
    iap_dest_group: str,
) -> Callable[[str], Generator[pathlib.Path]]:
    """Return a function to create an SSH config file to use for python test authentication."""

    def _builder(network: str) -> Generator[pathlib.Path]:
        data = f"""Host *
\tUser admin
\tCheckHostIP no
\tIdentitiesOnly no
\tIdentityFile {ssh_private_key_file.as_posix()}
\tPasswordAuthentication yes
\tPreferredAuthentications publickey,password
\tProxyCommand gcloud compute start-iap-tunnel %h %p --listen-on-stdin --dest-group {iap_dest_group.rsplit("/", maxsplit=1)[-1]} --network {network} --region {region} --project {project_id}
\tUserKnownHostsFile /dev/null
\tStrictHostKeyChecking no
"""  # noqa: E501
        with tempfile.NamedTemporaryFile(
            mode="w",
            prefix="ssh_config",
            suffix=None,
            encoding="utf-8",
            delete_on_close=False,
            delete=True,
        ) as config_file:
            config_file.write(data)
            config_file.close()
            yield pathlib.Path(config_file.name)

    return _builder


@pytest.fixture(scope="session")
def projects_client() -> compute_v1.ProjectsClient:
    """Return an initialized Compute Engine v1 Projects API client."""
    return compute_v1.ProjectsClient()


@pytest.fixture(scope="session")
def get_project_metadata(
    projects_client: compute_v1.ProjectsClient,
    project_id: str,
) -> Callable[[], compute_v1.Metadata]:
    """Return a function to get latest project metadata."""

    def _retriever() -> compute_v1.Metadata:
        project = projects_client.get(
            request=compute_v1.GetProjectRequest(
                project=project_id,
            ),
        )
        assert project
        assert project.common_instance_metadata
        return project.common_instance_metadata

    return _retriever


@pytest.fixture(scope="session")
def set_project_metadata(
    projects_client: compute_v1.ProjectsClient,
    project_id: str,
) -> Callable[[compute_v1.Metadata], None]:
    """Return a function to update project metadata."""

    def _setter(metadata: compute_v1.Metadata) -> None:
        handle_extended_operation(
            projects_client.set_common_instance_metadata(
                request=compute_v1.SetCommonInstanceMetadataProjectRequest(
                    metadata_resource=metadata,
                    project=project_id,
                ),
            ),
        )

    return _setter


def add_ssh_key_to_metadata(metadata: compute_v1.Metadata, ssh_key_entry: str) -> bool:
    """Add the provided key entry to metadata, returning bool flag if the metadata was changed."""
    ssh_keys = [
        entry
        for sublist in [item.value.splitlines() for item in metadata.items if item.key == "ssh-keys"]
        for entry in sublist
    ]
    # Is the key already present?
    if any(key == ssh_key_entry for key in ssh_keys):
        return False
    ssh_keys.append(ssh_key_entry)
    metadata.items = [item for item in metadata.items if item.key != "ssh-keys"]
    metadata.items.append(compute_v1.Items(key="ssh-keys", value="\n".join(ssh_keys)))
    return True


def remove_ssh_key_from_metadata(metadata: compute_v1.Metadata, ssh_key_entry: str) -> bool:
    """Remove the provided key entry from metadata, returning bool flag if the metadata was changed."""
    ssh_keys = [
        entry
        for sublist in [item.value.splitlines() for item in metadata.items if item.key == "ssh-keys"]
        for entry in sublist
    ]
    # Nothing to do if the provided key is not present
    if not any(key == ssh_key_entry for key in ssh_keys):
        return False
    ssh_keys = [key for key in ssh_keys if key != ssh_key_entry]
    metadata.items = [item for item in metadata.items if item.key != "ssh-keys"]
    if len(ssh_keys) > 0:
        metadata.items.append(compute_v1.Items(key="ssh-keys", value="\n".join(ssh_keys)))
    return True


@pytest.fixture(scope="session")
def project_metadata_ssh_key(
    tmp_path_factory: pytest.TempPathFactory,
    get_project_metadata: Callable[[], compute_v1.Metadata],
    set_project_metadata: Callable[[compute_v1.Metadata], None],
    ssh_public_key: bytes,
) -> Generator[None]:
    """Add an SSH key to the project with removal after context is completed."""
    lock = tmp_path_factory.getbasetemp().parent.joinpath("metadata.lck")
    with FileLock(lock.as_posix()):
        new_key_entry = f"admin:{ssh_public_key.decode(encoding='utf-8').strip()}"
        metadata = get_project_metadata()
        if add_ssh_key_to_metadata(metadata=metadata, ssh_key_entry=new_key_entry):
            set_project_metadata(metadata)
    yield
    if not skip_destroy_phase():
        with FileLock(lock.as_posix()):
            metadata = get_project_metadata()
            if remove_ssh_key_from_metadata(metadata=metadata, ssh_key_entry=new_key_entry):
                set_project_metadata(metadata)


@pytest.fixture(scope="session")
def current_account() -> str:
    """Return the current Google account determined using default credential discovery."""
    credentials, _ = google.auth.default()
    assert credentials
    # Only handling user accounts for now
    assert isinstance(credentials, google.oauth2.credentials.Credentials)
    credentials = cast("google.oauth2.credentials.Credentials", credentials)
    if credentials.token_state != google.auth.credentials.TokenState.FRESH:
        credentials.refresh(google.auth.transport.requests.Request())
    info = google.oauth2.id_token.verify_oauth2_token(
        credentials.id_token,
        google.auth.transport.requests.Request(),
    )
    assert info
    assert isinstance(info, Mapping)
    assert info["email"]
    return info["email"]
