"""EPEX Predictor API Client."""

from datetime import datetime, timedelta
import logging
from typing import List, Optional

import aiohttp

from ...common import Marketprice
from ...const import UOM_EUR_PER_KWH

_LOGGER = logging.getLogger(__name__)


class EpexPredictorMarketprice(Marketprice):
    """Marketprice class for EPEX Predictor."""

    def __init__(
        self,
        data: dict,
        end_time: datetime,
        known_until: Optional[datetime] = None,
    ):
        self._start_time = datetime.fromisoformat(
            data["startsAt"].replace("Z", "+00:00")
        )

        self._end_time = end_time

        self._market_price_per_kwh = round(
            float(data["total"]), 6
        )

        self._unit = UOM_EUR_PER_KWH

        # Forecast classification
        self._is_forecast = (
            None if known_until is None
            else self._start_time > known_until
        )


class EpexPredictor:
    """EPEX Predictor market price provider."""

    URL = "https://epexpredictor.batzill.com/prices"

    MARKET_AREAS = (
        "DE", "AT", "BE", "FR", "NL",
        "SE1", "SE2", "SE3", "SE4",
        "DK1", "DK2", "ES", "PT",
    )

    SUPPORTED_DURATIONS = (15,)

    def __init__(
        self,
        market_area: str,
        duration: int,
        session: aiohttp.ClientSession,
    ):
        market_area = market_area.upper()

        if market_area not in self.MARKET_AREAS:
            raise ValueError(
                f"Unsupported market area: {market_area}"
            )

        if duration not in self.SUPPORTED_DURATIONS:
            raise ValueError(
                f"Unsupported duration: {duration}"
            )

        self._session = session
        self._market_area = market_area
        self._duration = duration
        self._marketdata = []
        self._known_until = None

    @property
    def name(self) -> str:
        return "EPEX Predictor"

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
    def marketdata(self) -> Listreturn self._marketdata

    @property
    def known_until(self) -> Optionalreturn self._known_until

    async def fetch(self):
        """Fetch market prices and forecasts."""

        data = await self._fetch_data()

        known_until = data.get("knownUntil")

        if known_until:
            known_until = datetime.fromisoformat(
                known_until.replace("Z", "+00:00")
            )

        marketdata = self._extract_marketdata(
            data["prices"],
            known_until,
        )

        self._marketdata = marketdata
        self._known_until = known_until

        _LOGGER.debug(
            "EPEX Predictor: Retrieved %d price intervals "
            "for region %s, known until %s",
            len(marketdata),
            self._market_area,
            known_until,
        )

    async def _fetch_data(self):
        """Retrieve data from EPEX Predictor."""

        params = {
            "region": self._market_area,
            "unit": "EUR_PER_KWH",
            "timezone": "UTC",
        }

        async with self._session.get(
            self.URL,
            params=params,
        ) as resp:
            resp.raise_for_status()
            return await resp.json()

    def _extract_marketdata(
        self,
        data: list,
        known_until: Optional[datetime],
    ) -> List"""Convert API entries to Marketprice objects."""

        entries = []

        sorted_data = sorted(
            data,
            key=lambda item: item["startsAt"],
        )

        for index, entry in enumerate(sorted_data):

            start_time = datetime.fromisoformat(
                entry["startsAt"].replace("Z", "+00:00")
            )

            if index + 1 < len(sorted_data):
                end_time = datetime.fromisoformat(
                    sorted_data[index + 1]["startsAt"].replace(
                        "Z", "+00:00"
                    )
                )
            else:
                end_time = start_time + timedelta(minutes=15)

            entries.append(
                EpexPredictorMarketprice(
                    entry,
                    end_time,
                    known_until,
                )
            )

        return entries
