"""Dates of a storyboard: what a text writes of a date, and the moment Sparkth sets for it."""

# This file was generated with LLM assistance.

import re
from datetime import date, datetime, time
from zoneinfo import ZoneInfo

# The time Sparkth sets for a release date written without a time: the first minute of the day.
START_OF_DAY = time(0, 0)

# The time Sparkth sets for a due or end date written without a time: the last minute of the day.
END_OF_DAY = time(23, 59)

# The names of the months in order, in English.
_MONTH_NAMES = (
    "january",
    "february",
    "march",
    "april",
    "may",
    "june",
    "july",
    "august",
    "september",
    "october",
    "november",
    "december",
)

# A time written in 12-hour form, such as 11:59 PM, 11pm or 11.59 p.m.
_TWELVE_HOUR = re.compile(r"(?<![\d:.])(\d{1,2})(?:[:.](\d{2}))?\s*([ap])\.?m\b", re.IGNORECASE)

# A time written in 24-hour form, such as 23:59, that no am or pm follows.
_TWENTY_FOUR_HOUR = re.compile(r"(?<![\d:.])(\d{1,2}):(\d{2})(?!\d)(?!\s*[ap]\.?m\b)", re.IGNORECASE)

# The times a word names.
_WORD_TIMES = {"midnight": (0, 0), "noon": (12, 0)}

# A date written in numbers, such as 2026-03-01, 01/03/2026 or 3/1/2026.
_NUMERIC_DATE = re.compile(r"(?<!\d)(\d{1,4})[-/.](\d{1,2})[-/.](\d{1,4})(?!\d)")

# A day followed by the word that should be its month, such as 1 March or 1st of March.
_DAY_THEN_MONTH = re.compile(r"\b\d{1,2}(?:st|nd|rd|th)?\s+(?:of\s+)?([a-z]+)", re.IGNORECASE)

# A word that should be a month followed by its day, such as March 1 or Mar. 1st.
_MONTH_THEN_DAY = re.compile(r"\b([a-z]+)\.?\s+\d{1,2}(?:st|nd|rd|th)?\b", re.IGNORECASE)

_WORD = re.compile(r"[a-z]+")
_NUMBER = re.compile(r"(?<!\d)\d{1,4}(?!\d)")


def _is_time_of_day(hour: int, minute: int) -> bool:
    """Check whether an hour and a minute are a time on a 24-hour clock.

    Args:
        hour: The hour.
        minute: The minute.

    Returns:
        True when the hour is from 0 to 23 and the minute from 0 to 59.
    """
    return 0 <= hour <= 23 and 0 <= minute <= 59


def _get_times_written(text: str) -> set[tuple[int, int]]:
    """Get the hour and minute of each time a text writes, leaving out numbers that are not a time of day.

    Args:
        text: The text.

    Returns:
        The times, as the hour on a 24-hour clock and the minute.
    """
    times = {_WORD_TIMES[word] for word in _WORD.findall(text.lower()) if word in _WORD_TIMES}
    for hour, minute, meridiem in _TWELVE_HOUR.findall(text):
        clock = (int(hour) % 12 + (12 if meridiem.lower() == "p" else 0), int(minute or 0))
        if 1 <= int(hour) <= 12 and _is_time_of_day(*clock):
            times.add(clock)
    times.update(
        (int(hour), int(minute))
        for hour, minute in _TWENTY_FOUR_HOUR.findall(text)
        if _is_time_of_day(int(hour), int(minute))
    )
    return times


def _get_month_of_word_or_none(word: str) -> int | None:
    """Get the month a word names, written in full, abbreviated to three letters, or as `sept`.

    Args:
        word: The word, in lower case.

    Returns:
        The month from 1 to 12, or None when the word names none.
    """
    for month, name in enumerate(_MONTH_NAMES, start=1):
        if word in {name, name[:3]} or (month == 9 and word == "sept"):
            return month
    return None


def _get_months_written(text: str, year: int) -> set[int]:
    """Get the months a text writes, as a name, an abbreviation, or as a number in a date that holds the year.

    A numeric date that starts with the year is read as year, month, day. Any other numeric date may hold the month
    in either of its two other numbers.

    Args:
        text: The text.
        year: The year the date is in, to tell which numbers of a numeric date are not the year.

    Returns:
        The months, from 1 to 12.
    """
    months = {_get_month_of_word_or_none(word) for word in _WORD.findall(text.lower())}
    for match in _NUMERIC_DATE.findall(text):
        numbers = [int(number) for number in match]
        if len(match[0]) == 4:
            # A date in ISO form is read strictly as year, month, day.
            months.add(numbers[1] if numbers[0] == year and 1 <= numbers[1] <= 12 else None)
        elif year in numbers:
            numbers.remove(year)
            months.update(number for number in numbers if 1 <= number <= 12)
    return {month for month in months if month is not None}


def is_date_written(value: date, text: str) -> bool:
    """Check whether a text writes the year, the month and the day of a date.

    A number inside a time of day is not a day.

    Args:
        value: The date, or a date and time of which only the date is checked.
        text: The text.

    Returns:
        True when the text writes the year and the day as numbers and the month as a name or as a number.
    """
    times_removed = _TWENTY_FOUR_HOUR.sub(" ", _TWELVE_HOUR.sub(" ", text))
    numbers = {int(number) for number in _NUMBER.findall(times_removed)}
    return value.year in numbers and value.day in numbers and value.month in _get_months_written(text, value.year)


def is_time_written(value: date, text: str) -> bool:
    """Check whether a text writes the hour and the minute of a date's time.

    Args:
        value: The date, or a date and time.
        text: The text.

    Returns:
        True when the value has no time, or the text writes its hour and minute in 12-hour or 24-hour form.
    """
    return not isinstance(value, datetime) or (value.hour, value.minute) in _get_times_written(text)


def _count_dates_written(text: str) -> int:
    """Count the dates a text writes, in numbers or with the name of the month.

    Args:
        text: The text.

    Returns:
        The number of numeric dates and of dates written as a day and a month name.
    """
    words = [*_DAY_THEN_MONTH.findall(text), *_MONTH_THEN_DAY.findall(text)]
    named = sum(1 for word in words if _get_month_of_word_or_none(word.lower()) is not None)
    return len(_NUMERIC_DATE.findall(text)) + named


def get_only_time_written_or_none(value: date, text: str) -> time | None:
    """Get the one time a text writes, for a date that is given without a time.

    A text that writes more than one date does not tell which date the time belongs to.

    Args:
        value: The date, or a date and time.
        text: The text.

    Returns:
        The time when the value is a date alone and the text writes exactly one date and one time; otherwise None.
    """
    written = _get_times_written(text)
    if isinstance(value, datetime) or len(written) != 1 or _count_dates_written(text) != 1:
        return None
    hour, minute = next(iter(written))
    return time(hour, minute)


def get_zoned_date_or_none(value: date, time_of_day: time, time_zone: ZoneInfo | None) -> datetime | None:
    """Get the moment Sparkth sets for a date, with its time zone.

    - A date and time with a time zone is returned as written.
    - A date and time without one is read in the given zone, at the offset that zone has on that day.
    - A date alone gets the given time of day, read in the given zone.

    Args:
        value: The date, or a date and time.
        time_of_day: The time a date written without one gets.
        time_zone: The zone a value without one is read in, or None when it is not known.

    Returns:
        The moment with its offset, or None when it has no time zone and none is given.
    """
    moment = value if isinstance(value, datetime) else datetime.combine(value, time_of_day)
    if moment.tzinfo is not None:
        return moment
    if time_zone is None:
        return None
    return moment.replace(tzinfo=time_zone)
