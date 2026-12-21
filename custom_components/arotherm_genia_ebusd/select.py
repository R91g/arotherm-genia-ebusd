"""Select platform for Saunier Duval MiPro Sense operational modes and settings."""

from __future__ import annotations

from dataclasses import dataclass

from homeassistant.components.select import SelectEntity, SelectEntityDescription
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from .const import (
    CIRCUIT_BASS3,
    CIRCUIT_HMUX0,
    DEVICE_CLIMATE_CONTROLLER,
    DEVICE_OUTDOOR_UNIT,
    DOMAIN,
)
from .controller_profiles import get_coordinator_profile
from .coordinator import SaunierGeniaCoordinator, async_write_parameter_or_raise
from .entity import SaunierGeniaEntity


@dataclass(frozen=True, kw_only=True)
class SaunierGeniaSelectEntityDescription(SelectEntityDescription):
    """Describe a Saunier Duval eBUSd Select entity."""

    message: str
    circuit: str = CIRCUIT_BASS3
    device_key: str = DEVICE_CLIMATE_CONTROLLER
    field: str = "value"
    options_map: dict[str, str] | None = None
    read_aliases: dict[str, str] | None = None
    min_zone: int = 1


def _build_secondary_zone_selects(
    zone: int,
) -> tuple[SaunierGeniaSelectEntityDescription, ...]:
    """Generate select entity descriptions for heating zone 2 or 3."""
    return (
        SaunierGeniaSelectEntityDescription(
            key=f"z{zone}_op_mode",
            translation_key=f"z{zone}_op_mode",
            message=f"Z{zone}OpMode",
            field="value",
            options=["off", "auto", "day", "night"],
            min_zone=zone,
        ),
        SaunierGeniaSelectEntityDescription(
            key=f"z{zone}_op_mode_cooling",
            translation_key=f"z{zone}_op_mode_cooling",
            message=f"Z{zone}OpModeCooling",
            field="value",
            options=["off", "auto", "day", "night"],
            min_zone=zone,
        ),
        SaunierGeniaSelectEntityDescription(
            key=f"hc{zone}_auto_off_mode",
            translation_key=f"hc{zone}_auto_off_mode",
            message=f"Hc{zone}AutoOffMode",
            field="value",
            options=["eco", "night"],
            entity_category=EntityCategory.CONFIG,
            min_zone=zone,
        ),
        SaunierGeniaSelectEntityDescription(
            key=f"hc{zone}_room_temp_switch_on",
            translation_key=f"hc{zone}_room_temp_switch_on",
            message=f"Hc{zone}RoomTempSwitchOn",
            field="value",
            options=["off", "modulating", "thermostat"],
            entity_category=EntityCategory.CONFIG,
            min_zone=zone,
        ),
    )


SELECT_DESCRIPTIONS: tuple[SaunierGeniaSelectEntityDescription, ...] = (
    SaunierGeniaSelectEntityDescription(
        key="z1_op_mode",
        translation_key="z1_op_mode",
        message="Z1OpMode",
        field="value",
        options=["off", "auto", "day", "night"],
    ),
    SaunierGeniaSelectEntityDescription(
        key="z1_op_mode_cooling",
        translation_key="z1_op_mode_cooling",
        message="Z1OpModeCooling",
        field="value",
        options=["off", "auto", "day", "night"],
    ),
    SaunierGeniaSelectEntityDescription(
        key="hwc_op_mode",
        translation_key="hwc_op_mode",
        message="HwcOpMode",
        field="value",
        options=["off", "auto", "day", "night"],
    ),
    SaunierGeniaSelectEntityDescription(
        key="hc1_auto_off_mode",
        translation_key="hc1_auto_off_mode",
        message="Hc1AutoOffMode",
        field="value",
        options=["eco", "night"],
        entity_category=EntityCategory.CONFIG,
    ),
    SaunierGeniaSelectEntityDescription(
        key="hc1_room_temp_switch_on",
        translation_key="hc1_room_temp_switch_on",
        message="Hc1RoomTempSwitchOn",
        field="value",
        options=["off", "modulating", "thermostat"],
        entity_category=EntityCategory.CONFIG,
    ),
    SaunierGeniaSelectEntityDescription(
        key="hwc_legionella_day",
        translation_key="hwc_legionella_day",
        message="HwcLegionellaDay",
        field="day",
        options=[
            "off",
            "monday",
            "tuesday",
            "wednesday",
            "thursday",
            "friday",
            "saturday",
            "sunday",
        ],
        options_map={
            "off": "0",
            "monday": "1",
            "tuesday": "2",
            "wednesday": "3",
            "thursday": "4",
            "friday": "5",
            "saturday": "6",
            "sunday": "7",
        },
        entity_category=EntityCategory.CONFIG,
    ),
    SaunierGeniaSelectEntityDescription(
        key="hwc_operating_mode",
        translation_key="hwc_operating_mode",
        circuit=CIRCUIT_HMUX0,
        device_key=DEVICE_OUTDOOR_UNIT,
        message="HwcOperatingMode",
        field="value",
        options=["eco", "normal", "balance"],
        read_aliases={"0": "eco", "1": "normal", "2": "balance"},
        entity_category=EntityCategory.CONFIG,
    ),
    *_build_secondary_zone_selects(2),
    *_build_secondary_zone_selects(3),
)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """Set up Saunier Duval MiPro Sense Select entities."""
    coordinator: SaunierGeniaCoordinator = hass.data[DOMAIN][entry.entry_id]
    # Entity Factory: Instantiate raw eBUS enum selectors (heating/cooling circuit operation modes,
    # night setback behaviors, and room temperature modulation feedback options).
    active_zones = getattr(coordinator, "heating_circuits", 1)
    async_add_entities(
        SaunierGeniaSelect(coordinator, description)
        for description in SELECT_DESCRIPTIONS
        if description.min_zone <= active_zones
    )


class SaunierGeniaSelect(SaunierGeniaEntity, SelectEntity):
    """Representation of a Saunier Duval eBUSd Select entity."""

    entity_description: SaunierGeniaSelectEntityDescription
    _gate_availability_on_ebus = True

    def __init__(
        self,
        coordinator: SaunierGeniaCoordinator,
        description: SaunierGeniaSelectEntityDescription,
    ) -> None:
        """Initialize the select entity."""
        c = description.circuit.lower()
        m = description.message.lower()
        f = description.field.lower()
        unique_id_suffix = f"select_{c}_{m}_{f}"

        super().__init__(
            coordinator=coordinator,
            device_key=description.device_key,
            translation_key=description.translation_key or description.key,
            subscriptions=[(description.circuit, description.message)],
            unique_id_suffix=unique_id_suffix,
        )
        self.entity_description = description
        profile = get_coordinator_profile(coordinator)
        options_override = profile.select_options_override(description.key)
        if options_override is not None:
            self._attr_options = options_override

    def _effective_options(self) -> list[str]:
        """Return active options list, preferring profile-specific _attr_options."""
        attr_opts = getattr(self, "_attr_options", None)
        if attr_opts is not None:
            return list(attr_opts)
        desc_opts = self.entity_description.options
        if desc_opts is not None:
            return list(desc_opts)
        return list(getattr(self, "options", []))

    @property
    def current_option(self) -> str | None:
        """Return the currently selected option."""
        val = self.coordinator.get_str(
            self.entity_description.circuit,
            self.entity_description.message,
            self.entity_description.field,
        )
        if val is None:
            return None
        val_lower = val.lower()
        options = self._effective_options()
        if options and val_lower in options:
            return val_lower
        if (
            self.entity_description.read_aliases
            and val_lower in self.entity_description.read_aliases
        ):
            mapped = self.entity_description.read_aliases[val_lower]
            if not options or mapped in options:
                return mapped
        if self.entity_description.options_map:
            rev_map = {
                str(v).lower(): k
                for k, v in self.entity_description.options_map.items()
            }
            if val_lower in rev_map:
                return rev_map[val_lower]
        return None

    async def async_select_option(self, option: str) -> None:
        """Write the selected option to eBUSd."""
        options = self._effective_options()
        if options and option not in options:
            raise HomeAssistantError(
                f"Option '{option}' is not supported for {self.entity_description.key} on this controller."
            )
        write_val = option
        if (
            self.entity_description.options_map
            and option in self.entity_description.options_map
        ):
            write_val = self.entity_description.options_map[option]
        await async_write_parameter_or_raise(
            self.coordinator,
            self.entity_description.circuit,
            self.entity_description.message,
            write_val,
        )
