"""Tests for Plugwise USB switch entities."""

from types import SimpleNamespace
from unittest.mock import MagicMock

from plugwise_usb.api import NodeFeature, RelayInitState
import pytest

from homeassistant.components.plugwise_usb.switch import (
    SWITCH_TYPES,
    PlugwiseUSBSwitchEntity,
)


@pytest.mark.parametrize(
    ("relay_init_state", "expected"),
    [
        (RelayInitState.ON, True),
        (RelayInitState.OFF, False),
        (RelayInitState.LAST_KNOWN, False),
        (None, False),
    ],
)
def test_relay_init_switch_state(
    relay_init_state: RelayInitState | None,
    expected: bool,
) -> None:
    """Map relay-init states without treating LAST_KNOWN as ON."""
    entity = object.__new__(PlugwiseUSBSwitchEntity)
    entity.entity_description = next(
        description
        for description in SWITCH_TYPES
        if description.key == "relay_init"
    )
    entity.coordinator = MagicMock()
    entity.coordinator.data = {
        NodeFeature.RELAY_INIT: SimpleNamespace(init_state=relay_init_state),
    }
    entity._node_info = SimpleNamespace(mac="0123456789ABCDEF")
    entity.async_write_ha_state = MagicMock()

    entity._handle_coordinator_update()

    assert entity.is_on is expected
