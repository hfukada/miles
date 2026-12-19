"""The gate every Garmin request passes through (MILES_SOURCE=garmin).

Garmin publishes no rate limit for the Personal API and sends no allowance
headers, so unlike strava_budget there is no reserve to keep: garmin_client
paces requests (MIN_INTERVAL_S), and this gate handles the one signal Garmin
does give, a 429. A background gate waits RETRY_WAIT_S once and repeats the
request; a second 429 with no success since, or any 429 on an interactive
request, is final, recorded as the request's outcome, and raised as
GarminAllowanceLowError, which stops a pass the way Strava's reserve does.
"""

import time
from collections.abc import Callable
from datetime import datetime, timedelta
from typing import TypeVar

from . import http_client
from .errors import GarminAllowanceLowError, GarminHttpError

T = TypeVar("T")

RETRY_WAIT_S = 900


class Gate:
    def __init__(self, on_wait: Callable[[str], None] | None = None) -> None:
        self._on_wait = on_wait
        self._waited_for_429 = False

    def call(self, kind: str, request: Callable[[], T], *, interactive: bool = False) -> T:
        """Run the request; on a 429, wait once and repeat, or give up."""
        while True:
            try:
                result = request()
            except GarminHttpError as e:
                if e.status != 429:
                    raise
                if interactive or self._waited_for_429:
                    http_client.report_outcome("garmin", 429)
                    raise GarminAllowanceLowError(
                        "Garmin is throttling requests; try again later" if interactive
                        else f"Garmin answered 429 again after a {RETRY_WAIT_S // 60}-minute wait"
                    ) from None
                if self._on_wait is not None:
                    self._on_wait((datetime.now() + timedelta(seconds=RETRY_WAIT_S)).strftime("%H:%M"))
                time.sleep(RETRY_WAIT_S)
                self._waited_for_429 = True
            else:
                self._waited_for_429 = False
                return result
