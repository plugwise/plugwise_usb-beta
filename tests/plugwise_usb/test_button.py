"""Test the internal schedule configuration buttons."""

from datetime import UTC, datetime, timedelta
from importlib.util import find_spec
from unittest.mock import AsyncMock, Mock

from plugwise_usb.api import NodeEvent, NodeFeature, NodeInfo, NodeType, RelayState
from plugwise_usb.exceptions import NodeError, NodeTimeout
import pytest

from homeassistant.components.plugwise_usb import button, switch
from homeassistant.components.plugwise_usb.const import (
    DOMAIN,
    NODES,
    STICK,
    UNSUB_NODE_LOADED,
)
from homeassistant.components.plugwise_usb.coordinator import (
    PlugwiseUSBConfigEntry,
    PlugwiseUSBDataUpdateCoordinator,
)
from homeassistant.config_entries import ConfigEntryState
from homeassistant.const import ATTR_ENTITY_ID, EntityCategory, Platform
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import device_registry as dr, entity_registry as er
from homeassistant.helpers.icon import async_get_icons
from homeassistant.helpers.translation import async_get_translations

if find_spec("pytest_homeassistant") is None:
    from pytest_homeassistant_custom_component.common import MockConfigEntry
else:
    from pytest_homeassistant.common import MockConfigEntry

ENABLE_KEY = "enable_internal_schedule"
DISABLE_KEY = "disable_internal_schedule"
SCHEDULE_KEYS = {ENABLE_KEY, DISABLE_KEY}
SCHEDULE_CONTROL = getattr(NodeFeature, "SCHEDULE_CONTROL", None)
requires_schedule_api = pytest.mark.skipif(
    SCHEDULE_CONTROL is None,
    reason="Install the schedule-control library to test the buttons",
)


@pytest.fixture
def node() -> Mock:
    """Return a loaded Plugwise node with an observed relay state."""
    node = Mock()
    node.node_info = NodeInfo(mac="1111111111111111", name="Test Circle")
    node.mac = node.node_info.mac
    node.name = node.node_info.name
    node.features = (NodeFeature.CIRCLE, NodeFeature.RELAY)
    node.relay_state = RelayState(
        state=True, timestamp=datetime(2026, 1, 1, tzinfo=UTC)
    )
    node.available = True
    node.is_loaded = True
    node.set_schedule_enabled = AsyncMock(side_effect=lambda enabled: enabled)
    node.get_state = AsyncMock()
    return node


@pytest.fixture
def coordinator(
    hass: HomeAssistant, mock_config_entry: PlugwiseUSBConfigEntry, node: Mock
) -> PlugwiseUSBDataUpdateCoordinator:
    """Use the integration's coordinator with a mock node and USB stick."""
    stick = Mock(nodes={node.mac: node})
    mock_config_entry.runtime_data = {STICK: stick}
    coordinator = PlugwiseUSBDataUpdateCoordinator(hass, mock_config_entry, node)
    mock_config_entry.runtime_data[NODES] = {node.mac: coordinator}
    return coordinator


async def setup_buttons(
    coordinator: PlugwiseUSBDataUpdateCoordinator,
) -> dict[str, button.PlugwiseUSBButtonEntity]:
    """Collect entities created by the actual button platform."""
    add_entities = Mock()
    await button.async_setup_entry(
        coordinator.hass, coordinator.config_entry, add_entities
    )
    return {
        entity.entity_description.key: entity
        for entities in add_entities.call_args_list
        for entity in entities.args[0]
    }


async def test_no_schedule_capability(
    coordinator: PlugwiseUSBDataUpdateCoordinator, node: Mock
) -> None:
    """Keep the original buttons for a node without the feature."""
    assert set(await setup_buttons(coordinator)) == {"energy_reset", "ping_node"}
    node.set_schedule_enabled.assert_not_called()


@requires_schedule_api
@pytest.mark.parametrize("node_type", [NodeType.CIRCLE, NodeType.CIRCLE_PLUS])
async def test_schedule_button_discovery(
    coordinator: PlugwiseUSBDataUpdateCoordinator, node: Mock, node_type: NodeType
) -> None:
    """Advertise both default-enabled configuration buttons on supported nodes."""
    if node_type is NodeType.CIRCLE_PLUS:
        node.features += (NodeFeature.CIRCLEPLUS,)
    node.node_info.node_type = node_type
    node.features += (SCHEDULE_CONTROL,)

    entities = await setup_buttons(coordinator)

    for key in SCHEDULE_KEYS:
        entity = entities[key]
        assert entity.entity_category is EntityCategory.CONFIG
        assert entity.entity_registry_enabled_default
        assert entity.translation_key == key
        assert entity.unique_id == f"{node.mac}-{key}"
    assert {"energy_reset", "ping_node"} <= entities.keys()
    assert ("enable_auto_join" in entities) == (node_type is NodeType.CIRCLE_PLUS)
    node.set_schedule_enabled.assert_not_called()


@requires_schedule_api
@pytest.mark.parametrize(("key", "enabled"), [(ENABLE_KEY, True), (DISABLE_KEY, False)])
async def test_schedule_button_press(
    coordinator: PlugwiseUSBDataUpdateCoordinator, node: Mock, key: str, enabled: bool
) -> None:
    """Send exactly one action; False is a valid result for disable."""
    node.features += (SCHEDULE_CONTROL,)
    entity = (await setup_buttons(coordinator))[key]
    coordinator.async_set_updated_data({NodeFeature.RELAY: node.relay_state})
    before = coordinator.data

    await entity.async_press()

    node.set_schedule_enabled.assert_awaited_once_with(enabled)
    node.get_state.assert_not_called()
    assert coordinator.data is before


@requires_schedule_api
@pytest.mark.parametrize(
    "failure", [NodeTimeout("Timed out"), NodeError("Unexpected ACK")]
)
async def test_schedule_press_failure(
    coordinator: PlugwiseUSBDataUpdateCoordinator, node: Mock, failure: Exception
) -> None:
    """Surface timeouts and protocol failures without an HA retry."""
    node.features += (SCHEDULE_CONTROL,)
    node.set_schedule_enabled.side_effect = failure
    entity = (await setup_buttons(coordinator))[ENABLE_KEY]

    with pytest.raises(HomeAssistantError, match=str(failure)) as exc:
        await entity.async_press()

    assert exc.value.__cause__ is failure
    node.set_schedule_enabled.assert_awaited_once_with(True)
    node.get_state.assert_not_called()
    assert coordinator.data is None


@requires_schedule_api
async def test_schedule_button_availability(
    coordinator: PlugwiseUSBDataUpdateCoordinator, node: Mock
) -> None:
    """Reflect both node and coordinator availability."""
    node.features += (SCHEDULE_CONTROL,)
    entity = (await setup_buttons(coordinator))[ENABLE_KEY]
    assert entity.available

    node.available = False
    assert not entity.available

    node.available = True
    coordinator.last_update_success = False
    assert not entity.available


@requires_schedule_api
async def test_fresh_relay_observation(
    coordinator: PlugwiseUSBDataUpdateCoordinator, node: Mock
) -> None:
    """Notify the existing relay entity without requesting another poll."""
    node.features += (SCHEDULE_CONTROL,)
    entity = (await setup_buttons(coordinator))[ENABLE_KEY]
    relay_switch = switch.PlugwiseUSBSwitchEntity(coordinator, switch.SWITCH_TYPES[0])
    relay_switch.async_write_ha_state = Mock()
    remove_listener = coordinator.async_add_listener(
        relay_switch._handle_coordinator_update
    )
    other_data = object()
    coordinator.async_set_updated_data(
        {NodeFeature.RELAY: node.relay_state, NodeFeature.POWER: other_data}
    )
    assert relay_switch.is_on is True

    async def command(enabled: bool) -> bool:
        node.relay_state = RelayState(
            state=False, timestamp=node.relay_state.timestamp + timedelta(seconds=1)
        )
        return enabled

    node.set_schedule_enabled.side_effect = command
    try:
        await entity.async_press()
        assert relay_switch.is_on is False
        assert coordinator.data[NodeFeature.POWER] is other_data
        assert coordinator.data[NodeFeature.RELAY] is node.relay_state
        node.get_state.assert_not_called()
    finally:
        remove_listener()


@requires_schedule_api
async def test_schedule_button_registry_and_service(
    hass: HomeAssistant,
    mock_config_entry: MockConfigEntry,
    coordinator: PlugwiseUSBDataUpdateCoordinator,
    node: Mock,
) -> None:
    """Register on the existing device and run the real HA button action."""
    node.features += (SCHEDULE_CONTROL,)
    coordinator.api_stick.mac_stick = "2222222222222222"
    mock_config_entry.add_to_hass(hass)
    mock_config_entry.mock_state(hass, ConfigEntryState.LOADED)
    devices = dr.async_get(hass)
    devices.async_get_or_create(
        config_entry_id=mock_config_entry.entry_id,
        identifiers={(DOMAIN, coordinator.api_stick.mac_stick)},
    )
    existing_device = devices.async_get_or_create(
        config_entry_id=mock_config_entry.entry_id,
        identifiers={(DOMAIN, node.mac)},
    )

    await hass.config_entries.async_forward_entry_setups(
        mock_config_entry, (Platform.BUTTON, Platform.SWITCH)
    )
    await hass.async_block_till_done()

    registry = er.async_get(hass)
    for key in SCHEDULE_KEYS:
        entity_id = registry.async_get_entity_id("button", DOMAIN, f"{node.mac}-{key}")
        assert entity_id is not None
        entry = registry.async_get(entity_id)
        assert entry is not None
        assert entry.device_id == existing_device.id
        assert entry.entity_category is EntityCategory.CONFIG
        assert entry.disabled_by is None

    relay_id = registry.async_get_entity_id("switch", DOMAIN, f"{node.mac}-relay")
    assert relay_id is not None
    disable_id = registry.async_get_entity_id(
        "button", DOMAIN, f"{node.mac}-{DISABLE_KEY}"
    )
    node.set_schedule_enabled.assert_not_called()
    await hass.services.async_call(
        "button", "press", {ATTR_ENTITY_ID: disable_id}, blocking=True
    )
    node.set_schedule_enabled.assert_awaited_once_with(False)

    assert await hass.config_entries.async_unload_platforms(
        mock_config_entry, (Platform.BUTTON, Platform.SWITCH)
    )
    mock_config_entry.mock_state(hass, ConfigEntryState.NOT_LOADED)


@requires_schedule_api
async def test_schedule_lifecycle(
    coordinator: PlugwiseUSBDataUpdateCoordinator, node: Mock
) -> None:
    """Setup, late discovery, reconnect-style availability changes and reload stay passive."""
    node.features += (SCHEDULE_CONTROL,)
    node.is_loaded = False
    add_entities = Mock()
    entry = coordinator.config_entry

    await button.async_setup_entry(coordinator.hass, entry, add_entities)
    add_entities.assert_not_called()
    listener = coordinator.api_stick.subscribe_to_node_events.call_args.args[0]
    await listener(NodeEvent.DISCOVERED, node.mac)
    add_entities.assert_not_called()

    node.is_loaded = True
    await listener(NodeEvent.LOADED, node.mac)
    assert {
        entity.entity_description.key for entity in add_entities.call_args.args[0]
    } >= SCHEDULE_KEYS

    node.available = False
    coordinator.async_set_updated_data({})
    node.available = True
    coordinator.async_set_updated_data({})
    unsubscribe = entry.runtime_data[Platform.BUTTON][UNSUB_NODE_LOADED]
    await button.async_unload_entry(coordinator.hass, entry)
    unsubscribe.assert_called_once_with()
    assert (await setup_buttons(coordinator)).keys() >= SCHEDULE_KEYS
    node.set_schedule_enabled.assert_not_called()


@pytest.mark.parametrize(
    ("language", "enable", "disable"),
    [
        ("en", "Enable internal schedule", "Disable internal schedule"),
        ("nl", "Intern schakelschema activeren", "Intern schakelschema deactiveren"),
        ("de", "Enable internal schedule", "Disable internal schedule"),
    ],
)
async def test_schedule_translations_and_icons(
    hass: HomeAssistant, language: str, enable: str, disable: str
) -> None:
    """Load translated names, fallback language and icons through Home Assistant."""
    names = await async_get_translations(hass, language, "entity", {DOMAIN})
    prefix = f"component.{DOMAIN}.entity.button"
    assert names[f"{prefix}.{ENABLE_KEY}.name"] == enable
    assert names[f"{prefix}.{DISABLE_KEY}.name"] == disable
    icons = await async_get_icons(hass, "entity", {DOMAIN})
    assert icons[DOMAIN]["button"][ENABLE_KEY]["default"] == "mdi:calendar-check"
    assert icons[DOMAIN]["button"][DISABLE_KEY]["default"] == "mdi:calendar-remove"
