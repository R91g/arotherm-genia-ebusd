"""Weekly time program read/write service handlers and protocol backends (b5 55 & b5 24).

Implements ``read_time_program`` and ``write_time_program`` response services
following the shared contract used by Home Assistant schedule cards such as
``citoki/ebusd-time-program`` (``source: arotherm_genia_ebusd``), plus
polymorphic schedule backends (``B555ScheduleBackend`` for VRC 720 / MiPro Sense
and ``B524ScheduleBackend`` for VRC 700 / MiPro).
"""

from __future__ import annotations

import asyncio
import contextlib
import logging
import math
import re
from abc import ABC, abstractmethod
from collections.abc import Mapping
from dataclasses import dataclass
from time import monotonic as _monotonic_time
from typing import Any

try:
    import probatio as vol  # type: ignore[import-not-found]  # Home Assistant >= 2026.12
except ImportError:
    import voluptuous as vol
from homeassistant.core import HomeAssistant, ServiceResponse, callback
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import config_validation as cv

from .const import (
    CIRCUIT_BASS3,
    CIRCUIT_GLOBAL,
    DAY_SHORT_KEYS,
    DEFAULT_MAX_TIMER_SLOTS,
    DOMAIN,
    MAX_SLOTS_BY_TIMER_PREFIX,
    TEN_MINUTE_STEP_CONTROLLER_CIRCUITS,
    WEEKDAYS_LIST,
)
from .controller_profiles import ControllerProfile, get_coordinator_profile
from .coordinator import SaunierGeniaCoordinator

_LOGGER = logging.getLogger(__name__)

MAX_SLOTS_PER_DAY = DEFAULT_MAX_TIMER_SLOTS
B524_MAX_SLOTS_PER_DAY = 3
B524_MINUTE_STEP = 10
B524_EMPTY_TOKEN = "-:-"
WRITE_PACING_SECONDS = 0.6
READBACK_SETTLE_SECONDS = 0.5
READBACK_STEP_DELAY_SECONDS = 0.3
BUS_READ_TIMEOUT_SECONDS = 4.0
TEMP_MATCH_TOLERANCE_C = 0.15

_HHMM_RE = re.compile(r"^(([01]?\d|2[0-3]):([0-5]\d)|24:00)$")
_DAY_LOWER_TO_CANONICAL: dict[str, str] = {day.lower(): day for day in WEEKDAYS_LIST}

# Maps canonical HA schedule program names to their 15.700.csv (b5 24) wire message prefixes.
B524_WIRE_PREFIX_BY_PROGRAM: Mapping[str, str] = {
    "Z1Timer": "Z1Timer",
    "Z2Timer": "Z2Timer",
    "Z3Timer": "Z3Timer",
    "HwcTimer": "HwcTimer",
    "CoolingTimer": "Z1CoolingTimer",
    "Z2CoolingTimer": "Z2CoolingTimer",
    "Z3CoolingTimer": "Z3CoolingTimer",
    "CirculationTimer": "CcTimer",
    "SilentTimer": "NoiseReductionTimer",
}


@dataclass(frozen=True, kw_only=True)
class TimeProgramSpec:
    """Metadata describing a supported b5 55 weekly time program."""

    program: str
    circuit_type: str
    has_temperature: bool
    max_slots: int = DEFAULT_MAX_TIMER_SLOTS
    optional_temperature: bool = False
    shared_temperature: bool = False
    temp_field: str | None = None
    min_temp: float | None = None
    max_temp: float | None = None
    default_temp: float = 20.0
    aliases: tuple[str, ...] = ()
    min_zone: int = 1
    enabled_register: str | None = None


TIME_PROGRAM_SPECS: tuple[TimeProgramSpec, ...] = (
    TimeProgramSpec(
        program="Z1Timer",
        circuit_type="heating",
        has_temperature=True,
        max_slots=MAX_SLOTS_BY_TIMER_PREFIX["Z1Timer"],
        temp_field="temp",
        min_temp=5.0,
        max_temp=30.0,
        default_temp=20.0,
        aliases=("z1", "heating"),
    ),
    TimeProgramSpec(
        program="HwcTimer",
        circuit_type="dhw",
        # HwcTimer shares a single global DHW setpoint (HwcTempDesired) across all slots
        # and days. When a write omits `temperature`, we send '-' (0xFFFF) so the
        # controller updates the time windows without mutating HwcTempDesired.
        has_temperature=True,
        max_slots=MAX_SLOTS_BY_TIMER_PREFIX["HwcTimer"],
        optional_temperature=True,
        shared_temperature=True,
        temp_field="temp",
        min_temp=35.0,
        max_temp=70.0,
        default_temp=50.0,
        aliases=("hwc", "dhw"),
    ),
    TimeProgramSpec(
        program="CoolingTimer",
        circuit_type="cooling",
        has_temperature=True,
        max_slots=MAX_SLOTS_BY_TIMER_PREFIX["CoolingTimer"],
        temp_field="cooling_temp",
        min_temp=15.0,
        max_temp=30.0,
        default_temp=22.0,
        aliases=("cooling", "z1coolingtimer", "z1_cooling"),
        enabled_register="Hc1CoolingEnabled",
    ),
    TimeProgramSpec(
        program="CirculationTimer",
        circuit_type="circulation",
        has_temperature=False,
        max_slots=MAX_SLOTS_BY_TIMER_PREFIX["CirculationTimer"],
        aliases=("cc", "circulation", "cctimer"),
    ),
    TimeProgramSpec(
        program="SilentTimer",
        circuit_type="silent",
        has_temperature=False,
        max_slots=MAX_SLOTS_BY_TIMER_PREFIX["SilentTimer"],
        aliases=("silent", "noisereductiontimer", "noise_reduction"),
    ),
    TimeProgramSpec(
        program="Z2Timer",
        circuit_type="heating_z2",
        has_temperature=True,
        max_slots=MAX_SLOTS_BY_TIMER_PREFIX["Z2Timer"],
        temp_field="temp",
        min_temp=5.0,
        max_temp=30.0,
        default_temp=20.0,
        aliases=("z2", "heating_z2", "zone2"),
        min_zone=2,
    ),
    TimeProgramSpec(
        program="Z2CoolingTimer",
        circuit_type="cooling_z2",
        has_temperature=True,
        max_slots=MAX_SLOTS_BY_TIMER_PREFIX["Z2CoolingTimer"],
        temp_field="cooling_temp",
        min_temp=15.0,
        max_temp=30.0,
        default_temp=22.0,
        aliases=("z2_cooling", "cooling_z2"),
        min_zone=2,
        enabled_register="Hc2CoolingEnabled",
    ),
    TimeProgramSpec(
        program="Z3Timer",
        circuit_type="heating_z3",
        has_temperature=True,
        max_slots=MAX_SLOTS_BY_TIMER_PREFIX["Z3Timer"],
        temp_field="temp",
        min_temp=5.0,
        max_temp=30.0,
        default_temp=20.0,
        aliases=("z3", "heating_z3", "zone3"),
        min_zone=3,
    ),
    TimeProgramSpec(
        program="Z3CoolingTimer",
        circuit_type="cooling_z3",
        has_temperature=True,
        max_slots=MAX_SLOTS_BY_TIMER_PREFIX["Z3CoolingTimer"],
        temp_field="cooling_temp",
        min_temp=15.0,
        max_temp=30.0,
        default_temp=22.0,
        aliases=("z3_cooling", "cooling_z3"),
        min_zone=3,
        enabled_register="Hc3CoolingEnabled",
    ),
)

_PROGRAM_LOOKUP: dict[str, TimeProgramSpec] = {}
for _spec in TIME_PROGRAM_SPECS:
    _PROGRAM_LOOKUP[_spec.program.lower()] = _spec
    for _alias in _spec.aliases:
        _PROGRAM_LOOKUP[_alias.lower()] = _spec


@dataclass(frozen=True, kw_only=True)
class ParsedTimeSlot:
    """Validated 10-minute-grid time slot ready for b5 55 encoding."""

    from_hour: int
    from_min: int
    to_hour: int
    to_min: int
    temperature: float | None = None

    @property
    def start_minutes(self) -> int:
        """Start time in minutes since 00:00."""
        return self.from_hour * 60 + self.from_min

    @property
    def end_minutes(self) -> int:
        """End time in minutes since 00:00 (up to 1440)."""
        return self.to_hour * 60 + self.to_min

    @property
    def start_str(self) -> str:
        """Format start time as HH:MM."""
        return f"{self.from_hour:02d}:{self.from_min:02d}"

    @property
    def end_str(self) -> str:
        """Format end time as HH:MM (24:00 for end-of-day midnight)."""
        if self.end_minutes == 1440:
            return "24:00"
        return f"{self.to_hour:02d}:{self.to_min:02d}"

    def to_response_dict(self, *, include_temperature: bool) -> dict[str, Any]:
        """Serialize slot into the service response format."""
        result: dict[str, Any] = {"start": self.start_str, "end": self.end_str}
        if include_temperature and self.temperature is not None:
            result["temperature"] = round(self.temperature, 1)
        return result


def _validate_finite_float(value: Any) -> float:
    """Coerce numeric value to float and reject NaN/Inf."""
    val = float(value)
    if not math.isfinite(val):
        raise vol.Invalid("Value must be a finite number.")
    return val


TIME_PROGRAM_SLOT_SCHEMA = vol.Schema(
    {
        vol.Required("start"): cv.string,
        vol.Required("end"): cv.string,
        vol.Optional("temperature"): vol.Any(None, _validate_finite_float),
    }
)

READ_TIME_PROGRAM_SCHEMA = vol.Schema(
    {
        vol.Required("program"): cv.string,
        vol.Optional("entry_id"): vol.Any(None, cv.string),
    }
)

WRITE_TIME_PROGRAM_SCHEMA = vol.Schema(
    {
        vol.Required("program"): cv.string,
        vol.Required("days"): vol.All(cv.ensure_list, [cv.string]),
        vol.Required("slots"): [TIME_PROGRAM_SLOT_SCHEMA],
        vol.Optional("entry_id"): vol.Any(None, cv.string),
    }
)


def resolve_time_program_spec(raw_program: str) -> TimeProgramSpec:
    """Resolve a program identifier or raise the standard unsupported-program error."""
    cleaned = str(raw_program).strip()
    spec = _PROGRAM_LOOKUP.get(cleaned.lower())
    if spec is None:
        raise HomeAssistantError(
            f"Program '{cleaned}' is not available on this controller."
        )
    return spec


def _resolve_coordinator(
    hass: HomeAssistant, entry_id: str | None
) -> SaunierGeniaCoordinator:
    """Select the target coordinator by entry_id or prefer an operational one."""
    coordinators: dict[str, SaunierGeniaCoordinator] = hass.data.get(DOMAIN, {})
    if not coordinators:
        raise HomeAssistantError(f"No configured instances of {DOMAIN} found.")

    if entry_id is not None and str(entry_id).strip():
        clean_id = str(entry_id).strip()
        coordinator = coordinators.get(clean_id)
        if coordinator is None:
            raise HomeAssistantError(
                f"Config entry '{clean_id}' not found for {DOMAIN}."
            )
        return coordinator

    return next(
        (c for c in coordinators.values() if c.is_ebus_operational),
        next(iter(coordinators.values())),
    )


def _get_default_program_temp(
    coordinator: SaunierGeniaCoordinator, spec: TimeProgramSpec
) -> float:
    """Return active circuit setpoint for a temperature-bearing program."""
    candidates: tuple[str, ...]
    if spec.circuit_type == "dhw":
        candidates = ("HwcTempDesired",)
    elif spec.circuit_type in ("heating", "heating_z2", "heating_z3"):
        z_prefix = (
            "Z2"
            if spec.circuit_type == "heating_z2"
            else ("Z3" if spec.circuit_type == "heating_z3" else "Z1")
        )
        candidates = (f"{z_prefix}ManualTemp",)
    elif spec.circuit_type in ("cooling", "cooling_z2", "cooling_z3"):
        z_prefix = (
            "Z2"
            if spec.circuit_type == "cooling_z2"
            else ("Z3" if spec.circuit_type == "cooling_z3" else "Z1")
        )
        candidates = (f"{z_prefix}CoolingManualTemp", f"{z_prefix}CoolingTempDesired")
    else:
        return spec.default_temp

    for msg_name in candidates:
        msg = coordinator.get_message(CIRCUIT_BASS3, msg_name) or {}
        raw = msg.get("temp", msg.get("value"))
        if raw is not None:
            try:
                val = float(raw)
                if spec.min_temp is not None:
                    val = max(spec.min_temp, val)
                if spec.max_temp is not None:
                    val = min(spec.max_temp, val)
                return round(val, 1)
            except (TypeError, ValueError):
                continue
    return spec.default_temp


def _parse_hhmm(raw_time: str, *, is_end: bool) -> tuple[int, int]:
    """Parse HH:MM (00:00 to 24:00, 1-minute resolution supported by b5 55)."""
    text = str(raw_time).strip()
    if not _HHMM_RE.match(text):
        raise HomeAssistantError(
            f"Invalid time '{raw_time}'. Expected 'HH:MM' between '00:00' and '24:00'."
        )
    hour_s, min_s = text.split(":")
    hour, minute = int(hour_s), int(min_s)
    if hour == 24:
        if minute != 0:
            raise HomeAssistantError(
                f"Invalid time '{raw_time}'. Midnight end must be '24:00'."
            )
        if not is_end:
            raise HomeAssistantError("Start time cannot be '24:00'.")
    return hour, minute


def _normalize_end_hhmm(
    from_h: int, from_m: int, to_h: int, to_m: int
) -> tuple[int, int]:
    """Normalize hardware 00:00 midnight end sentinel (when start > 00:00) to 24:00."""
    if to_h == 24 or (to_h == 0 and to_m == 0 and (from_h * 60 + from_m) > 0):
        return 24, 0
    return to_h, to_m


def _parse_slot_from_message(
    msg: dict[str, Any] | None, spec: TimeProgramSpec
) -> ParsedTimeSlot | None:
    """Decode a cached/fetched b5 55 timer slot message into a ParsedTimeSlot."""
    if not msg:
        return None
    raw_fh = msg.get("from_hour")
    raw_fm = msg.get("from_min")
    raw_th = msg.get("to_hour")
    raw_tm = msg.get("to_min")
    if raw_fh is None or raw_fm is None or raw_th is None or raw_tm is None:
        return None
    try:
        fh, fm, raw_th_i, raw_tm_i = (
            int(raw_fh),
            int(raw_fm),
            int(raw_th),
            int(raw_tm),
        )
    except (TypeError, ValueError):
        return None

    th, tm = _normalize_end_hhmm(fh, fm, raw_th_i, raw_tm_i)
    if (
        (fh == 0 and fm == 0 and th == 0 and tm == 0)
        or not (0 <= fh < 24 and 0 <= fm < 60)
        or not (0 <= th <= 24 and 0 <= tm < 60)
        or (th == 24 and tm != 0)
    ):
        return None
    if (th * 60 + tm) <= (fh * 60 + fm):
        return None

    temp_val: float | None = None
    if spec.has_temperature:
        raw_temp = msg.get(spec.temp_field) if spec.temp_field else None
        if raw_temp is None:
            raw_temp = msg.get("temp", msg.get("cooling_temp"))
        if raw_temp is not None:
            try:
                temp_val = round(float(raw_temp), 1)
            except (TypeError, ValueError):
                temp_val = None

    return ParsedTimeSlot(
        from_hour=fh,
        from_min=fm,
        to_hour=th,
        to_min=tm,
        temperature=temp_val,
    )


def _parse_slot_count(
    slots_msg: dict[str, Any] | None,
    day_canonical: str,
    *,
    max_slots: int = MAX_SLOTS_PER_DAY,
) -> int | None:
    """Extract the 0..max_slots active slot count for a weekday from <prefix>_Slots."""
    if not slots_msg:
        return None
    raw = slots_msg.get(DAY_SHORT_KEYS[day_canonical])
    if raw is None or isinstance(raw, bool):
        return None
    try:
        count = int(float(raw)) if isinstance(raw, str) else int(raw)
    except (TypeError, ValueError):
        return None
    return count if 0 <= count <= max_slots else None


def _slot_message_name(prefix: str, day_canonical: str, slot_index: int) -> str:
    """Build the eBUSd message name for a 1-based slot index."""
    suffix = "" if slot_index == 1 else f"_Slot{slot_index}"
    return f"{prefix}_{day_canonical}{suffix}"


def _is_bus_explicitly_offline(coordinator: SaunierGeniaCoordinator) -> bool:
    """Return True if eBUSd explicitly reports offline signal/running or silence timeout."""
    signal_offline = any(
        (coordinator.get_str(CIRCUIT_GLOBAL, m) or "").lower()
        in ("false", "0", "no", "off")
        for m in ("signal", "running")
    )
    if signal_offline:
        return True
    return (
        not coordinator.is_ebus_operational
        and getattr(coordinator, "_last_telemetry_time", None) is not None
    )


async def _async_force_read_controller_message(
    coordinator: SaunierGeniaCoordinator,
    msg_name: str,
    *,
    timeout: float = BUS_READ_TIMEOUT_SECONDS,
) -> dict[str, Any] | None:
    """Actively query a controller message via MQTT /get and await a fresh live reply.

    Ignores retained broker frames and optimistic cache writes so a reconnect or
    stale retained copy can never be mistaken for a live controller response.
    """
    if not hasattr(coordinator, "async_request_get"):
        return coordinator.get_message(CIRCUIT_BASS3, msg_name)

    target_circuit = coordinator.resolve_circuit(CIRCUIT_BASS3)
    track_live_seq = hasattr(coordinator, "get_live_message_sequence")
    seq_before = (
        max(
            coordinator.get_live_message_sequence(target_circuit, msg_name),
            coordinator.get_live_message_sequence(CIRCUIT_BASS3, msg_name),
        )
        if track_live_seq
        else 0
    )
    event = asyncio.Event()
    live_reply: dict[str, Any] | None = None
    req_mono = _monotonic_time()

    @callback
    def _on_update() -> None:
        nonlocal live_reply
        if not track_live_seq:
            event.set()
            return

        active_ctrl = coordinator.resolve_circuit(CIRCUIT_BASS3)
        if coordinator.get_recent_error(
            active_ctrl, msg_name, since_mono=req_mono
        ) or coordinator.get_recent_error(CIRCUIT_BASS3, msg_name, since_mono=req_mono):
            event.set()
            return

        seq_now = coordinator.get_live_message_sequence(active_ctrl, msg_name)
        src_now = coordinator.get_message_source(active_ctrl, msg_name)
        if seq_now <= seq_before or src_now != "live":
            return

        candidate = coordinator.get_message(
            active_ctrl, msg_name
        ) or coordinator.get_message(CIRCUIT_BASS3, msg_name)
        if candidate is not None and not coordinator._is_ebusd_err_msg(candidate):
            live_reply = dict(candidate)
            event.set()

    unsub_target = coordinator.async_add_listener(target_circuit, msg_name, _on_update)
    unsub_base = (
        coordinator.async_add_listener(CIRCUIT_BASS3, msg_name, _on_update)
        if target_circuit.lower() != CIRCUIT_BASS3.lower()
        else None
    )

    try:
        await coordinator.async_request_get(CIRCUIT_BASS3, msg_name)
        await asyncio.wait_for(event.wait(), timeout=timeout)
    except (TimeoutError, Exception) as err:  # noqa: BLE001
        _LOGGER.debug(
            "Timed out or failed reading %s/%s from eBUS: %s",
            target_circuit,
            msg_name,
            err,
        )
        return None
    finally:
        unsub_target()
        if unsub_base is not None:
            unsub_base()

    active_ctrl = coordinator.resolve_circuit(CIRCUIT_BASS3)
    recent_err = coordinator.get_recent_error(
        active_ctrl, msg_name, since_mono=req_mono
    ) or coordinator.get_recent_error(CIRCUIT_BASS3, msg_name, since_mono=req_mono)
    if recent_err is not None:
        _LOGGER.debug(
            "eBUSd returned error while reading %s/%s: %s",
            active_ctrl,
            msg_name,
            recent_err,
        )
        return None

    if track_live_seq:
        return live_reply

    msg = coordinator.get_message(CIRCUIT_BASS3, msg_name)
    if msg is None or coordinator._is_ebusd_err_msg(msg):
        return None
    return msg


def _parse_enabled_state(msg: dict[str, Any] | None) -> bool | None:
    """Parse an on/off boolean controller register into True, False, or None."""
    if not msg:
        return None
    raw = msg.get("value")
    if raw is None:
        return None
    if isinstance(raw, bool):
        return raw
    normalized = str(raw).strip().lower()
    if normalized in ("on", "1", "true", "yes"):
        return True
    if normalized in ("off", "0", "no", "false"):
        return False
    return None


async def async_read_program_enabled(
    coordinator: SaunierGeniaCoordinator,
    spec: TimeProgramSpec,
    *,
    refresh: bool = True,
    fallback_to_cache: bool = True,
) -> bool | None:
    """Read the boolean enable register for a gated time program (True/False/None).

    When ``refresh`` is True and the eBUS is operational, actively queries the
    controller so stale cache entries in either direction are updated.
    When ``fallback_to_cache`` is False (used by the write guard), a timed-out
    or unconfirmed live read returns None rather than falling back to cached state.
    """
    if spec.enabled_register is None:
        return None

    reg_name = spec.enabled_register
    cached_msg = coordinator.get_message(CIRCUIT_BASS3, reg_name)
    cached_val = (
        _parse_enabled_state(cached_msg)
        if cached_msg is not None and not coordinator._is_ebusd_err_msg(cached_msg)
        else None
    )

    if refresh and coordinator.is_ebus_operational:
        req_mono = _monotonic_time()
        fetched = await _async_force_read_controller_message(coordinator, reg_name)
        if fetched is not None:
            return _parse_enabled_state(fetched)
        if not fallback_to_cache:
            return None

        target_circuit = coordinator.resolve_circuit(CIRCUIT_BASS3)
        recent_err = coordinator.get_recent_error(
            target_circuit, reg_name, since_mono=req_mono
        ) or coordinator.get_recent_error(CIRCUIT_BASS3, reg_name, since_mono=req_mono)
        latest_msg = coordinator.get_message(CIRCUIT_BASS3, reg_name)
        if recent_err is not None or (
            latest_msg is not None and coordinator._is_ebusd_err_msg(latest_msg)
        ):
            return None

    return cached_val if fallback_to_cache else None


async def async_ensure_program_enabled_for_write(
    coordinator: SaunierGeniaCoordinator,
    spec: TimeProgramSpec,
) -> None:
    """Block writing slots only when a live read confirms the enable register is off."""
    if spec.enabled_register is None:
        return

    enabled = await async_read_program_enabled(
        coordinator, spec, refresh=True, fallback_to_cache=False
    )
    if enabled is False:
        raise HomeAssistantError(
            f"Cooling is disabled for circuit {spec.min_zone} "
            f"({spec.enabled_register}): the controller does not store "
            f"{spec.program} while cooling is off."
        )


def validate_days(raw_days: list[str]) -> list[str]:
    """Validate and deduplicate requested weekday names (canonical capitalized)."""
    if not raw_days:
        raise HomeAssistantError("Parameter 'days' must contain at least one weekday.")
    result: list[str] = []
    seen: set[str] = set()
    for raw in raw_days:
        key = str(raw).strip().lower()
        canonical = _DAY_LOWER_TO_CANONICAL.get(key)
        if canonical is None:
            raise HomeAssistantError(
                f"Invalid weekday '{raw}'. Expected one of: "
                + ", ".join(d.lower() for d in WEEKDAYS_LIST)
                + "."
            )
        if canonical not in seen:
            seen.add(canonical)
            result.append(canonical)
    return result


def validate_slots(
    raw_slots: list[dict[str, Any]],
    spec: TimeProgramSpec,
    default_temp: float,
    *,
    minute_step: int = 1,
    controller_circuit: str | None = None,
) -> list[ParsedTimeSlot]:
    """Validate 0..spec.max_slots slots in HH:MM format with no overlaps and valid temperatures."""
    if len(raw_slots) > spec.max_slots:
        raise HomeAssistantError(
            f"Too many slots ({len(raw_slots)}) for {spec.program}: "
            f"at most {spec.max_slots} slots per day are supported."
        )

    parsed: list[ParsedTimeSlot] = []
    for idx, item in enumerate(raw_slots, start=1):
        fh, fm = _parse_hhmm(item["start"], is_end=False)
        raw_th, raw_tm = _parse_hhmm(item["end"], is_end=True)
        th, tm = _normalize_end_hhmm(fh, fm, raw_th, raw_tm)

        if minute_step > 1 and (fm % minute_step != 0 or tm % minute_step != 0):
            ctrl_label = controller_circuit or "this controller"
            raise HomeAssistantError(
                f"Slot {idx} time '{item['start']}'–'{item['end']}' is not aligned to "
                f"{minute_step}-minute increments: controller '{ctrl_label}' only supports "
                f"{minute_step}-minute schedule steps (e.g. :00, :10, :20, :30, :40, :50)."
            )

        start_min = fh * 60 + fm
        end_min = th * 60 + tm
        if start_min >= end_min:
            raise HomeAssistantError(
                f"Slot {idx} start time '{item['start']}' must be earlier than end time '{item['end']}'."
            )

        slot_temp: float | None = None
        if spec.has_temperature:
            raw_temp = item.get("temperature")
            if raw_temp is None and spec.optional_temperature:
                slot_temp = None
            else:
                temp_val = (
                    default_temp if raw_temp is None else round(float(raw_temp), 1)
                )
                if (spec.min_temp is not None and temp_val < spec.min_temp) or (
                    spec.max_temp is not None and temp_val > spec.max_temp
                ):
                    raise HomeAssistantError(
                        f"Slot {idx} temperature {temp_val} °C is out of range for {spec.program} "
                        f"({spec.min_temp:.1f} to {spec.max_temp:.1f} °C)."
                    )
                slot_temp = temp_val

        parsed.append(
            ParsedTimeSlot(
                from_hour=fh,
                from_min=fm,
                to_hour=th,
                to_min=tm,
                temperature=slot_temp,
            )
        )

    parsed.sort(key=lambda s: (s.start_minutes, s.end_minutes))
    for i in range(len(parsed) - 1):
        prev_slot = parsed[i]
        next_slot = parsed[i + 1]
        if next_slot.start_minutes < prev_slot.end_minutes:
            raise HomeAssistantError(
                f"Time slots overlap: {prev_slot.start_str}-{prev_slot.end_str} "
                f"and {next_slot.start_str}-{next_slot.end_str}."
            )

    if spec.shared_temperature:
        explicit_temps = [s.temperature for s in parsed if s.temperature is not None]
        if explicit_temps and (max(explicit_temps) - min(explicit_temps)) > 0.05:
            raise HomeAssistantError(
                f"{spec.program} shares a single global temperature setpoint across all slots; "
                "all slots must use the same temperature (or omit temperature)."
            )

    return parsed


def _slots_match(
    actual: ParsedTimeSlot, expected: ParsedTimeSlot, spec: TimeProgramSpec
) -> bool:
    """Return True if a read-back slot matches the written slot."""
    if actual.start_minutes != expected.start_minutes:
        return False
    if actual.end_minutes != expected.end_minutes:
        return False
    if spec.has_temperature and expected.temperature is not None:
        if actual.temperature is None:
            return False
        if abs(actual.temperature - expected.temperature) > TEMP_MATCH_TOLERANCE_C:
            return False
    return True


def _is_b524_empty_token(raw: Any) -> bool:
    """Return True if a b5 24 TTM field represents the empty/0x90 sentinel ('-:-')."""
    if raw is None:
        return True
    text = str(raw).strip()
    return text in ("", B524_EMPTY_TOKEN, "--:--")


def _extract_b524_tokens(msg: Mapping[Any, Any] | None) -> list[Any] | None:
    """Extract the 6 ordered TTM tokens (from_1..to_3) from a b5 24 eBUSd message."""
    if not isinstance(msg, Mapping) or not msg:
        return None
    if all(str(i) in msg for i in range(6)):
        return [msg[str(i)] for i in range(6)]
    if all(i in msg for i in range(6)):
        return [msg[i] for i in range(6)]
    named_1_based = ("from_1", "to_1", "from_2", "to_2", "from_3", "to_3")
    if all(k in msg for k in named_1_based):
        return [msg[k] for k in named_1_based]
    named_ebusd = ("from", "to", "from_1", "to_1", "from_2", "to_2")
    if all(k in msg for k in named_ebusd):
        return [msg[k] for k in named_ebusd]
    raw_value = msg.get("value")
    if isinstance(raw_value, str) and ";" in raw_value:
        parts = [part.strip() for part in raw_value.split(";")]
        if len(parts) == 6:
            return parts
    return None


def decode_b524_day_message(
    msg: Mapping[Any, Any] | None,
) -> list[ParsedTimeSlot] | None:
    """Decode a b5 24 6xTTM daily schedule message into 0..3 ParsedTimeSlot entries.

    Returns ``None`` when the message is missing or malformed, and ``[]`` when
    the day is validly encoded as empty (six ``-:-`` sentinels).

    Implements the eBUSd TTM ``0x90`` (144 x 10 min = 24:00) rule:
    - ``from == '-:-'`` -> empty slot
    - ``from != '-:-'`` and ``to == '-:-'`` -> ``to = '24:00'``
    """
    tokens = _extract_b524_tokens(msg)
    if tokens is None:
        return None

    slots: list[ParsedTimeSlot] = []
    for pair_idx in range(3):
        raw_from = tokens[pair_idx * 2]
        raw_to = tokens[pair_idx * 2 + 1]

        if _is_b524_empty_token(raw_from):
            if not _is_b524_empty_token(raw_to):
                return None
            continue

        try:
            fh, fm = _parse_hhmm(str(raw_from), is_end=False)
        except HomeAssistantError:
            return None

        if _is_b524_empty_token(raw_to):
            th, tm = 24, 0
        else:
            try:
                raw_th, raw_tm = _parse_hhmm(str(raw_to), is_end=True)
            except HomeAssistantError:
                return None
            th, tm = _normalize_end_hhmm(fh, fm, raw_th, raw_tm)

        if fh == 0 and fm == 0 and th == 0 and tm == 0:
            continue
        if fm % B524_MINUTE_STEP != 0 or tm % B524_MINUTE_STEP != 0:
            return None
        if (th * 60 + tm) <= (fh * 60 + fm):
            return None

        new_slot = ParsedTimeSlot(
            from_hour=fh,
            from_min=fm,
            to_hour=th,
            to_min=tm,
            temperature=None,
        )
        if slots and new_slot.start_minutes < slots[-1].end_minutes:
            return None
        slots.append(new_slot)

    return slots


def encode_b524_day_payload(slots: list[ParsedTimeSlot]) -> str:
    """Encode 0..3 validated slots into a 6-token semicolon-separated b5 24 TTM payload.

    End-of-day midnight ``24:00`` is serialized as ``-:-`` (byte ``0x90``) and
    unused slots are padded with ``-:-;-:-``.
    """
    if len(slots) > B524_MAX_SLOTS_PER_DAY:
        raise HomeAssistantError(
            f"Too many slots ({len(slots)}) for b5 24 schedule: "
            f"at most {B524_MAX_SLOTS_PER_DAY} slots per day are supported."
        )
    tokens: list[str] = []
    for slot in slots:
        tokens.append(slot.start_str)
        tokens.append(B524_EMPTY_TOKEN if slot.end_minutes == 1440 else slot.end_str)
    while len(tokens) < 6:
        tokens.append(B524_EMPTY_TOKEN)
    return ";".join(tokens)


def validate_b524_slots(
    raw_slots: list[dict[str, Any]],
    spec: TimeProgramSpec,
    *,
    controller_circuit: str | None = None,
) -> list[ParsedTimeSlot]:
    """Validate 0..3 b5 24 slots (10-min step, non-overlapping, no per-slot temperature)."""
    ctrl_label = controller_circuit or "700"
    if len(raw_slots) > B524_MAX_SLOTS_PER_DAY:
        raise HomeAssistantError(
            f"Too many slots ({len(raw_slots)}) for {spec.program}: "
            f"at most {B524_MAX_SLOTS_PER_DAY} slots per day are supported on "
            f"controller '{ctrl_label}' (b5 24 protocol)."
        )

    parsed: list[ParsedTimeSlot] = []
    for idx, item in enumerate(raw_slots, start=1):
        if item.get("temperature") is not None:
            raise HomeAssistantError(
                f"Slot {idx} specifies a temperature, which is not supported on "
                f"controller '{ctrl_label}' (b5 24 protocol): weekly time windows on "
                f"VRC 700 / MiPro do not carry per-slot temperatures. Omit 'temperature' "
                f"and set the circuit setpoint register instead (Z1..Z3DayTemp, "
                f"Z1..Z3CoolingTemp, or HwcTempDesired)."
            )

        fh, fm = _parse_hhmm(item["start"], is_end=False)
        raw_th, raw_tm = _parse_hhmm(item["end"], is_end=True)
        th, tm = _normalize_end_hhmm(fh, fm, raw_th, raw_tm)

        if fm % B524_MINUTE_STEP != 0 or tm % B524_MINUTE_STEP != 0:
            raise HomeAssistantError(
                f"Slot {idx} time '{item['start']}'–'{item['end']}' is not aligned to "
                f"{B524_MINUTE_STEP}-minute increments: controller '{ctrl_label}' only "
                f"supports {B524_MINUTE_STEP}-minute schedule steps "
                "(e.g. :00, :10, :20, :30, :40, :50)."
            )

        start_min = fh * 60 + fm
        end_min = th * 60 + tm
        if start_min >= end_min:
            raise HomeAssistantError(
                f"Slot {idx} start time '{item['start']}' must be earlier than end time '{item['end']}'."
            )

        parsed.append(
            ParsedTimeSlot(
                from_hour=fh,
                from_min=fm,
                to_hour=th,
                to_min=tm,
                temperature=None,
            )
        )

    parsed.sort(key=lambda s: (s.start_minutes, s.end_minutes))
    for i in range(len(parsed) - 1):
        prev_slot = parsed[i]
        next_slot = parsed[i + 1]
        if next_slot.start_minutes < prev_slot.end_minutes:
            raise HomeAssistantError(
                f"Time slots overlap: {prev_slot.start_str}-{prev_slot.end_str} "
                f"and {next_slot.start_str}-{next_slot.end_str}."
            )

    return parsed


class ScheduleBackend(ABC):
    """Protocol-specific weekly schedule backend (b5 55 vs b5 24)."""

    @abstractmethod
    def wire_prefix(self, logical_prefix: str) -> str:
        """Map a canonical HA timer prefix to the eBUSd CSV message prefix."""

    @abstractmethod
    def max_slots(self, spec: TimeProgramSpec) -> int:
        """Return the maximum number of daily slots supported for ``spec``."""

    @abstractmethod
    def supports_temperature(self, spec: TimeProgramSpec) -> bool:
        """Return True if slots carry per-slot temperature values on this protocol."""

    @abstractmethod
    def minute_step(self, controller_circuit: str) -> int:
        """Return the schedule minute granularity (1 or 10) for ``controller_circuit``."""

    @abstractmethod
    def subscriptions(self, logical_prefix: str) -> list[tuple[str, str]]:
        """Return coordinator (circuit, message) subscriptions for calendar/summary entities."""

    @abstractmethod
    def read_calendar_day_windows(
        self,
        coordinator: SaunierGeniaCoordinator,
        logical_prefix: str,
        day: str,
    ) -> list[tuple[int, int, int, int, float | None]]:
        """Return cached (from_h, from_m, to_h, to_m, temp) windows for calendar projection."""

    @abstractmethod
    def format_weekly_schedule_slot(
        self,
        coordinator: SaunierGeniaCoordinator,
        logical_prefix: str,
        day: str,
        slot_num: int,
    ) -> str | None:
        """Format a single 1-based slot for ``day`` as 'HH:MM - HH:MM' (optionally with temp)."""

    @abstractmethod
    def format_weekly_schedule_day(
        self,
        coordinator: SaunierGeniaCoordinator,
        logical_prefix: str,
        day: str,
    ) -> tuple[int, list[str], dict[str, Any]]:
        """Return (active_count, formatted_slots, day_attributes) for weekly summary sensors."""

    @abstractmethod
    async def async_read_program(
        self,
        coordinator: SaunierGeniaCoordinator,
        spec: TimeProgramSpec,
    ) -> dict[str, Any]:
        """Read a full 7-day time program for ``read_time_program``."""

    @abstractmethod
    async def async_write_program(
        self,
        coordinator: SaunierGeniaCoordinator,
        spec: TimeProgramSpec,
        target_days: list[str],
        slots: list[dict[str, Any]],
    ) -> dict[str, Any]:
        """Write and read-back verify a time program for ``write_time_program``."""

    @abstractmethod
    def preflight_set_weekly_timer(
        self,
        coordinator: SaunierGeniaCoordinator,
        spec: TimeProgramSpec,
        *,
        action: str,
        slot: int,
        from_m: int,
        wire_to_m: int,
        start_time: str,
        end_time: str,
        temp: float | None,
    ) -> None:
        """Validate protocol-specific constraints before writing ``set_weekly_timer``."""

    async def async_handle_set_weekly_timer(
        self,
        coordinator: SaunierGeniaCoordinator,
        spec: TimeProgramSpec,
        target_days: list[str],
        *,
        action: str,
        slot: int,
        from_h: int,
        from_m: int,
        wire_to_h: int,
        wire_to_m: int,
        reset_remaining: bool,
    ) -> bool:
        """Execute ``set_weekly_timer`` if handled by this backend; return False for legacy b5 55 flow."""
        return False


class B555ScheduleBackend(ScheduleBackend):
    """VRC 720 / MiPro Sense b5 55 schedule backend (1..12 slots, per-slot messages)."""

    def wire_prefix(self, logical_prefix: str) -> str:
        return logical_prefix

    def max_slots(self, spec: TimeProgramSpec) -> int:
        return spec.max_slots

    def supports_temperature(self, spec: TimeProgramSpec) -> bool:
        return spec.has_temperature

    def minute_step(self, controller_circuit: str) -> int:
        return (
            10
            if controller_circuit.lower() in TEN_MINUTE_STEP_CONTROLLER_CIRCUITS
            else 1
        )

    def subscriptions(self, logical_prefix: str) -> list[tuple[str, str]]:
        max_slots = MAX_SLOTS_BY_TIMER_PREFIX.get(
            logical_prefix, DEFAULT_MAX_TIMER_SLOTS
        )
        subs: list[tuple[str, str]] = [(CIRCUIT_BASS3, f"{logical_prefix}_Slots")]
        for day in WEEKDAYS_LIST:
            for slot_idx in range(1, max_slots + 1):
                suffix = "" if slot_idx == 1 else f"_Slot{slot_idx}"
                subs.append((CIRCUIT_BASS3, f"{logical_prefix}_{day}{suffix}"))
        return subs

    def _parse_day_slot_count_with_default(
        self,
        slots_msg: dict[str, Any],
        day: str,
        *,
        max_slots: int = DEFAULT_MAX_TIMER_SLOTS,
        default: int = 1,
    ) -> int:
        short_key = DAY_SHORT_KEYS[day]
        raw_count = slots_msg.get(short_key)
        if raw_count is None or isinstance(raw_count, bool):
            return default
        try:
            parsed = (
                int(float(raw_count)) if isinstance(raw_count, str) else int(raw_count)
            )
        except (ValueError, TypeError):
            return default
        return parsed if 0 <= parsed <= max_slots else default

    def read_calendar_day_windows(
        self,
        coordinator: SaunierGeniaCoordinator,
        logical_prefix: str,
        day: str,
    ) -> list[tuple[int, int, int, int, float | None]]:
        slots_msg = (
            coordinator.get_message(CIRCUIT_BASS3, f"{logical_prefix}_Slots") or {}
        )
        max_allowed = MAX_SLOTS_BY_TIMER_PREFIX.get(
            logical_prefix, DEFAULT_MAX_TIMER_SLOTS
        )
        active_slots = self._parse_day_slot_count_with_default(
            slots_msg, day, max_slots=max_allowed
        )
        windows: list[tuple[int, int, int, int, float | None]] = []

        for slot_num in range(1, active_slots + 1):
            suffix = "" if slot_num == 1 else f"_Slot{slot_num}"
            msg = coordinator.get_message(
                CIRCUIT_BASS3, f"{logical_prefix}_{day}{suffix}"
            )
            if not msg:
                continue

            fh = msg.get("from_hour")
            fm = msg.get("from_min")
            th = msg.get("to_hour")
            tm = msg.get("to_min")
            if fh is None or fm is None or th is None or tm is None:
                continue

            try:
                fh_i, fm_i, th_i, tm_i = int(fh), int(fm), int(th), int(tm)
            except (ValueError, TypeError):
                continue

            if (
                (fh_i == 0 and fm_i == 0 and th_i == 0 and tm_i == 0)
                or not (0 <= fh_i < 24 and 0 <= fm_i < 60)
                or not (0 <= th_i <= 24 and 0 <= tm_i < 60)
                or (th_i == 24 and tm_i != 0)
            ):
                continue

            start_total = fh_i * 60 + fm_i
            end_total = th_i * 60 + tm_i
            if end_total <= start_total:
                continue

            temp_val: float | None = None
            raw_temp = msg.get("cooling_temp", msg.get("temp"))
            if raw_temp is not None:
                try:
                    temp_val = float(raw_temp)
                except (ValueError, TypeError):
                    temp_val = None

            windows.append((fh_i, fm_i, th_i, tm_i, temp_val))

        return windows

    def _format_b555_slot(
        self,
        coordinator: SaunierGeniaCoordinator,
        logical_prefix: str,
        day: str,
        slot_num: int,
    ) -> str | None:
        suffix = "" if slot_num == 1 else f"_Slot{slot_num}"
        msg = coordinator.get_message(CIRCUIT_BASS3, f"{logical_prefix}_{day}{suffix}")
        if not msg:
            return None

        fh = msg.get("from_hour")
        fm = msg.get("from_min")
        th = msg.get("to_hour")
        tm = msg.get("to_min")
        if fh is None or fm is None or th is None or tm is None:
            return None

        try:
            fh_i, fm_i, th_i, tm_i = int(fh), int(fm), int(th), int(tm)
        except (ValueError, TypeError):
            return None

        if (fh_i == 0 and fm_i == 0 and th_i == 0 and tm_i == 0) or (
            fh_i >= 24 or th_i > 24
        ):
            return None

        slot_str = f"{fh_i:02d}:{fm_i:02d} - {th_i:02d}:{tm_i:02d}"
        cooling_temp = msg.get("cooling_temp", msg.get("temp"))
        if cooling_temp is not None:
            try:
                slot_str = f"{slot_str} ({float(cooling_temp):.1f} °C)"
            except (ValueError, TypeError):
                pass
        return slot_str

    def format_weekly_schedule_slot(
        self,
        coordinator: SaunierGeniaCoordinator,
        logical_prefix: str,
        day: str,
        slot_num: int,
    ) -> str | None:
        return self._format_b555_slot(coordinator, logical_prefix, day, slot_num)

    def format_weekly_schedule_day(
        self,
        coordinator: SaunierGeniaCoordinator,
        logical_prefix: str,
        day: str,
    ) -> tuple[int, list[str], dict[str, Any]]:
        max_slots = MAX_SLOTS_BY_TIMER_PREFIX.get(
            logical_prefix, DEFAULT_MAX_TIMER_SLOTS
        )
        slots_msg = (
            coordinator.get_message(CIRCUIT_BASS3, f"{logical_prefix}_Slots") or {}
        )
        active_count = self._parse_day_slot_count_with_default(
            slots_msg, day, max_slots=max_slots
        )
        formatted: list[str] = []
        for s_idx in range(1, active_count + 1):
            s_val = self._format_b555_slot(coordinator, logical_prefix, day, s_idx)
            if s_val:
                formatted.append(s_val)

        day_entry: dict[str, Any] = {
            "active_slots": active_count,
            "Slot 1": (
                self._format_b555_slot(coordinator, logical_prefix, day, 1)
                if active_count >= 1
                else None
            ),
            "Slot 2": (
                self._format_b555_slot(coordinator, logical_prefix, day, 2)
                if active_count >= 2
                else None
            ),
            "Slot 3": (
                self._format_b555_slot(coordinator, logical_prefix, day, 3)
                if active_count >= 3
                else None
            ),
        }
        for s_idx in range(4, active_count + 1):
            day_entry[f"Slot {s_idx}"] = self._format_b555_slot(
                coordinator, logical_prefix, day, s_idx
            )
        return active_count, formatted, day_entry

    async def async_read_program(
        self,
        coordinator: SaunierGeniaCoordinator,
        spec: TimeProgramSpec,
    ) -> dict[str, Any]:
        slots_msg_name = f"{spec.program}_Slots"
        slots_msg = coordinator.get_message(CIRCUIT_BASS3, slots_msg_name)
        if slots_msg is None or coordinator._is_ebusd_err_msg(slots_msg):
            if _is_bus_explicitly_offline(coordinator):
                raise HomeAssistantError(
                    "Cannot read time program: eBUS communication is not operational."
                )
            slots_msg = await _async_force_read_controller_message(
                coordinator, slots_msg_name
            )
            if slots_msg is None:
                raise HomeAssistantError(
                    f"Failed to read active slot counts ({slots_msg_name}) from controller."
                )

        days_result: dict[str, list[dict[str, Any]]] = {}
        incomplete_days: list[str] = []
        bus_fetches = 0

        for day_canonical in WEEKDAYS_LIST:
            day_lower = day_canonical.lower()
            count = _parse_slot_count(
                slots_msg, day_canonical, max_slots=spec.max_slots
            )
            if count is None:
                days_result[day_lower] = []
                incomplete_days.append(day_lower)
                continue
            if count == 0:
                days_result[day_lower] = []
                continue

            day_slots: list[dict[str, Any]] = []
            day_incomplete = False
            for slot_idx in range(1, count + 1):
                msg_name = _slot_message_name(spec.program, day_canonical, slot_idx)
                msg = coordinator.get_message(CIRCUIT_BASS3, msg_name)
                parsed = (
                    _parse_slot_from_message(msg, spec)
                    if msg is not None and not coordinator._is_ebusd_err_msg(msg)
                    else None
                )
                if parsed is None and not _is_bus_explicitly_offline(coordinator):
                    if bus_fetches > 0:
                        await asyncio.sleep(READBACK_STEP_DELAY_SECONDS)
                    bus_fetches += 1
                    fetched = await _async_force_read_controller_message(
                        coordinator, msg_name
                    )
                    parsed = _parse_slot_from_message(fetched, spec)

                if parsed is None:
                    day_incomplete = True
                else:
                    day_slots.append(
                        parsed.to_response_dict(
                            include_temperature=spec.has_temperature
                        )
                    )

            days_result[day_lower] = day_slots
            if day_incomplete:
                incomplete_days.append(day_lower)

        response: dict[str, Any] = {
            "program": spec.program,
            "circuit": coordinator.active_controller_circuit,
            "temperature": spec.has_temperature,
            "max_slots": spec.max_slots,
            "days": days_result,
        }
        if spec.enabled_register is not None:
            response["enabled"] = await async_read_program_enabled(
                coordinator, spec, refresh=True
            )
        if incomplete_days:
            response["incomplete"] = incomplete_days
        return response

    async def async_write_program(
        self,
        coordinator: SaunierGeniaCoordinator,
        spec: TimeProgramSpec,
        target_days: list[str],
        slots: list[dict[str, Any]],
    ) -> dict[str, Any]:
        default_temp = _get_default_program_temp(coordinator, spec)
        controller_circuit = coordinator.active_controller_circuit.lower()
        minute_step = self.minute_step(controller_circuit)
        parsed_slots = validate_slots(
            slots,
            spec,
            default_temp,
            minute_step=minute_step,
            controller_circuit=controller_circuit,
        )

        if not coordinator.is_ebus_operational:
            raise HomeAssistantError(
                "Cannot write time program: eBUS communication is not operational."
            )

        total_slots = len(parsed_slots)
        if total_slots > 0:
            await async_ensure_program_enabled_for_write(coordinator, spec)

        write_plans: list[tuple[str, list[tuple[str, str]]]] = []
        for day_canonical in target_days:
            if total_slots == 0:
                if spec.has_temperature and spec.optional_temperature:
                    clear_payload = "0;0;0;0;0;-"
                elif spec.has_temperature:
                    clear_payload = f"0;0;0;0;0;{default_temp:.1f}"
                else:
                    clear_payload = "0;0;0;0;0"
                write_plans.append(
                    (
                        day_canonical,
                        [(f"{spec.program}_{day_canonical}", clear_payload)],
                    )
                )
                continue

            day_writes: list[tuple[str, str]] = []
            for slot_idx, slot in enumerate(parsed_slots, start=1):
                msg_name = _slot_message_name(spec.program, day_canonical, slot_idx)
                wire_to_h = 24 if slot.end_minutes == 1440 else slot.to_hour
                wire_to_m = 0 if slot.end_minutes == 1440 else slot.to_min
                if spec.has_temperature:
                    if slot.temperature is None and spec.optional_temperature:
                        payload = (
                            f"{total_slots};{slot.from_hour};{slot.from_min};"
                            f"{wire_to_h};{wire_to_m};-"
                        )
                    else:
                        temp_val = (
                            slot.temperature
                            if slot.temperature is not None
                            else default_temp
                        )
                        payload = (
                            f"{total_slots};{slot.from_hour};{slot.from_min};"
                            f"{wire_to_h};{wire_to_m};{temp_val:.1f}"
                        )
                else:
                    payload = (
                        f"{total_slots};{slot.from_hour};{slot.from_min};"
                        f"{wire_to_h};{wire_to_m}"
                    )
                day_writes.append((msg_name, payload))
            write_plans.append((day_canonical, day_writes))

        confirmed_days: dict[str, list[dict[str, Any]]] = {}

        async with coordinator.timer_write_lock:
            first_write = True
            for day_canonical, day_writes in write_plans:
                try:
                    for msg_name, payload in day_writes:
                        if not first_write:
                            await asyncio.sleep(WRITE_PACING_SECONDS)
                        first_write = False
                        write_ok = await coordinator.async_write_parameter(
                            CIRCUIT_BASS3, msg_name, payload
                        )
                        if write_ok is False:
                            raise HomeAssistantError(
                                f"eBUSd failed to write {msg_name} after retries "
                                "(bus communication error)."
                            )
                    coordinator.async_set_optimistic_active_slots(
                        spec.program, day_canonical, total_slots
                    )
                except Exception as err:
                    coordinator.async_invalidate_active_slots(
                        spec.program, day_canonical
                    )
                    raise HomeAssistantError(
                        f"Failed writing {spec.program} for {day_canonical.lower()}: {err}"
                    ) from err

            # Allow the controller to commit the b5 55 a6 write before reading back.
            await asyncio.sleep(READBACK_SETTLE_SECONDS)

            slots_msg_name = f"{spec.program}_Slots"
            readback_slots_msg = await _async_force_read_controller_message(
                coordinator, slots_msg_name
            )
            if readback_slots_msg is None:
                for day_canonical in target_days:
                    coordinator.async_invalidate_active_slots(
                        spec.program, day_canonical
                    )
                raise HomeAssistantError(
                    f"Write confirmation failed: could not read back {slots_msg_name} from controller."
                )

            for day_canonical in target_days:
                day_lower = day_canonical.lower()
                actual_count = _parse_slot_count(
                    readback_slots_msg, day_canonical, max_slots=spec.max_slots
                )
                if actual_count != total_slots:
                    coordinator.async_invalidate_active_slots(
                        spec.program, day_canonical
                    )
                    raise HomeAssistantError(
                        f"Write verification mismatch for {spec.program} on {day_lower}: "
                        f"expected {total_slots} active slot(s), controller reports {actual_count}."
                    )

                if total_slots == 0:
                    confirmed_days[day_lower] = []
                    continue

                day_confirmed: list[dict[str, Any]] = []
                for slot_idx, expected_slot in enumerate(parsed_slots, start=1):
                    await asyncio.sleep(READBACK_STEP_DELAY_SECONDS)
                    msg_name = _slot_message_name(spec.program, day_canonical, slot_idx)
                    fetched = await _async_force_read_controller_message(
                        coordinator, msg_name
                    )
                    actual_slot = _parse_slot_from_message(fetched, spec)
                    if actual_slot is None or not _slots_match(
                        actual_slot, expected_slot, spec
                    ):
                        with contextlib.suppress(Exception):
                            coordinator.async_invalidate_active_slots(
                                spec.program, day_canonical
                            )
                        raise HomeAssistantError(
                            f"Write verification mismatch for {spec.program} on {day_lower} "
                            f"slot {slot_idx}: expected {expected_slot.to_response_dict(include_temperature=spec.has_temperature)}, "
                            f"controller reports "
                            f"{actual_slot.to_response_dict(include_temperature=spec.has_temperature) if actual_slot else None}."
                        )
                    day_confirmed.append(
                        actual_slot.to_response_dict(
                            include_temperature=spec.has_temperature
                        )
                    )
                confirmed_days[day_lower] = day_confirmed

        return {
            "program": spec.program,
            "circuit": coordinator.active_controller_circuit,
            "days": confirmed_days,
        }

    def preflight_set_weekly_timer(
        self,
        coordinator: SaunierGeniaCoordinator,
        spec: TimeProgramSpec,
        *,
        action: str,
        slot: int,
        from_m: int,
        wire_to_m: int,
        start_time: str,
        end_time: str,
        temp: float | None,
    ) -> None:
        max_slots = self.max_slots(spec)
        if action != "clear" and slot > max_slots:
            raise HomeAssistantError(
                f"Slot {slot} is not supported for {spec.program}: "
                f"at most {max_slots} slots per day are supported."
            )
        controller_circuit = coordinator.active_controller_circuit.lower()
        step = self.minute_step(controller_circuit)
        if (
            action == "set"
            and step > 1
            and (from_m % step != 0 or wire_to_m % step != 0)
        ):
            raise HomeAssistantError(
                f"Time slot '{start_time}'–'{end_time}' is not aligned to {step}-minute increments: "
                f"controller '{controller_circuit}' only supports {step}-minute schedule steps "
                "(e.g. :00, :10, :20, :30, :40, :50)."
            )


class B524ScheduleBackend(ScheduleBackend):
    """VRC 700 / MiPro b5 24 schedule backend (3 slots/day, 10-min TTM, no per-slot temp)."""

    def wire_prefix(self, logical_prefix: str) -> str:
        return B524_WIRE_PREFIX_BY_PROGRAM.get(logical_prefix, logical_prefix)

    def max_slots(self, spec: TimeProgramSpec) -> int:
        return B524_MAX_SLOTS_PER_DAY

    def supports_temperature(self, spec: TimeProgramSpec) -> bool:
        return False

    def minute_step(self, controller_circuit: str) -> int:
        return B524_MINUTE_STEP

    def subscriptions(self, logical_prefix: str) -> list[tuple[str, str]]:
        wire = self.wire_prefix(logical_prefix)
        return [(CIRCUIT_BASS3, f"{wire}_{day}") for day in WEEKDAYS_LIST]

    def read_day_slots_from_cache(
        self,
        coordinator: SaunierGeniaCoordinator,
        logical_prefix: str,
        day: str,
    ) -> list[ParsedTimeSlot] | None:
        """Decode a cached b5 24 day message (None if missing/error, [] if validly empty)."""
        wire = self.wire_prefix(logical_prefix)
        msg = coordinator.get_message(CIRCUIT_BASS3, f"{wire}_{day}")
        if msg is None or coordinator._is_ebusd_err_msg(msg):
            return None
        return decode_b524_day_message(msg)

    def read_calendar_day_windows(
        self,
        coordinator: SaunierGeniaCoordinator,
        logical_prefix: str,
        day: str,
    ) -> list[tuple[int, int, int, int, float | None]]:
        slots = self.read_day_slots_from_cache(coordinator, logical_prefix, day)
        if not slots:
            return []
        return [(s.from_hour, s.from_min, s.to_hour, s.to_min, None) for s in slots]

    def format_weekly_schedule_slot(
        self,
        coordinator: SaunierGeniaCoordinator,
        logical_prefix: str,
        day: str,
        slot_num: int,
    ) -> str | None:
        if slot_num < 1 or slot_num > B524_MAX_SLOTS_PER_DAY:
            return None
        slots = self.read_day_slots_from_cache(coordinator, logical_prefix, day) or []
        if slot_num > len(slots):
            return None
        slot = slots[slot_num - 1]
        return f"{slot.start_str} - {slot.end_str}"

    def format_weekly_schedule_day(
        self,
        coordinator: SaunierGeniaCoordinator,
        logical_prefix: str,
        day: str,
    ) -> tuple[int, list[str], dict[str, Any]]:
        raw_slots = self.read_day_slots_from_cache(coordinator, logical_prefix, day)
        if raw_slots is None:
            day_entry: dict[str, Any] = {
                "active_slots": None,
                "Slot 1": None,
                "Slot 2": None,
                "Slot 3": None,
            }
            return 0, [], day_entry
        formatted = [f"{s.start_str} - {s.end_str}" for s in raw_slots]
        active_count = len(formatted)
        day_entry = {
            "active_slots": active_count,
            "Slot 1": formatted[0] if active_count >= 1 else None,
            "Slot 2": formatted[1] if active_count >= 2 else None,
            "Slot 3": formatted[2] if active_count >= 3 else None,
        }
        return active_count, formatted, day_entry

    async def async_read_program(
        self,
        coordinator: SaunierGeniaCoordinator,
        spec: TimeProgramSpec,
    ) -> dict[str, Any]:
        wire = self.wire_prefix(spec.program)
        days_result: dict[str, list[dict[str, Any]]] = {}
        incomplete_days: list[str] = []
        bus_fetches = 0

        for day_canonical in WEEKDAYS_LIST:
            day_lower = day_canonical.lower()
            msg_name = f"{wire}_{day_canonical}"
            parsed = self.read_day_slots_from_cache(
                coordinator, spec.program, day_canonical
            )
            if parsed is None and not _is_bus_explicitly_offline(coordinator):
                if bus_fetches > 0:
                    await asyncio.sleep(READBACK_STEP_DELAY_SECONDS)
                bus_fetches += 1
                fetched = await _async_force_read_controller_message(
                    coordinator, msg_name
                )
                parsed = decode_b524_day_message(fetched)

            if parsed is None:
                days_result[day_lower] = []
                incomplete_days.append(day_lower)
            else:
                days_result[day_lower] = [
                    slot.to_response_dict(include_temperature=False) for slot in parsed
                ]

        if len(incomplete_days) == len(WEEKDAYS_LIST) and _is_bus_explicitly_offline(
            coordinator
        ):
            raise HomeAssistantError(
                "Cannot read time program: eBUS communication is not operational."
            )

        response: dict[str, Any] = {
            "program": spec.program,
            "circuit": coordinator.active_controller_circuit,
            "temperature": False,
            "max_slots": B524_MAX_SLOTS_PER_DAY,
            "days": days_result,
        }
        if spec.enabled_register is not None:
            response["enabled"] = await async_read_program_enabled(
                coordinator, spec, refresh=True
            )
        if incomplete_days:
            response["incomplete"] = incomplete_days
        return response

    async def async_write_program(
        self,
        coordinator: SaunierGeniaCoordinator,
        spec: TimeProgramSpec,
        target_days: list[str],
        slots: list[dict[str, Any]],
    ) -> dict[str, Any]:
        controller_circuit = coordinator.active_controller_circuit.lower()
        parsed_slots = validate_b524_slots(
            slots, spec, controller_circuit=controller_circuit
        )

        if not coordinator.is_ebus_operational:
            raise HomeAssistantError(
                "Cannot write time program: eBUS communication is not operational."
            )

        if parsed_slots:
            await async_ensure_program_enabled_for_write(coordinator, spec)

        wire = self.wire_prefix(spec.program)
        payload = encode_b524_day_payload(parsed_slots)
        expected_dicts = [
            s.to_response_dict(include_temperature=False) for s in parsed_slots
        ]
        confirmed_days: dict[str, list[dict[str, Any]]] = {}

        applied_days: list[str] = []
        async with coordinator.timer_write_lock:
            for idx, day_canonical in enumerate(target_days):
                msg_name = f"{wire}_{day_canonical}"
                try:
                    if idx > 0:
                        await asyncio.sleep(WRITE_PACING_SECONDS)
                    write_ok = await coordinator.async_write_parameter(
                        CIRCUIT_BASS3, msg_name, payload
                    )
                    if write_ok is False:
                        applied_note = (
                            f" (already written: {', '.join(applied_days)})"
                            if applied_days
                            else ""
                        )
                        raise HomeAssistantError(
                            f"eBUSd failed to write {msg_name} after retries "
                            f"(bus communication error){applied_note}."
                        )
                    applied_days.append(day_canonical.lower())
                except HomeAssistantError as err:
                    if applied_days and "already written:" not in str(err):
                        raise HomeAssistantError(
                            f"Failed writing {spec.program} for {day_canonical.lower()}: "
                            f"{err} (already written: {', '.join(applied_days)})"
                        ) from err
                    raise
                except Exception as err:
                    applied_note = (
                        f" (already written: {', '.join(applied_days)})"
                        if applied_days
                        else ""
                    )
                    raise HomeAssistantError(
                        f"Failed writing {spec.program} for {day_canonical.lower()}: {err}{applied_note}"
                    ) from err

            await asyncio.sleep(READBACK_SETTLE_SECONDS)

            sent_note = (
                f" (all days already sent to controller: {', '.join(applied_days)})"
                if len(applied_days) > 1
                else ""
            )
            for idx, day_canonical in enumerate(target_days):
                if idx > 0:
                    await asyncio.sleep(READBACK_STEP_DELAY_SECONDS)
                day_lower = day_canonical.lower()
                msg_name = f"{wire}_{day_canonical}"
                fetched = await _async_force_read_controller_message(
                    coordinator, msg_name
                )
                actual_slots = decode_b524_day_message(fetched)
                if actual_slots is None:
                    raise HomeAssistantError(
                        f"Write confirmation failed: could not read back {msg_name} from controller{sent_note}."
                    )
                actual_dicts = [
                    s.to_response_dict(include_temperature=False) for s in actual_slots
                ]
                if len(actual_slots) != len(parsed_slots) or any(
                    a.start_minutes != e.start_minutes or a.end_minutes != e.end_minutes
                    for a, e in zip(actual_slots, parsed_slots, strict=True)
                ):
                    raise HomeAssistantError(
                        f"Write verification mismatch for {spec.program} on {day_lower}: "
                        f"expected {expected_dicts}, controller reports {actual_dicts}{sent_note}."
                    )
                confirmed_days[day_lower] = actual_dicts

        return {
            "program": spec.program,
            "circuit": coordinator.active_controller_circuit,
            "days": confirmed_days,
        }

    def preflight_set_weekly_timer(
        self,
        coordinator: SaunierGeniaCoordinator,
        spec: TimeProgramSpec,
        *,
        action: str,
        slot: int,
        from_m: int,
        wire_to_m: int,
        start_time: str,
        end_time: str,
        temp: float | None,
    ) -> None:
        controller_circuit = coordinator.active_controller_circuit.lower()
        if temp is not None:
            raise HomeAssistantError(
                f"Parameter 'temp' is not supported on controller '{controller_circuit}' "
                f"(b5 24 protocol) for {spec.program}: weekly time windows on VRC 700 / "
                "MiPro do not carry per-slot temperatures. Omit 'temp' and set the "
                "circuit setpoint register instead (Z1..Z3DayTemp, Z1..Z3CoolingTemp, "
                "or HwcTempDesired)."
            )
        if action != "clear" and slot > B524_MAX_SLOTS_PER_DAY:
            raise HomeAssistantError(
                f"Slot {slot} is not supported for {spec.program}: "
                f"at most {B524_MAX_SLOTS_PER_DAY} slots per day are supported on "
                f"controller '{controller_circuit}' (b5 24 protocol)."
            )
        if action == "set" and (
            from_m % B524_MINUTE_STEP != 0 or wire_to_m % B524_MINUTE_STEP != 0
        ):
            raise HomeAssistantError(
                f"Time slot '{start_time}'–'{end_time}' is not aligned to "
                f"{B524_MINUTE_STEP}-minute increments: controller '{controller_circuit}' "
                f"only supports {B524_MINUTE_STEP}-minute schedule steps "
                "(e.g. :00, :10, :20, :30, :40, :50)."
            )

    async def async_handle_set_weekly_timer(
        self,
        coordinator: SaunierGeniaCoordinator,
        spec: TimeProgramSpec,
        target_days: list[str],
        *,
        action: str,
        slot: int,
        from_h: int,
        from_m: int,
        wire_to_h: int,
        wire_to_m: int,
        reset_remaining: bool,
    ) -> bool:
        await self.async_execute_set_weekly_timer(
            coordinator,
            spec,
            target_days,
            action=action,
            slot=slot,
            from_h=from_h,
            from_m=from_m,
            wire_to_h=wire_to_h,
            wire_to_m=wire_to_m,
            reset_remaining=reset_remaining,
        )
        return True

    async def async_execute_set_weekly_timer(
        self,
        coordinator: SaunierGeniaCoordinator,
        spec: TimeProgramSpec,
        target_days: list[str],
        *,
        action: str,
        slot: int,
        from_h: int,
        from_m: int,
        wire_to_h: int,
        wire_to_m: int,
        reset_remaining: bool,
    ) -> None:
        """Execute a validated b5 24 set/delete/clear weekly timer update atomically per day."""
        wire = self.wire_prefix(spec.program)
        async with coordinator.timer_write_lock:
            plans: list[tuple[str, str, str, list[ParsedTimeSlot]]] = []
            for day_name in target_days:
                msg_name = f"{wire}_{day_name}"
                if action == "clear":
                    plans.append((day_name, msg_name, encode_b524_day_payload([]), []))
                    continue

                if action == "set" and slot == 1 and reset_remaining:
                    new_slot = ParsedTimeSlot(
                        from_hour=from_h,
                        from_min=from_m,
                        to_hour=wire_to_h,
                        to_min=wire_to_m,
                        temperature=None,
                    )
                    plans.append(
                        (
                            day_name,
                            msg_name,
                            encode_b524_day_payload([new_slot]),
                            [new_slot],
                        )
                    )
                    continue

                # Always force-read the day from the controller when the bus is operational
                # so stale cached schedules never overwrite changes made on the wall unit/app.
                existing: list[ParsedTimeSlot] | None = None
                if not _is_bus_explicitly_offline(coordinator):
                    fetched = await _async_force_read_controller_message(
                        coordinator, msg_name
                    )
                    existing = decode_b524_day_message(fetched)
                if existing is None:
                    raise HomeAssistantError(
                        f"Cannot modify schedule for {day_name}: failed to read current "
                        f"schedule ({msg_name}) from controller. Wait for eBUS telemetry, "
                        "or pass 'reset_remaining: true' with slot 1 to overwrite "
                        "the schedule without reading existing slots."
                    )

                if action == "delete":
                    if not existing or slot > len(existing):
                        _LOGGER.debug(
                            "Skipping %s slot %d deletion on %s (active_count=%d)",
                            wire,
                            slot,
                            day_name,
                            len(existing),
                        )
                        continue
                    remaining = [
                        s for idx, s in enumerate(existing, start=1) if idx != slot
                    ]
                    plans.append(
                        (
                            day_name,
                            msg_name,
                            encode_b524_day_payload(remaining),
                            remaining,
                        )
                    )
                    continue

                # action == "set"
                if slot > len(existing) + 1:
                    raise HomeAssistantError(
                        f"Cannot write slot {slot} on {day_name}: only "
                        f"{len(existing)} slot(s) are currently active. "
                        f"Fill slot {len(existing) + 1} first."
                    )

                new_slot = ParsedTimeSlot(
                    from_hour=from_h,
                    from_min=from_m,
                    to_hour=wire_to_h,
                    to_min=wire_to_m,
                    temperature=None,
                )
                if reset_remaining:
                    updated = [*existing[: slot - 1], new_slot]
                else:
                    updated = list(existing)
                    if slot <= len(updated):
                        updated[slot - 1] = new_slot
                    else:
                        updated.append(new_slot)

                for idx in range(len(updated) - 1):
                    slot_a = updated[idx]
                    slot_b = updated[idx + 1]
                    if slot_b.start_minutes < slot_a.end_minutes:
                        raise HomeAssistantError(
                            f"Slot {idx + 2} ({slot_b.start_str} - {slot_b.end_str}) "
                            f"overlaps with slot {idx + 1} ({slot_a.start_str} - {slot_a.end_str}) "
                            f"on {day_name}. Slots must be in chronological order without overlapping."
                        )

                plans.append(
                    (day_name, msg_name, encode_b524_day_payload(updated), updated)
                )

            applied_days: list[str] = []
            for idx, (day_name, msg_name, payload, _expected_slots) in enumerate(plans):
                try:
                    if idx > 0:
                        await asyncio.sleep(WRITE_PACING_SECONDS)
                    write_ok = await coordinator.async_write_parameter(
                        CIRCUIT_BASS3, msg_name, payload
                    )
                    if write_ok is False:
                        applied_note = (
                            f" (already written: {', '.join(applied_days)})"
                            if applied_days
                            else ""
                        )
                        raise HomeAssistantError(
                            f"eBUSd failed to write {msg_name} after retries "
                            f"(bus communication error){applied_note}."
                        )
                    applied_days.append(day_name.lower())
                except HomeAssistantError as err:
                    if applied_days and "already written:" not in str(err):
                        raise HomeAssistantError(
                            f"Failed to complete weekly timer write on {day_name}: "
                            f"{err} (already written: {', '.join(applied_days)})"
                        ) from err
                    raise
                except Exception as err:
                    applied_note = (
                        f" (already written: {', '.join(applied_days)})"
                        if applied_days
                        else ""
                    )
                    raise HomeAssistantError(
                        f"Failed to complete weekly timer write on {day_name}: {err}{applied_note}"
                    ) from err

            if plans:
                await asyncio.sleep(READBACK_SETTLE_SECONDS)
                sent_note = (
                    f" (all days already sent to controller: {', '.join(applied_days)})"
                    if len(applied_days) > 1
                    else ""
                )
                for idx, (day_name, msg_name, _payload, expected_slots) in enumerate(
                    plans
                ):
                    if idx > 0:
                        await asyncio.sleep(READBACK_STEP_DELAY_SECONDS)
                    fetched = await _async_force_read_controller_message(
                        coordinator, msg_name
                    )
                    actual_slots = decode_b524_day_message(fetched)
                    if actual_slots is None:
                        raise HomeAssistantError(
                            f"Write confirmation failed: could not read back {msg_name} from controller{sent_note}."
                        )
                    if len(actual_slots) != len(expected_slots) or any(
                        a.start_minutes != e.start_minutes
                        or a.end_minutes != e.end_minutes
                        for a, e in zip(actual_slots, expected_slots, strict=True)
                    ):
                        expected_dicts = [
                            s.to_response_dict(include_temperature=False)
                            for s in expected_slots
                        ]
                        actual_dicts = [
                            s.to_response_dict(include_temperature=False)
                            for s in actual_slots
                        ]
                        raise HomeAssistantError(
                            f"Write verification mismatch for {spec.program} on {day_name.lower()}: "
                            f"expected {expected_dicts}, controller reports {actual_dicts}{sent_note}."
                        )


B555_SCHEDULE_BACKEND = B555ScheduleBackend()
B524_SCHEDULE_BACKEND = B524ScheduleBackend()

_SCHEDULE_BACKENDS: Mapping[str, ScheduleBackend] = {
    "b555": B555_SCHEDULE_BACKEND,
    "b524": B524_SCHEDULE_BACKEND,
}


def get_schedule_backend(
    coordinator_or_profile: SaunierGeniaCoordinator | ControllerProfile | Any,
) -> ScheduleBackend:
    """Resolve the ScheduleBackend for a coordinator or ControllerProfile."""
    profile = (
        coordinator_or_profile
        if isinstance(coordinator_or_profile, ControllerProfile)
        else get_coordinator_profile(coordinator_or_profile)
    )
    return _SCHEDULE_BACKENDS.get(profile.schedule_protocol, B555_SCHEDULE_BACKEND)


async def async_handle_read_time_program(
    hass: HomeAssistant,
    program: str,
    *,
    entry_id: str | None = None,
) -> ServiceResponse:
    """Handle arotherm_genia_ebusd.read_time_program service call."""
    spec = resolve_time_program_spec(program)
    coordinator = _resolve_coordinator(hass, entry_id)
    profile = get_coordinator_profile(coordinator)
    schedule_block_reason = profile.get_schedule_service_block_reason(
        spec.circuit_type, is_write=False
    )
    if schedule_block_reason is not None:
        raise HomeAssistantError(schedule_block_reason)
    if spec.min_zone > getattr(coordinator, "heating_circuits", 1):
        raise HomeAssistantError(
            f"Program '{spec.program}' is not available on this controller."
        )

    backend = get_schedule_backend(profile)
    return await backend.async_read_program(coordinator, spec)


async def async_handle_write_time_program(
    hass: HomeAssistant,
    program: str,
    days: list[str],
    slots: list[dict[str, Any]],
    *,
    entry_id: str | None = None,
) -> ServiceResponse:
    """Handle arotherm_genia_ebusd.write_time_program service call with bus read-back."""
    spec = resolve_time_program_spec(program)
    target_days = validate_days(days)
    coordinator = _resolve_coordinator(hass, entry_id)
    profile = get_coordinator_profile(coordinator)
    timer_block_reason = profile.get_schedule_service_block_reason(
        spec.circuit_type, is_write=True
    )
    if timer_block_reason is not None:
        raise HomeAssistantError(timer_block_reason)
    if spec.min_zone > getattr(coordinator, "heating_circuits", 1):
        raise HomeAssistantError(
            f"Program '{spec.program}' is not available on this controller."
        )

    backend = get_schedule_backend(profile)
    return await backend.async_write_program(coordinator, spec, target_days, slots)
