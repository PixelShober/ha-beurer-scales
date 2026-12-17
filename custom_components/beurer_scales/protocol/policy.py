"""The reading policy: which readings reach a scale user's entities.

A reading is fresh, a backlog reading (ADR 0005) or a guessed reading
(ADR 0006); only fresh readings are emitted. A reading seen before (same slot,
timestamp and weight) is dropped silently, whatever it was the first time, so
a re-delivery after an interrupted sync neither updates the entities twice nor
reports a discard twice.
"""

from collections import deque
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from enum import StrEnum

from .frames import FrameError
from .metrics import decode_custom1_frame, decode_measurement_status_frame
from .models import CUSTOM1_UUID, MEASUREMENT_STATUS_UUID, FrameKind, ScaleModel
from .readings import Reading

# Readings older than this, measured back from the sync start, are backlog.
BACKLOG_AGE = timedelta(minutes=5)
# A backlog reading newer than the scale user's newest fresh one was missed by
# a failed sync, not left over from before HA: it is caught up if it is at
# most this old (ADR 0012).
CATCH_UP_AGE = timedelta(days=7)
# How many readings the de-duplication log remembers.
LOG_SIZE = 100

# One log entry: slot, ISO timestamp, weight in kg.
type LogEntry = tuple[int, str, float]


class Discard(StrEnum):
    """Why a reading never reaches the entities."""

    BACKLOG = "backlog"
    GUESSED = "guessed"


@dataclass(frozen=True, slots=True)
class Discarded:
    """A reading the policy discarded, and why."""

    reading: Reading
    reason: Discard


@dataclass(slots=True)
class PolicyResult:
    """The readings of one sync, sorted by the policy; both lists oldest first."""

    fresh: list[Reading] = field(default_factory=list)
    discarded: list[Discarded] = field(default_factory=list)


def guessed(reading: Reading, model: ScaleModel) -> bool:
    """Whether the scale only guessed the slot (§9.4, §9.7).

    The BF450/BF451 flag a guess in custom1 byte 4, the BF990 in its FFF8
    measurement status frame; FFF5 is a heart-rate frame on other models
    (§5.4). A reading without the flagging frame, or with a malformed one,
    counts as not guessed.
    """
    try:
        if (CUSTOM1_UUID, FrameKind.CUSTOM1) in model.reading_frames:
            if (frame := reading.frames.get(CUSTOM1_UUID)) is not None:
                return decode_custom1_frame(frame).guessed
        status = (MEASUREMENT_STATUS_UUID, FrameKind.MEASUREMENT_STATUS)
        if status in model.reading_frames:
            if (frame := reading.frames.get(MEASUREMENT_STATUS_UUID)) is not None:
                return decode_measurement_status_frame(frame).guessed
    except FrameError:
        return False
    return False


def classify(
    reading: Reading,
    sync_start: datetime,
    model: ScaleModel,
    newest_fresh: datetime | None = None,
) -> Discard | None:
    """Why to discard a reading, or None if it is fresh.

    `sync_start` is on the scale's clock: local time without a time zone. A
    reading without a timestamp can't be dated and counts as fresh.
    `newest_fresh` is the newest reading of the slot that reached its
    entities before; a backlog reading after it is caught up (ADR 0012).
    """
    if reading.timestamp is not None and reading.timestamp < sync_start - BACKLOG_AGE:
        caught_up = (
            newest_fresh is not None
            and reading.timestamp > newest_fresh
            and reading.timestamp >= sync_start - CATCH_UP_AGE
        )
        if not caught_up:
            return Discard.BACKLOG
    if guessed(reading, model):
        return Discard.GUESSED
    return None


class ReadingPolicy:
    """Sorts each sync's readings and remembers the recent ones."""

    def __init__(
        self,
        log: Iterable[LogEntry] = (),
        *,
        model: ScaleModel,
        max_log: int = LOG_SIZE,
        newest_fresh: Mapping[int, str] | None = None,
    ):
        """Start from a log restored from storage, or an empty one, for a
        scale of `model`. `newest_fresh` maps a slot to the ISO timestamp of
        its newest fresh reading."""
        self._model = model
        self._log: deque[LogEntry] = deque(
            (_entry(*entry) for entry in log), maxlen=max_log
        )
        self._newest_fresh: dict[int, datetime] = {
            int(slot): datetime.fromisoformat(at)
            for slot, at in (newest_fresh or {}).items()
        }

    def apply(self, readings: Iterable[Reading], sync_start: datetime) -> PolicyResult:
        """Sort a sync's readings into fresh and discarded, dropping duplicates.

        Readings are handled oldest first, whatever order the scale sent them
        in (the BF990 sends the newest first, §9.7).
        """
        result = PolicyResult()
        for reading in sorted(readings, key=_age_order):
            # Without a timestamp, two readings of the same weight can't be
            # told apart; such a reading is never treated as a duplicate.
            if reading.timestamp is not None:
                key = _entry(
                    reading.slot, reading.timestamp.isoformat(), reading.weight_kg
                )
                if key in self._log:
                    continue
                self._log.append(key)
            newest = self._newest_fresh.get(reading.slot)
            reason = classify(reading, sync_start, self._model, newest)
            if reason is None:
                result.fresh.append(reading)
                if reading.timestamp is not None and (
                    newest is None or reading.timestamp > newest
                ):
                    self._newest_fresh[reading.slot] = reading.timestamp
            else:
                result.discarded.append(Discarded(reading, reason))
        return result

    def log(self) -> list[LogEntry]:
        """The log as plain data, oldest first, for storage."""
        return list(self._log)

    def newest_fresh(self) -> dict[str, str]:
        """Each slot's newest fresh reading time, as plain data for storage."""
        return {str(slot): at.isoformat() for slot, at in self._newest_fresh.items()}


def _age_order(reading: Reading) -> tuple[bool, datetime]:
    """Oldest first; readings without a timestamp last, in their order."""
    return (reading.timestamp is None, reading.timestamp or datetime.min)


def _entry(slot: int, timestamp: str, weight_kg: float) -> LogEntry:
    return (int(slot), str(timestamp), round(float(weight_kg), 3))
