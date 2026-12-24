"""EpexPredictor API client for ha_epex_spot."""

from datetime import datetime, timezone
import logging
from typing import List

import aiohttp

from ...common import Marketprice, average_marketdata
from ...const import (
    EPEXPREDICTOR_PUBLIC_URL,
    EPEXPREDICTOR_REGIONS,
    UOM_EUR_PER_KWH,
)

_LOGGER = logging.getLogger(__name__)


class EpexPredictor:
    """Client for the EpexPredictor forecast API."""

    MARKET_AREAS = EPEXPREDICTOR_REGIONS

    SUPPORTED_DURATIONS = (15, 60)

    def __init__(
        self,
        market_area: str,
        duration: int,
        server_url: str,
        session: aiohttp.ClientSession,
    ):
        self._session = session
        self._market_area = market_area
        self._duration = duration
        self._server_url = server_url.rstrip("/")
        self._marketdata: List[Marketprice] = []
        self._known_until: datetime | None = None

    @property
    def name(self) -> str:
        return "EpexPredictor"

    @property
    def market_area(self) -> str:
        return self._market_area

    @property
    def duration(self) -> int:
        return self._duration

    @property
    def currency(self) -> str:
        return "EUR"

    @property
    def marketdata(self) -> List[Marketprice]:
        return self._marketdata

    @property
    def known_until(self) -> datetime | None:
        return self._known_until

    async def fetch(self):
        """Fetch forecast data from EpexPredictor server."""
        data = await self._fetch_data()
        self._known_until = self._parse_known_until(data)
        self._marketdata = self._extract_marketdata(data)

    async def _fetch_data(self):
        """Perform HTTP GET to /prices endpoint."""
        params = {
            "region": self._market_area,
            "surcharge": 0,
            "taxPercent": 0,
            "unit": "EUR_PER_KWH",
            "hours": 120,
        }
        url = f"{self._server_url}/prices"
        _LOGGER.debug("Fetching EpexPredictor data from %s", url)
        async with self._session.get(url, params=params) as resp:
            resp.raise_for_status()
            return await resp.json()

    def _parse_known_until(self, data) -> datetime | None:
        """Extract knownUntil timestamp from response."""
        known_until_str = data.get("knownUntil")
        if known_until_str is None:
            return None
        try:
            return datetime.fromisoformat(known_until_str)
        except (ValueError, TypeError):
            _LOGGER.warning("Could not parse knownUntil: %s", known_until_str)
            return None

    def _extract_marketdata(self, data) -> List[Marketprice]:
        """Convert API response to Marketprice objects.

        Each price entry contains:
        - startsAt: ISO timestamp
        - total: price in EUR/kWh (already converted by the unit parameter)

        is_forecast is True when startsAt < knownUntil.
        """
        entries: List[Marketprice] = []
        now = datetime.now(timezone.utc)

        prices = data.get("prices", [])
        for price_entry in prices:
            starts_at = datetime.fromisoformat(price_entry["startsAt"])

            # Determine is_forecast: True if start_time is in the future
            # relative to knownUntil (meaning the price is not yet confirmed)
            is_forecast = self._is_forecast_entry(starts_at, now)

            duration = self._detect_duration(prices, price_entry)

            entries.append(
                Marketprice(
                    start_time=starts_at,
                    duration=duration,
                    price=round(float(price_entry["total"]), 6),
                    unit=UOM_EUR_PER_KWH,
                    is_forecast=is_forecast,
                )
            )

        # If duration doesn't match requested, average or compress
        if entries and self._duration != 15 and self._duration != 60:
            entries = average_marketdata(entries, self._duration)

        # Detect base duration and potentially average
        base_duration = self._detect_base_duration(entries)
        if base_duration != self._duration:
            entries = self._resample(entries, base_duration, self._duration)

        return entries

    def _is_forecast_entry(self, entry_start: datetime, now: datetime) -> bool:
        """Determine if an entry is a forecast.

        An entry is a forecast if its start_time is in the future
        (i.e., the price has not been confirmed by EPEX yet).
        We use knownUntil as the boundary: entries with start_time >= knownUntil
        are forecasts.
        """
        if self._known_until is not None:
            # Normalize to comparable (both should be tz-aware)
            if self._known_until.tzinfo is None:
                known_until = self._known_until.replace(tzinfo=timezone.utc)
            else:
                known_until = self._known_until

            if entry_start.tzinfo is None:
                entry_start = entry_start.replace(tzinfo=timezone.utc)

            return entry_start >= known_until

        # Fallback: compare with current time
        if entry_start.tzinfo is None:
            entry_start = entry_start.replace(tzinfo=timezone.utc)

        return entry_start > now

    def _detect_base_duration(self, entries: List[Marketprice]) -> int:
        """Detect the base duration from entries."""
        if len(entries) < 2:
            return self._duration
        delta = entries[1].start_time - entries[0].start_time
        minutes = int(delta.total_seconds() / 60)
        return minutes if minutes > 0 else self._duration

    def _resample(
        self, entries: List[Marketprice], from_duration: int, to_duration: int
    ) -> List[Marketprice]:
        """Resample entries from one duration to another."""
        if to_duration < from_duration:
            # Aggregate multiple entries into larger windows
            return average_marketdata(entries, to_duration)
        # If requesting finer resolution than available, return as-is
        return entries
