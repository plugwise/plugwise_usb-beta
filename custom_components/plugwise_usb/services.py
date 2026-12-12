"""Actions for the Plugwise USB integration."""

from typing import Final

from plugwise_usb.api import NodeFeature
from plugwise_usb.exceptions import PlugwiseException

from homeassistant.const import ATTR_DEVICE_ID
from homeassistant.core import (
    HomeAssistant,
    ServiceCall,
    ServiceResponse,
    SupportsResponse,
    callback,
)
from homeassistant.exceptions import HomeAssistantError, ServiceValidationError
from homeassistant.helpers import config_validation as cv, service
import probatio

from .const import DOMAIN, NODES
from .coordinator import PlugwiseUSBDataUpdateCoordinator

SERVICE_SET_INTERNAL_SCHEDULE: Final = "set_internal_schedule"
ATTR_DISABLED: Final = "disabled"
SET_INTERNAL_SCHEDULE_SCHEMA = probatio.Schema(
    {
        probatio.Required(ATTR_DEVICE_ID): probatio.All(
            cv.ensure_list, [cv.string], probatio.Length(min=1)
        ),
        probatio.Required(ATTR_DISABLED): cv.boolean,
    }
)


@callback
def async_setup_services(hass: HomeAssistant) -> None:
    """Register Plugwise USB actions."""

    async def async_set_internal_schedule(call: ServiceCall) -> ServiceResponse:
        """Set the stored schedule on each explicitly selected device."""
        confirmed: list[str] = []
        failures: list[str] = []
        disabled = call.data[ATTR_DISABLED]

        for device_id in dict.fromkeys(call.data[ATTR_DEVICE_ID]):
            name = device_id
            try:
                device, entry = service.async_get_device_and_config_entry(
                    hass, DOMAIN, device_id, include_child_devices=False
                )
                name = (
                    device.name_by_user
                    or device.name
                    or next(
                        (mac for domain, mac in device.identifiers if domain == DOMAIN),
                        device_id,
                    )
                )
                coordinator = _schedule_coordinator(
                    entry.runtime_data.get(NODES, {}), device.identifiers
                )
                await _async_set_schedule(coordinator, not disabled)
            except (ServiceValidationError, PlugwiseException) as exc:
                failures.append(f"{name}: {exc}")
            else:
                confirmed.append(device_id)

        if failures:
            raise HomeAssistantError(
                translation_domain=DOMAIN,
                translation_key="schedule_action_failed",
                translation_placeholders={
                    "failures": "; ".join(failures),
                    "confirmed_count": str(len(confirmed)),
                },
            )
        return {"confirmed_device_ids": confirmed} if call.return_response else None

    service.async_register_admin_service(
        hass,
        DOMAIN,
        SERVICE_SET_INTERNAL_SCHEDULE,
        async_set_internal_schedule,
        schema=SET_INTERNAL_SCHEDULE_SCHEMA,
        supports_response=SupportsResponse.OPTIONAL,
    )


async def _async_set_schedule(
    coordinator: PlugwiseUSBDataUpdateCoordinator, enabled: bool
) -> None:
    """Set one device schedule and publish any fresh relay observation."""
    node = coordinator.node
    previous_observation = node.relay_state.timestamp
    # The library validates the ACK. False is a confirmed disable.
    await node.set_schedule_enabled(enabled)
    relay = node.relay_state
    if relay.timestamp is not None and relay.timestamp != previous_observation:
        coordinator.async_set_updated_data(
            {**(coordinator.data or {}), NodeFeature.RELAY: relay}
        )


def _schedule_coordinator(
    nodes: dict[str, PlugwiseUSBDataUpdateCoordinator],
    identifiers: set[tuple[str, str]],
) -> PlugwiseUSBDataUpdateCoordinator:
    """Find the loaded Plugwise node for this device and validate its capability."""
    coordinator = next(
        (
            coordinator
            for domain, mac in identifiers
            if domain == DOMAIN
            and (coordinator := nodes.get(mac)) is not None
            and coordinator.node.is_loaded
            and NodeFeature.SCHEDULE_CONTROL in coordinator.node.features
        ),
        None,
    )
    if coordinator is None:
        raise ServiceValidationError(
            translation_domain=DOMAIN, translation_key="schedule_not_supported"
        )
    if not coordinator.node.available:
        raise ServiceValidationError(
            translation_domain=DOMAIN, translation_key="schedule_device_unavailable"
        )
    return coordinator
