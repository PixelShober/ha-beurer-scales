"""A caught-up reading goes into its sensors' statistics for its own hour (ADR 0012)."""

from datetime import timedelta
from typing import Any
from unittest.mock import patch

from homeassistant.core import HomeAssistant
from homeassistant.util import dt as dt_util

from .test_reading_policy import reading
from .test_sync import local_now
from .test_unrecognised_weigh_in import setup_anna

IMPORT = "homeassistant.components.recorder.statistics.async_import_statistics"


async def test_a_caught_up_reading_is_imported_for_its_hour(
    hass: HomeAssistant,
) -> None:
    entry = await setup_anna(hass)
    coordinator = entry.runtime_data
    hass.config.components.add("recorder")
    now = local_now()
    before = reading(at=now - timedelta(days=2))
    missed = reading(at=now - timedelta(days=1, minutes=13))
    calls: list[tuple[Any, Any]] = []

    with patch(IMPORT, side_effect=lambda _h, meta, stats: calls.append((meta, stats))):
        coordinator.async_process_readings(
            2, [before], dt_util.now() - timedelta(days=2)
        )
        assert calls == []  # fresh when it was synced: no import
        coordinator.async_process_readings(2, [missed], dt_util.now())

    by_id = {meta["statistic_id"]: (meta, stats) for meta, stats in calls}
    weight_meta, [weight_stat] = by_id["sensor.anna_weight"]
    assert weight_meta["unit_class"] == "mass"
    assert weight_meta["source"] == "recorder"
    assert weight_stat["mean"] == weight_stat["min"] == weight_stat["max"] == 78.4
    expected = dt_util.as_utc(
        missed.timestamp.replace(tzinfo=dt_util.get_default_time_zone())  # type: ignore[union-attr]
    ).replace(minute=0, second=0, microsecond=0)
    assert weight_stat["start"] == expected
    fat_meta, [fat_stat] = by_id["sensor.anna_body_fat"]
    assert fat_meta["unit_class"] == "unitless"
    assert fat_stat["mean"] == 18.4
    bmr_meta, _ = by_id["sensor.anna_basal_metabolic_rate"]
    assert bmr_meta["unit_class"] == "energy"


async def test_no_import_without_the_recorder(hass: HomeAssistant) -> None:
    entry = await setup_anna(hass)
    now = local_now()
    with patch(IMPORT) as imported:
        entry.runtime_data.async_process_readings(
            2, [reading(at=now - timedelta(days=2))], dt_util.now() - timedelta(days=2)
        )
        entry.runtime_data.async_process_readings(
            2, [reading(at=now - timedelta(days=1))], dt_util.now()
        )
    imported.assert_not_called()
