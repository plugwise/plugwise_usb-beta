"""Test the internal schedule action through Home Assistant."""

from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from unittest.mock import AsyncMock, Mock

from plugwise_usb.api import NodeFeature, NodeInfo, RelayState
from plugwise_usb.exceptions import NodeError, NodeTimeout
import pytest

from homeassistant.components.plugwise_usb import async_setup
from homeassistant.components.plugwise_usb.const import DOMAIN, NODES, STICK
from homeassistant.components.plugwise_usb.coordinator import (
    PlugwiseUSBConfigEntry,
    PlugwiseUSBDataUpdateCoordinator,
)
from homeassistant.components.plugwise_usb.services import SERVICE_SET_INTERNAL_SCHEDULE
from homeassistant.config_entries import ConfigEntryState
from homeassistant.const import ATTR_DEVICE_ID
from homeassistant.core import Context, HomeAssistant
from homeassistant.exceptions import HomeAssistantError, Unauthorized
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers.service import async_get_all_descriptions
from homeassistant.helpers.translation import async_get_translations
import probatio

type AddDevice = Callable[[str], tuple[str, PlugwiseUSBDataUpdateCoordinator, Mock]]


@pytest.fixture
async def add_device(
    hass: HomeAssistant, mock_config_entry: PlugwiseUSBConfigEntry
) -> AddDevice:
    """Register the action and add devices to a loaded mock USB stick."""
    assert await async_setup(hass, {})
    mock_config_entry.add_to_hass(hass)
    mock_config_entry.mock_state(hass, ConfigEntryState.LOADED)
    mock_config_entry.runtime_data = {STICK: Mock(disconnect=AsyncMock()), NODES: {}}
    registry = dr.async_get(hass)

    def add(mac: str) -> tuple[str, PlugwiseUSBDataUpdateCoordinator, Mock]:
        node = Mock()
        node.node_info = NodeInfo(mac=mac, name=f"Test node {mac[-1]}")
        node.relay_state = RelayState(
            state=True, timestamp=datetime(2026, 1, 1, tzinfo=UTC)
        )
        node.features = (NodeFeature.SCHEDULE_CONTROL,)
        node.is_loaded = node.available = True
        node.set_schedule_enabled = AsyncMock(side_effect=lambda enabled: enabled)
        node.get_state = AsyncMock()
        coordinator = PlugwiseUSBDataUpdateCoordinator(hass, mock_config_entry, node)
        mock_config_entry.runtime_data[NODES][mac] = coordinator
        device = registry.async_get_or_create(
            config_entry_id=mock_config_entry.entry_id,
            identifiers={(DOMAIN, mac)},
            name=node.node_info.name,
        )
        return device.id, device.name, coordinator, node

    return add


@pytest.mark.parametrize(
    ("disabled", "expected_enabled"), [(True, False), (False, True)]
)
async def test_schedule_command(
    hass: HomeAssistant, add_device: AddDevice, disabled: bool, expected_enabled: bool
) -> None:
    """Both values use the same action and only update a fresh relay observation."""
    device_id, device_name, coordinator, node = add_device("1111111111111111")
    other_value = object()
    coordinator.async_set_updated_data(
        {NodeFeature.POWER: other_value, NodeFeature.RELAY: node.relay_state}
    )

    async def command(enabled: bool) -> bool:
        node.relay_state = RelayState(
            state=False, timestamp=node.relay_state.timestamp + timedelta(seconds=1)
        )
        return enabled

    node.set_schedule_enabled.side_effect = command
    node.set_schedule_enabled.assert_not_called()
    result = await hass.services.async_call(
        DOMAIN,
        SERVICE_SET_INTERNAL_SCHEDULE,
        {ATTR_DEVICE_ID: device_id, "disabled": disabled},
        blocking=True,
        return_response=True,
    )

    assert result == {"confirmed_devices": [device_name]}
    node.set_schedule_enabled.assert_awaited_once_with(expected_enabled)
    node.get_state.assert_not_called()
    assert coordinator.data[NodeFeature.POWER] is other_value
    assert coordinator.data[NodeFeature.RELAY] is node.relay_state


async def test_schedule_batch_deduplicates_and_leaves_other_devices_alone(
    hass: HomeAssistant, add_device: AddDevice
) -> None:
    """Use one call for selected devices only, without polling unchanged relays."""
    a_id, a_name, a_coordinator, a_node = add_device("1111111111111111")
    b_id, b_name, _, b_node = add_device("2222222222222222")
    _, _, _, other_node = add_device("3333333333333333")
    result = await hass.services.async_call(
        DOMAIN,
        SERVICE_SET_INTERNAL_SCHEDULE,
        {ATTR_DEVICE_ID: [a_id, b_id, a_id], "disabled": True},
        blocking=True,
        return_response=True,
    )
    assert result == {"confirmed_devices": [a_name, b_name]}
    a_node.set_schedule_enabled.assert_awaited_once_with(False)
    b_node.set_schedule_enabled.assert_awaited_once_with(False)
    other_node.set_schedule_enabled.assert_not_called()
    assert a_coordinator.data is None


@pytest.mark.parametrize(
    "error", [NodeTimeout("Timed out"), NodeError("Unexpected ACK")]
)
async def test_schedule_batch_continues_after_failures(
    hass: HomeAssistant, add_device: AddDevice, error: Exception
) -> None:
    """Report partial failure and continue with reachable supported devices."""
    bad_id, _, _, bad_node = add_device("1111111111111111")
    unavailable_id, _, _, unavailable = add_device("2222222222222222")
    unsupported_id, _, _, unsupported = add_device("3333333333333333")
    good_id, _, _, good_node = add_device("4444444444444444")
    bad_node.set_schedule_enabled.side_effect = error
    unavailable.available = False
    unsupported.features = ()
    registry = dr.async_get(hass)
    registry.async_update_device(bad_id, name_by_user="My Circle")
    registry.async_update_device(unsupported_id, name=None)

    with pytest.raises(HomeAssistantError) as exc:
        await hass.services.async_call(
            DOMAIN,
            SERVICE_SET_INTERNAL_SCHEDULE,
            {
                ATTR_DEVICE_ID: [bad_id, unavailable_id, unsupported_id, good_id],
                "disabled": True,
            },
            blocking=True,
        )

    assert exc.value.translation_key == "schedule_action_failed"
    assert exc.value.translation_placeholders["confirmed_count"] == "1"
    failures = exc.value.translation_placeholders["failures"]
    assert f"My Circle: {error}" in failures
    assert "Test node 2" in failures
    assert "3333333333333333:" in failures
    assert unsupported_id not in failures
    unavailable.set_schedule_enabled.assert_not_called()
    unsupported.set_schedule_enabled.assert_not_called()
    good_node.set_schedule_enabled.assert_awaited_once_with(False)


@pytest.mark.parametrize(
    "data", [{}, {ATTR_DEVICE_ID: [], "disabled": True}, {ATTR_DEVICE_ID: "id"}]
)
async def test_schedule_requires_targets_and_value(
    hass: HomeAssistant, data: dict
) -> None:
    """Reject missing or empty targets and a missing desired setting."""
    assert await async_setup(hass, {})
    with pytest.raises(probatio.Invalid):
        await hass.services.async_call(
            DOMAIN, SERVICE_SET_INTERNAL_SCHEDULE, data, blocking=True
        )


async def test_schedule_action_after_unload(
    hass: HomeAssistant,
    mock_config_entry: PlugwiseUSBConfigEntry,
    add_device: AddDevice,
) -> None:
    """Keep the action registered and reject stale device targets after unload."""
    device_id, _, _, node = add_device("1111111111111111")
    mock_config_entry.mock_state(hass, ConfigEntryState.NOT_LOADED)

    with pytest.raises(HomeAssistantError) as exc:
        await hass.services.async_call(
            DOMAIN,
            SERVICE_SET_INTERNAL_SCHEDULE,
            {ATTR_DEVICE_ID: device_id, "disabled": True},
            blocking=True,
        )
    assert exc.value.translation_placeholders["confirmed_count"] == "0"
    node.set_schedule_enabled.assert_not_called()


async def test_schedule_action_requires_admin(
    hass: HomeAssistant, hass_read_only_user, add_device: AddDevice
) -> None:
    """Protect device configuration from non-admin callers."""
    device_id, _, _, node = add_device("1111111111111111")
    with pytest.raises(Unauthorized):
        await hass.services.async_call(
            DOMAIN,
            SERVICE_SET_INTERNAL_SCHEDULE,
            {ATTR_DEVICE_ID: device_id, "disabled": True},
            blocking=True,
            context=Context(user_id=hass_read_only_user.id),
        )
    node.set_schedule_enabled.assert_not_called()


@pytest.mark.parametrize(
    ("language", "name"),
    [("en", "Disable internal schedule"), ("nl", "Intern schakelschema uitschakelen")],
)
async def test_schedule_action_metadata(
    hass: HomeAssistant, language: str, name: str
) -> None:
    """Expose a translated action with a multi-device picker and a boolean."""
    assert await async_setup(hass, {})
    descriptions = await async_get_all_descriptions(hass)
    fields = descriptions[DOMAIN][SERVICE_SET_INTERNAL_SCHEDULE]["fields"]
    selector = fields[ATTR_DEVICE_ID]["selector"]["device"]
    assert selector["multiple"]
    assert {item["integration"] for item in selector["filter"]} == {DOMAIN}
    assert {item["model"] for item in selector["filter"]} == {
        "Circle",
        "Circle +",
        "Stealth",
        "Stealth +",
        "Stealth M+",
    }
    assert fields["disabled"]["required"]
    assert "boolean" in fields["disabled"]["selector"]
    translations = await async_get_translations(hass, language, "services", {DOMAIN})
    assert (
        translations[
            f"component.{DOMAIN}.services.{SERVICE_SET_INTERNAL_SCHEDULE}.name"
        ]
        == name
    )
