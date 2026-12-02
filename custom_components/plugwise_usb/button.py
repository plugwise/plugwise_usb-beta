"""Plugwise USB Button component for HomeAssistant."""

from dataclasses import dataclass
from datetime import timedelta
import logging
from typing import override

from plugwise_usb.api import NodeEvent, NodeFeature
from plugwise_usb.exceptions import PlugwiseException

from homeassistant.components.button import ButtonEntity, ButtonEntityDescription
from homeassistant.const import EntityCategory, Platform
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from .const import NODES, STICK, UNSUB_NODE_LOADED
from .coordinator import PlugwiseUSBConfigEntry, PlugwiseUSBDataUpdateCoordinator
from .entity import PlugwiseUSBEntity, PlugwiseUSBEntityDescription

_LOGGER = logging.getLogger(__name__)
PARALLEL_UPDATES = 2
SCAN_INTERVAL = timedelta(seconds=30)


@dataclass(kw_only=True)
class PlugwiseButtonEntityDescription(
    PlugwiseUSBEntityDescription, ButtonEntityDescription
):
    """Describes Plugwise button entity."""

    async_button_fn: str = ""
    schedule_enabled: bool | None = None


BUTTON_TYPES: tuple[PlugwiseButtonEntityDescription, ...] = (
    PlugwiseButtonEntityDescription(
        key="enable_auto_join",
        translation_key="enable_auto_join",
        entity_category=EntityCategory.CONFIG,
        async_button_fn="enable_auto_join",
        node_feature=NodeFeature.CIRCLEPLUS,
    ),
    PlugwiseButtonEntityDescription(
        key="energy_reset",
        translation_key="energy_reset",
        entity_category=EntityCategory.CONFIG,
        async_button_fn="energy_reset_request",
        node_feature=NodeFeature.CIRCLE,
    ),
    PlugwiseButtonEntityDescription(
        key="ping_node",
        translation_key="ping_node",
        entity_category=EntityCategory.CONFIG,
        async_button_fn="ping_update",
        node_feature=NodeFeature.CIRCLE,
    ),
    PlugwiseButtonEntityDescription(
        key="calibrate_light",
        translation_key="calibrate_light",
        entity_category=EntityCategory.CONFIG,
        async_button_fn="scan_calibrate_light",
        node_feature=NodeFeature.MOTION_CONFIG,
    ),
)


# The released library may predate the optional schedule capability.
if (schedule_control := getattr(NodeFeature, "SCHEDULE_CONTROL", None)) is not None:
    BUTTON_TYPES += (
        PlugwiseButtonEntityDescription(
            key="enable_internal_schedule",
            translation_key="enable_internal_schedule",
            entity_category=EntityCategory.CONFIG,
            entity_registry_enabled_default=True,
            async_button_fn="set_schedule_enabled",
            node_feature=schedule_control,
            schedule_enabled=True,
        ),
        PlugwiseButtonEntityDescription(
            key="disable_internal_schedule",
            translation_key="disable_internal_schedule",
            entity_category=EntityCategory.CONFIG,
            entity_registry_enabled_default=True,
            async_button_fn="set_schedule_enabled",
            node_feature=schedule_control,
            schedule_enabled=False,
        ),
    )


async def async_setup_entry(
    _hass: HomeAssistant,
    config_entry: PlugwiseUSBConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """Set up the USB buttons from a config entry."""

    async def async_add_button(node_event: NodeEvent, mac: str) -> None:
        """Initialize DUC for button."""
        if node_event != NodeEvent.LOADED:
            return
        entities: list[PlugwiseUSBEntity] = []
        if (node_duc := config_entry.runtime_data[NODES].get(mac)) is not None:
            for entity_description in BUTTON_TYPES:
                if entity_description.node_feature not in node_duc.node.features:
                    continue
                entities.append(PlugwiseUSBButtonEntity(node_duc, entity_description))
                _LOGGER.debug(
                    "Add %s button for node %s",
                    entity_description.translation_key,
                    node_duc.node.name,
                )
        if entities:
            async_add_entities(entities)

    api_stick = config_entry.runtime_data[STICK]

    # Listen for loaded nodes
    config_entry.runtime_data[Platform.BUTTON] = {}
    config_entry.runtime_data[Platform.BUTTON][UNSUB_NODE_LOADED] = (
        api_stick.subscribe_to_node_events(
            async_add_button,
            (NodeEvent.LOADED,),
        )
    )

    # load any current nodes
    for mac, node in api_stick.nodes.items():
        if node.is_loaded:
            await async_add_button(NodeEvent.LOADED, mac)
        else:
            _LOGGER.debug("Adding button(s) for node %s failed, not loaded", mac)


async def async_unload_entry(
    _hass: HomeAssistant,
    config_entry: PlugwiseUSBConfigEntry,
) -> None:
    """Unload a config entry."""
    config_entry.runtime_data[Platform.BUTTON][UNSUB_NODE_LOADED]()


class PlugwiseUSBButtonEntity(PlugwiseUSBEntity, ButtonEntity):
    """Representation of a Plugwise USB Data Update Coordinator button."""

    def __init__(
        self,
        node_duc: PlugwiseUSBDataUpdateCoordinator,
        entity_description: PlugwiseButtonEntityDescription,
    ) -> None:
        """Initialize a button entity."""
        super().__init__(node_duc, entity_description)
        self._schedule_enabled = entity_description.schedule_enabled
        self.async_button_fn = getattr(
            node_duc.node, entity_description.async_button_fn
        )

    @override
    async def async_press(self) -> None:
        """Button was pressed."""
        if self._schedule_enabled is None:
            await self.async_button_fn()
            return

        node = self.node_duc.node
        previous_observation = node.relay_state.timestamp
        try:
            # The library validates the ACK. False is the confirmed disable value.
            await self.async_button_fn(self._schedule_enabled)
        except PlugwiseException as exc:
            raise HomeAssistantError(
                f"Unable to change the internal schedule: {exc}"
            ) from exc

        # The library already tried a fresh read. Publish it without another poll.
        relay = node.relay_state
        if relay.timestamp is not None and relay.timestamp != previous_observation:
            self.node_duc.async_set_updated_data(
                {**(self.node_duc.data or {}), NodeFeature.RELAY: relay}
            )
