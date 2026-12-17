"""Long-term statistics for caught-up readings (ADR 0012).

HA can't back-date an entity's state, so a reading caught up a day late shows
with the sync's time in the state history. Its sensors' long-term statistics
can be corrected, though: the reading's values are imported for the hour it was
taken, so statistics graphs and the energy-style charts put it on the right day.
"""

import logging
from collections.abc import Mapping
from datetime import datetime

from homeassistant.components.sensor.const import UNIT_CONVERTERS
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers import entity_registry as er
from homeassistant.util import dt as dt_util

from .const import DOMAIN, scale_user_id

_LOGGER = logging.getLogger(__name__)

WEIGHT_KEY = "weight"


@callback
def async_import_reading_statistics(
    hass: HomeAssistant,
    address: str,
    slot: int,
    taken: datetime,
    values: Mapping[str, float],
) -> int:
    """Import one reading's values as the hourly statistics of its hour.

    `taken` is the scale's local time without a time zone; `values` maps a
    sensor key (`weight` or a metric) to its value. Sensors that are missing,
    disabled or without a state are skipped. Returns how many were imported.
    """
    if "recorder" not in hass.config.components:
        return 0
    # Imported here: the recorder is only an after-dependency.
    from homeassistant.components.recorder.models import (  # noqa: PLC0415
        StatisticMeanType,
        StatisticMetaData,
    )
    from homeassistant.components.recorder.statistics import (  # noqa: PLC0415
        STATISTIC_UNIT_TO_UNIT_CONVERTER,
        async_import_statistics,
    )

    def unit_class(device_class: str | None, unit: str | None) -> str | None:
        # As the recorder's sensor platform derives it, so the imported
        # metadata matches what it compiles: `%` is "unitless", kcal "energy".
        if (
            device_class
            and (converter := UNIT_CONVERTERS.get(device_class))
            and unit in converter.VALID_UNITS
        ):
            return converter.UNIT_CLASS
        if converter := STATISTIC_UNIT_TO_UNIT_CONVERTER.get(unit):
            return converter.UNIT_CLASS
        return None

    registry = er.async_get(hass)
    start = dt_util.as_utc(
        taken.replace(tzinfo=dt_util.get_default_time_zone())
    ).replace(minute=0, second=0, microsecond=0)
    prefix = scale_user_id(address, slot)
    imported = 0
    for key, value in values.items():
        entity_id = registry.async_get_entity_id("sensor", DOMAIN, f"{prefix}_{key}")
        if entity_id is None or (state := hass.states.get(entity_id)) is None:
            continue
        unit = state.attributes.get("unit_of_measurement")
        metadata = StatisticMetaData(
            mean_type=StatisticMeanType.ARITHMETIC,
            has_sum=False,
            name=None,
            source="recorder",
            statistic_id=entity_id,
            unit_class=unit_class(state.attributes.get("device_class"), unit),
            unit_of_measurement=unit,
        )
        value = float(value)
        async_import_statistics(
            hass,
            metadata,
            [{"start": start, "mean": value, "min": value, "max": value}],
        )
        imported += 1
    _LOGGER.debug(
        "Imported %s statistics of slot %s for %s", imported, slot, start.isoformat()
    )
    return imported
