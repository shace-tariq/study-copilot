"""SM-2 spaced repetition as a pure function.

Quality is 0 to 5; below 3 counts as forgotten. The UI offers four buttons:
Again = 1, Hard = 3, Good = 4, Easy = 5.
Original description: https://super-memory.com/english/ol/sm2.htm
"""
from dataclasses import dataclass
from datetime import date, timedelta

MIN_EASE = 1.3


@dataclass(frozen=True)
class Schedule:
    ease: float = 2.5
    interval_days: int = 0
    repetitions: int = 0


def sm2(s: Schedule, quality: int) -> Schedule:
    if not 0 <= quality <= 5:
        raise ValueError("quality must be 0..5")
    if quality < 3:  # forgotten: start the intervals over, keep the ease (as in the original)
        return Schedule(s.ease, 1, 0)
    interval = {0: 1, 1: 6}.get(s.repetitions, max(1, round(s.interval_days * s.ease)))
    miss = 5 - quality
    ease = max(MIN_EASE, s.ease + 0.1 - miss * (0.08 + miss * 0.02))
    return Schedule(round(ease, 4), interval, s.repetitions + 1)


def review(s: Schedule, due: date, today: date, quality: int) -> tuple[Schedule, date]:
    """Apply one review. A card seen before it is due keeps its schedule unless it was forgotten,

    so practising twice in one evening can't push a card weeks into the future.
    """
    if due > today and quality >= 3:
        return s, due
    new = sm2(s, quality)
    return new, today + timedelta(days=new.interval_days)
