"""Tests for the Plugwise USB integration setup."""

from unittest.mock import AsyncMock, MagicMock, patch

from plugwise_usb.api import NodeEvent
from plugwise_usb.exceptions import NodeError, StickError
import pytest

from homeassistant.components.device_tracker import ATTR_MAC
from homeassistant.components.plugwise_usb import (
    UNSUBSCRIBE_DISCOVERY,
    async_migrate_entity_entry,
    async_remove_config_entry_device,
    async_setup,
    async_setup_entry,
    async_unload_entry,
)
from homeassistant.components.plugwise_usb.const import (
    DOMAIN,
    NODES,
    PLUGWISE_USB_PLATFORMS,
    SERVICE_DISABLE_PRODUCTION,
    SERVICE_ENABLE_PRODUCTION,
    STICK,
)
from homeassistant.exceptions import ConfigEntryNotReady, HomeAssistantError
from homeassistant.helpers import device_registry as dr, entity_registry as er


async def test_async_setup_registers_services(hass) -> None:
    """Set up integration-level services."""
    with patch(
        "homeassistant.components.plugwise_usb.async_setup_services"
    ) as setup_services:
        assert await async_setup(hass, {})

    setup_services.assert_called_once_with(hass)


async def test_async_setup_entry_stick_error(
    hass, mock_config_entry
) -> None:
    """Translate stick connection errors to ConfigEntryNotReady."""
    mock_config_entry.runtime_data = {}
    stick = MagicMock()
    stick.connect = AsyncMock(side_effect=StickError("connect failed"))
    stick.initialize = AsyncMock()

    with (
        patch(
            "homeassistant.components.plugwise_usb.er.async_migrate_entries",
            AsyncMock(),
        ),
        patch("homeassistant.components.plugwise_usb.Stick", return_value=stick),
        pytest.raises(ConfigEntryNotReady, match="Failed to open connection"),
    ):
        await async_setup_entry(hass, mock_config_entry)

    stick.initialize.assert_not_awaited()


async def test_async_setup_entry_initialization_error(
    hass, mock_config_entry
) -> None:
    """Translate stick initialization errors to ConfigEntryNotReady."""
    stick = MagicMock()
    stick.connect = AsyncMock()
    stick.initialize = AsyncMock(side_effect=StickError("initialize failed"))

    with (
        patch(
            "homeassistant.components.plugwise_usb.er.async_migrate_entries",
            AsyncMock(),
        ),
        patch("homeassistant.components.plugwise_usb.Stick", return_value=stick),
        pytest.raises(ConfigEntryNotReady, match="Failed to open connection"),
    ):
        await async_setup_entry(hass, mock_config_entry)


async def test_async_setup_entry_registers_stick_and_services(
    hass, mock_config_entry
) -> None:
    """Set up stick runtime data, device registry entry, and production services."""
    mock_config_entry.add_to_hass(hass)
    stick = MagicMock()
    stick.connect = AsyncMock()
    stick.initialize = AsyncMock()
    stick.disconnect = AsyncMock()
    stick.mac_stick = "0123456789ABCDEF"
    stick.mac_coordinator = "0123456789ABCDEF"
    stick.hardware = "1.0"
    stick.name = "Plugwise Stick"
    stick.firmware = "2.0"
    stick.network_state = False
    stick.set_energy_intervals = AsyncMock(return_value=True)

    with (
        patch(
            "homeassistant.components.plugwise_usb.er.async_migrate_entries",
            AsyncMock(),
        ),
        patch("homeassistant.components.plugwise_usb.Stick", return_value=stick),
    ):
        await async_setup_entry(hass, mock_config_entry)

    assert mock_config_entry.runtime_data[STICK] is stick
    assert mock_config_entry.runtime_data[NODES] == {}
    assert str(stick.cache_folder).endswith(
        f"plugwisecache-{mock_config_entry.entry_id}"
    )
    stick.connect.assert_awaited_once()
    stick.initialize.assert_awaited_once_with(create_root_cache_folder=True)

    registry = dr.async_get(hass)
    device = registry.async_get_device_by_identifier(
        (DOMAIN, str(stick.mac_stick)), mock_config_entry.entry_id
    )
    assert device is not None
    assert device.manufacturer == "Plugwise"
    assert device.model == "Stick"

    result = await hass.services.async_call(
        DOMAIN,
        SERVICE_ENABLE_PRODUCTION,
        {ATTR_MAC: "0123456789ABCDEF"},
        blocking=True,
    )
    assert result is None
    stick.set_energy_intervals.assert_awaited_once_with(
        "0123456789ABCDEF", 60, 60
    )


async def test_unload_after_offline_setup(hass, mock_config_entry) -> None:
    """Do not unload platforms that were never set up."""
    mock_config_entry.add_to_hass(hass)
    stick = MagicMock()
    stick.connect = AsyncMock()
    stick.initialize = AsyncMock()
    stick.disconnect = AsyncMock()
    stick.mac_stick = "0123456789ABCDEF"
    stick.hardware = "1.0"
    stick.name = "Plugwise Stick"
    stick.firmware = "2.0"
    stick.network_state = False

    with (
        patch(
            "homeassistant.components.plugwise_usb.er.async_migrate_entries",
            AsyncMock(),
        ),
        patch("homeassistant.components.plugwise_usb.Stick", return_value=stick),
    ):
        await async_setup_entry(hass, mock_config_entry)

    # Pairing brings the network online before the entry is reloaded
    stick.network_state = True
    with patch.object(
        hass.config_entries,
        "async_unload_platforms_or_raise",
        AsyncMock(),
    ) as unload_platforms:
        await async_unload_entry(hass, mock_config_entry)

    stick.disconnect.assert_awaited_once()
    unload_platforms.assert_not_awaited()


async def test_production_service_errors(hass, mock_config_entry) -> None:
    """Translate node and stick production service errors."""
    mock_config_entry.add_to_hass(hass)
    stick = MagicMock()
    stick.connect = AsyncMock()
    stick.initialize = AsyncMock()
    stick.mac_stick = "0123456789ABCDEF"
    stick.hardware = "1.0"
    stick.name = "Plugwise Stick"
    stick.firmware = "2.0"
    stick.network_state = False
    stick.set_energy_intervals = AsyncMock(
        side_effect=[NodeError("node failed"), StickError("stick failed")]
    )

    with (
        patch(
            "homeassistant.components.plugwise_usb.er.async_migrate_entries",
            AsyncMock(),
        ),
        patch("homeassistant.components.plugwise_usb.Stick", return_value=stick),
    ):
        await async_setup_entry(hass, mock_config_entry)

    for service in (SERVICE_ENABLE_PRODUCTION, SERVICE_DISABLE_PRODUCTION):
        with pytest.raises(HomeAssistantError, match="production logs failed"):
            await hass.services.async_call(
                DOMAIN,
                service,
                {ATTR_MAC: "0123456789ABCDEF"},
                blocking=True,
            )


async def test_async_setup_entry_discovers_nodes(
    hass, mock_config_entry
) -> None:
    """Subscribe to discovery, discover nodes, and forward platforms."""
    mock_config_entry.add_to_hass(hass)
    node = MagicMock()
    node.node_info = MagicMock()
    node.load = AsyncMock()
    stick = MagicMock()
    stick.connect = AsyncMock()
    stick.initialize = AsyncMock()
    stick.mac_stick = "0123456789ABCDEF"
    stick.hardware = "1.0"
    stick.name = "Plugwise Stick"
    stick.firmware = "2.0"
    stick.network_state = True
    stick.nodes = {"0123456789ABCDEF": node}
    unsubscribe = MagicMock()
    stick.subscribe_to_node_events = MagicMock(return_value=unsubscribe)
    stick.discover_coordinator = AsyncMock()
    stick.discover_nodes = AsyncMock()
    coordinator = MagicMock()

    async def forward_platforms(_config_entry, _platforms) -> None:
        """Verify node discovery has not started yet."""
        stick.discover_nodes.assert_not_called()

    with (
        patch(
            "homeassistant.components.plugwise_usb.er.async_migrate_entries",
            AsyncMock(),
        ),
        patch("homeassistant.components.plugwise_usb.Stick", return_value=stick),
        patch(
            "homeassistant.components.plugwise_usb.PlugwiseUSBDataUpdateCoordinator",
            return_value=coordinator,
        ) as coordinator_class,
        patch.object(
            hass.config_entries,
            "async_forward_entry_setups",
            AsyncMock(side_effect=forward_platforms),
        ) as forward,
    ):
        await async_setup_entry(hass, mock_config_entry)

        callback = stick.subscribe_to_node_events.call_args.args[0]
        await callback(NodeEvent.DISCOVERED, "0123456789ABCDEF")

    assert mock_config_entry.runtime_data[UNSUBSCRIBE_DISCOVERY] is unsubscribe
    assert (
        mock_config_entry.runtime_data[NODES]["0123456789ABCDEF"]
        is coordinator
    )
    coordinator_class.assert_called_once_with(
        hass, mock_config_entry, node
    )
    node.load.assert_awaited_once()
    stick.discover_coordinator.assert_awaited_once_with(load=False)
    forward.assert_awaited_once_with(
        mock_config_entry, PLUGWISE_USB_PLATFORMS
    )
    stick.discover_nodes.assert_called_once_with(load=True)


async def test_async_setup_entry_discovery_failure(
    hass, mock_config_entry
) -> None:
    """Disconnect and report failure when no coordinator is found."""
    mock_config_entry.add_to_hass(hass)
    stick = MagicMock()
    stick.connect = AsyncMock()
    stick.initialize = AsyncMock()
    stick.mac_stick = "0123456789ABCDEF"
    stick.hardware = "1.0"
    stick.name = "Plugwise Stick"
    stick.firmware = "2.0"
    stick.network_state = True
    stick.subscribe_to_node_events = MagicMock(return_value=MagicMock())
    stick.discover_coordinator = AsyncMock(side_effect=StickError("missing"))
    stick.disconnect = AsyncMock()

    with (
        patch(
            "homeassistant.components.plugwise_usb.er.async_migrate_entries",
            AsyncMock(),
        ),
        patch("homeassistant.components.plugwise_usb.Stick", return_value=stick),
        pytest.raises(ConfigEntryNotReady, match="No connected Plus-device"),
    ):
        await async_setup_entry(hass, mock_config_entry)

    stick.disconnect.assert_awaited_once()


async def test_async_unload_entry(hass, mock_config_entry) -> None:
    """Unsubscribe discovery and node features, disconnect, and unload platforms."""
    unsubscribe = MagicMock()
    coordinator = MagicMock()
    coordinator.unsubscribe_all_nodefeatures = AsyncMock()
    stick = MagicMock()
    stick.disconnect = AsyncMock()
    mock_config_entry.runtime_data = {
        UNSUBSCRIBE_DISCOVERY: unsubscribe,
        NODES: {"node": coordinator},
        STICK: stick,
    }

    with patch.object(
        hass.config_entries,
        "async_unload_platforms_or_raise",
        AsyncMock(),
    ) as unload_platforms:
        await async_unload_entry(hass, mock_config_entry)

    unsubscribe.assert_called_once()
    coordinator.unsubscribe_all_nodefeatures.assert_awaited_once()
    stick.disconnect.assert_awaited_once()
    unload_platforms.assert_awaited_once_with(
        mock_config_entry, PLUGWISE_USB_PLATFORMS
    )


async def test_async_unload_entry_without_runtime_data(
    hass, mock_config_entry
) -> None:
    """Unload platforms even if runtime data is unavailable."""
    mock_config_entry.runtime_data = None
    with patch.object(
        hass.config_entries,
        "async_unload_platforms_or_raise",
        AsyncMock(),
    ) as unload_platforms:
        await async_unload_entry(hass, mock_config_entry)

    unload_platforms.assert_awaited_once_with(
        mock_config_entry, PLUGWISE_USB_PLATFORMS
    )


async def test_async_remove_config_entry_device(
    hass, mock_config_entry
) -> None:
    """Allow removal of a node but not the stick or coordinator."""
    stick = MagicMock()
    stick.mac_stick = "0123456789ABCDEF"
    stick.mac_coordinator = "FEDCBA9876543210"
    stick.unregister_node = AsyncMock()
    mock_config_entry.runtime_data = {STICK: stick}
    node_device = MagicMock()
    node_device.identifiers = {(DOMAIN, "1111111111111111")}

    assert await async_remove_config_entry_device(
        hass, mock_config_entry, node_device
    )
    stick.unregister_node.assert_awaited_once_with("1111111111111111")


async def test_async_remove_config_entry_protected_devices(
    hass, mock_config_entry
) -> None:
    """Do not remove the stick or network coordinator."""
    stick = MagicMock()
    stick.mac_stick = "0123456789ABCDEF"
    stick.mac_coordinator = "FEDCBA9876543210"
    stick.unregister_node = AsyncMock()
    mock_config_entry.runtime_data = {STICK: stick}

    for mac in ("0123456789ABCDEF", "FEDCBA9876543210"):
        device = MagicMock()
        device.identifiers = {(DOMAIN, mac)}
        assert not await async_remove_config_entry_device(
            hass, mock_config_entry, device
        )

    stick.unregister_node.assert_not_awaited()


async def test_async_remove_config_entry_node_error(
    hass, mock_config_entry
) -> None:
    """Keep node removal permitted after an unregister failure."""
    stick = MagicMock()
    stick.mac_stick = "0123456789ABCDEF"
    stick.mac_coordinator = "FEDCBA9876543210"
    stick.unregister_node = AsyncMock(side_effect=NodeError("failed"))
    mock_config_entry.runtime_data = {STICK: stick}
    device = MagicMock()
    device.identifiers = {(DOMAIN, "1111111111111111")}

    assert await async_remove_config_entry_device(hass, mock_config_entry, device)


@pytest.mark.parametrize(
    ("old", "new"),
    [
        ("power_1s", "last_second"),
        ("power_8s", "last_8_seconds"),
        ("energy_consumption_today", "day_consumption"),
        ("ping", "rtt"),
        ("RSSI_in", "rssi_in"),
        ("RSSI_out", "rssi_out"),
        ("relay_state", "relay"),
    ],
)
def test_async_migrate_entity_entry(old, new) -> None:
    """Migrate legacy entity unique ID suffixes."""
    entry = MagicMock(spec=er.RegistryEntry)
    entry.unique_id = f"node_{old}"

    assert async_migrate_entity_entry(MagicMock(), entry) == {
        "new_unique_id": f"node_{new}"
    }


def test_async_migrate_entity_entry_unchanged() -> None:
    """Leave current entity unique IDs unchanged."""
    entry = MagicMock(spec=er.RegistryEntry)
    entry.unique_id = "node_current"

    assert async_migrate_entity_entry(MagicMock(), entry) is None
