"""Read the MapleFrogStudio monthly minute-bar CSV format."""

import csv
import re
from collections.abc import Iterator
from dataclasses import dataclass
from datetime import UTC, date, datetime
from decimal import Decimal, InvalidOperation
from functools import lru_cache
from operator import itemgetter
from typing import TextIO
from zoneinfo import ZoneInfo

EASTERN = ZoneInfo("America/New_York")
FILENAME = re.compile(r"([a-z]+)\d*-(\d{4}-\d{2}-\d{2})\.csv", re.IGNORECASE | re.ASCII)
TIMESTAMP = re.compile(
    r"\d{4}-\d{2}-\d{2}[ T]\d{2}:\d{2}(?::\d{2}(?:\.\d{1,6})?)?"
    r"(?:Z|[+-](?:[01]\d|2[0-3]):[0-5]\d)?",
    re.ASCII,
)
TICKER = re.compile(r"[A-Z0-9][A-Z0-9.^=+/_-]*", re.ASCII)
OHLCV_COLUMNS = ("Open", "High", "Low", "Close", "Volume")
REQUIRED = {"Datetime", "Ticker", *OHLCV_COLUMNS}


class FileError(ValueError):
    def __init__(self, message: str, line: int | None = None):
        super().__init__(message)
        self.line = line


@dataclass(frozen=True, slots=True)
class RejectedRow:
    line: int
    ticker: str | None
    timestamp: str | None
    minute: int | None
    reason: str


def file_identity(name: str) -> tuple[str, date]:
    match = FILENAME.fullmatch(name)
    if match is None:
        raise FileError("expected an exchange and collection date in the CSV filename")
    try:
        return match[1].upper(), date.fromisoformat(match[2])
    except ValueError:
        raise FileError("invalid collection date in the CSV filename") from None


@lru_cache(maxsize=32768)
def utc_minute(text: str) -> int:
    if not TIMESTAMP.fullmatch(text):
        raise ValueError("invalid Datetime: expected an ISO date and minute")
    try:
        moment = datetime.fromisoformat(text)
        if moment.second or moment.microsecond:
            raise ValueError("Datetime is not aligned to a minute")
        if moment.tzinfo is None:
            moment = moment.replace(tzinfo=EASTERN)
            if moment.utcoffset() != moment.replace(fold=1).utcoffset():
                raise ValueError("Datetime is ambiguous or nonexistent in Eastern time")
        utc = moment.astimezone(UTC)
        utc.astimezone(EASTERN)  # Reject dates outside the market timezone's representable range.
    except (OverflowError, ValueError) as error:
        raise ValueError(f"invalid Datetime: {error}") from None
    return int(utc.timestamp()) // 60


@lru_cache(maxsize=131072)
def _number(text: str, positive: bool) -> tuple[Decimal, str]:
    """Normalize repeated prices and volumes once, preserving their exact value."""
    number = Decimal(text)
    if not number.is_finite() or number < 0 or (positive and number == 0):
        raise ValueError
    return number, _encode_amount(number)


def _amount(text: str, column: str) -> tuple[Decimal, str]:
    positive = column != "Volume"
    try:
        return _number(text, positive)
    except InvalidOperation:
        raise ValueError(f"{column} is not a number") from None
    except ValueError:
        bound = "positive" if positive else "nonnegative"
        raise ValueError(f"{column} must be finite and {bound}") from None


def _encode_amount(value: Decimal) -> str:
    # Keep exact decimals without rounding through binary floats or the Decimal context.
    if not value:
        return "0"
    text = str(value)
    mantissa, separator, exponent = text.partition("E")
    if "." in mantissa:
        mantissa = mantissa.rstrip("0").rstrip(".")
    if separator or "." not in mantissa:
        digits = mantissa.replace(".", "")
        significant = digits.rstrip("0")
        if separator:
            places = len(mantissa.partition(".")[2])
            power = int(exponent) - places + len(digits) - len(significant)
        else:
            power = len(digits) - len(significant)
        return f"{significant}E{power}" if power else significant
    return mantissa


def _ohlcv(open_text: str, high_text: str, low_text: str, close_text: str, volume_text: str) -> str:
    opened, open_value = _amount(open_text, "Open")
    high, high_value = _amount(high_text, "High")
    low, low_value = _amount(low_text, "Low")
    close, close_value = _amount(close_text, "Close")
    _, volume_value = _amount(volume_text, "Volume")
    if not (low <= opened <= high and low <= close <= high):
        raise ValueError("OHLC prices are outside the low/high bounds")
    return ",".join((open_value, high_value, low_value, close_value, volume_value))


def read_rows(file: TextIO) -> Iterator[tuple[int, str, int, str] | RejectedRow]:
    """Yield (physical line, ticker, UTC minute, OHLCV), or a recoverable row error."""
    reader = csv.reader(file, strict=True)
    line = 1
    try:
        header = [item.strip() for item in next(reader, [])]
        if not REQUIRED.issubset(header) or len(set(header)) != len(header):
            raise FileError("missing required columns or repeated CSV header names", line)
        ticker_index = header.index("Ticker")
        timestamp_index = header.index("Datetime")
        prices = itemgetter(*(header.index(column) for column in OHLCV_COLUMNS))
        while True:
            line = reader.line_num + 1
            row = next(reader, None)
            if row is None:
                return
            if not row:  # Empty physical lines are not CSV records.
                continue
            ticker = row[ticker_index].strip().upper() if ticker_index < len(row) else ""
            timestamp = row[timestamp_index].strip() if timestamp_index < len(row) else ""
            minute = None
            try:
                minute = utc_minute(timestamp)
                if len(row) != len(header):
                    raise ValueError(f"expected {len(header)} columns, got {len(row)}")
                if not TICKER.fullmatch(ticker):
                    raise ValueError("invalid or missing Ticker")
                yield line, ticker, minute, _ohlcv(*prices(row))
            except ValueError as error:
                yield RejectedRow(line, ticker or None, timestamp or None, minute, str(error))
    except csv.Error as error:
        raise FileError(f"cannot read CSV: {error}", line) from None
    except UnicodeError as error:
        raise FileError(f"cannot decode CSV as UTF-8: {error}") from None
