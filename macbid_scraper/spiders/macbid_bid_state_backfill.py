from datetime import date, datetime
from pathlib import Path

from scrapy import Request, Spider
from scrapy.exceptions import CloseSpider
from scrapy.http import Response, TextResponse

from macbid_scraper.helpers import (
    current_utc_timestamp, 
    get_staging_lot_ids,
)

from macbid_scraper.items import LotBidStateItem
from config import BASE_URL

START_DATE = date(2026, 2, 1)
END_DATE = date(2026, 2, 28)

class MacbidBidStateBackfillSpider(Spider):

    name = "macbid_bid_state_backfill"

    allowed_domains = [
        BASE_URL.replace("https://", "")
    ]

    # Defines the scope of the collection run.
    start_date = START_DATE
    end_date = END_DATE

    # Henderson building only
    target_building_ids = {24}

    async def start(self):
        """Schedule bid state requests for all lots in a staging database."""

        database_path = (
            Path(
                "/Users/AmberRobbins/mac_win/"
                "pilot_01_db.sqlite"
            )
        )

        lot_ids = get_staging_lot_ids(database_path)
   
        for lot_id in lot_ids:
            yield Request(
                url=f"{BASE_URL}/map-bid/ddb/lot/{lot_id}",
                headers={"Authorization": "anonymous"},
                callback=self.parse_lot_bid_state,
                cb_kwargs={"expected_lot_id": lot_id},
                # Stop if the request wasn't authorized, the server 
                # refused it, or it is rate-limited.
                meta={"handle_httpstatus_list": [401, 403, 429]},
            )

    # ---------------------------------------------------------
    # PARSE_LOT_BID_STATE
    # ---------------------------------------------------------

    def parse_lot_bid_state(
        self,
        response: Response,
        expected_lot_id: int,
    ):
        """Convert one Endpoint 5 response into a staging item, to be 
        used for backfilling lot bid state data into the staging table.
        """

        if response.status in {401, 403, 429}:
            self.logger.error(
                "Stopping bid-state pilot | lot_id=%s | status=%s",
                expected_lot_id,
                response.status,
            )
            raise CloseSpider(reason=f"ep5_http_{response.status}")
        
        # An invalid response is cause for a warning and early return.
        if not isinstance(response, TextResponse) or response.status != 200:
            self.logger.warning(
                "Unusable bid-state response | lot_id=%s | status=%s",
                expected_lot_id,
                response.status,
            )
            return

        try:
            data = response.json()
        except ValueError:
            self.logger.warning("Invalid JSON | lot_id=%s", expected_lot_id)
            return

        # Mismatched lot ID is cause for a warning and early return.
        if (
            not isinstance(data, dict)
            or type(data.get("lot_id")) is not int
            or data["lot_id"] != expected_lot_id
        ):
            self.logger.warning("Lot ID mismatch | expected=%s", expected_lot_id)
            return

        raw_launch = data.get("date_launched")
        launch = None

        # May continue processing even if the launch time is invalid or 
        # missing, but will log a warning.
        if isinstance(raw_launch, str) and raw_launch.strip():
            try:
                parsed_launch = datetime.fromisoformat(raw_launch)
            except ValueError:
                pass
            else:
                if parsed_launch.utcoffset() is not None:
                    launch = raw_launch  # Preserve the valid source string.

        if launch is None:
            """
            self.logger.warning(
                "Saving bid state without a usable launch time | lot_id=%s",
                expected_lot_id,
            )
            """
        else:
            self.logger.info("Launch time is valid | lot_id=%s", expected_lot_id)

        # Derived field indicating whether the lot was an instant win
        # originates from the "winning_bid_id" field that cannot be
        # retained for user privacy reasons.
        winning_bid_id = data.get("winning_bid_id")

        is_instant_win = (
            int(winning_bid_id == "INSTANT_WIN")
            if isinstance(winning_bid_id, str) and winning_bid_id.strip()
            else None
        )

        yield LotBidStateItem(
            lot_id=expected_lot_id,
            response_collected_at_utc=current_utc_timestamp(),
            date_launched_source=launch,
            last_bid_time_source=data.get("last_bid_time"),
            lot_end_time_source=data.get("end_time"),
            watchers_count_source=data.get("watchers_count"),
            is_instant_win=is_instant_win,
        )