import json
import os
import tempfile
import unittest
from datetime import date
from pathlib import Path
from urllib.parse import parse_qs, urlparse

import market_data
import session_store
from advisory import AdvisoryRequest, arrival_informed_forecast, build_advisory, forecast_price_series, selling_timing_signal
from channel_helpers import concise_hindi_reply, hindi_sell_hold_line


class FakeResponse:
    def __init__(self, body):
        self.body = json.dumps(body).encode()

    def __enter__(self):
        return self

    def __exit__(self, *_args):
        return False

    def read(self):
        return self.body


class MarketDataTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.old_env = {key: os.environ.get(key) for key in ("MARKET_DB_PATH", "MARKET_DATA_STORE", "UPSTASH_REDIS_REST_URL", "UPSTASH_REDIS_REST_TOKEN")}
        os.environ["MARKET_DB_PATH"] = str(Path(self.temp.name) / "market.sqlite")
        os.environ["MARKET_DATA_STORE"] = "sqlite"
        os.environ.pop("UPSTASH_REDIS_REST_URL", None)
        os.environ.pop("UPSTASH_REDIS_REST_TOKEN", None)

    def tearDown(self):
        for key, value in self.old_env.items():
            if value is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = value
        self.temp.cleanup()

    def test_normalizes_up_records_and_drops_out_of_scope_rows(self):
        row = {"State": "Uttar Pradesh", "District": "Barabanki", "Market": "Nawabganj", "Commodity": "Potato", "Variety": "Local", "Grade": "FAQ", "Arrival_Date": "02/12/2026", "Min_Price": "500", "Max_Price": "800", "Modal_Price": "650", "Arrival_Tonnes": "15.5"}
        normalized = market_data.normalize_record(row)
        self.assertEqual(normalized["crop_key"], "potato")
        self.assertEqual(normalized["arrival_date"], "2026-12-02")
        self.assertEqual(normalized["arrival_tonnes"], 15.5)
        self.assertIsNone(market_data.normalize_record({**row, "State": "Bihar"}))
        self.assertEqual(market_data.normalize_record({**row, "Commodity": "Tomato"})["crop_key"], "tomato")
        self.assertEqual(market_data.normalize_record({**row, "District": "Bareilly"})["district"], "Bareilly")

    def test_sync_filters_up_and_persists_validated_rows(self):
        rows = [{"State": "Uttar Pradesh", "District": "Barabanki", "Market": "Nawabganj", "Commodity": "Potato", "Arrival_Date": "02/12/2026", "Min_Price": "500", "Max_Price": "800", "Modal_Price": "650"}]
        requested = []

        def fetcher(request, timeout):
            requested.append(request)
            return FakeResponse({"records": rows})

        result = market_data.sync_agmarknet(fetcher=fetcher)
        self.assertEqual(result["records_saved"], 2)
        self.assertEqual(market_data.sync_status()["stored_up_records"], 1)
        self.assertEqual(requested[0].full_url, market_data.AGMARKNET_API_ROOT)
        self.assertEqual(json.loads(requested[0].data)["state"], [market_data.AGMARKNET_UP_STATE_ID])

    def test_http_error_is_sanitized_before_being_stored(self):
        from urllib.error import HTTPError
        def fetcher(request, timeout):
            raise HTTPError(request.full_url, 403, "Forbidden", {}, None)
        with self.assertRaisesRegex(RuntimeError, "HTTP 403"):
            market_data.sync_agmarknet(fetcher=fetcher)
        status = json.dumps(market_data.sync_status())
        self.assertIn("Agmarknet", status)

    def test_sync_can_import_a_bounded_historical_window(self):
        rows = [{"State": "Uttar Pradesh", "District": "Barabanki", "Market": "Nawabganj", "Commodity": "Potato", "Arrival_Date": "02/12/2025", "Min_Price": "500", "Max_Price": "800", "Modal_Price": "650"}]
        requested_dates = []

        def fetcher(request, timeout):
            requested_dates.append(json.loads(request.data)["date"])
            return FakeResponse({"records": rows})

        result = market_data.sync_agmarknet(fetcher=fetcher, lookback_days=3, through_date=date(2025, 12, 2))
        self.assertEqual(requested_dates, ["2025-12-02", "2025-12-01", "2025-11-30"])
        self.assertEqual(result["through_date"], "2025-12-02")

    def test_rejects_inconsistent_price_range(self):
        row = {"State": "Uttar Pradesh", "District": "Barabanki", "Market": "Nawabganj", "Commodity": "Potato", "Arrival_Date": "02/12/2026", "Min_Price": "800", "Max_Price": "500", "Modal_Price": "650"}
        with self.assertRaisesRegex(ValueError, "inconsistent"):
            market_data.normalize_record(row)

    def test_advisory_includes_only_matching_district_official_observations(self):
        rows = [{"State": "Uttar Pradesh", "District": "Kannuj", "Market": "Kannauj APMC", "Commodity": "Potato", "Arrival_Date": "03/12/2026", "Min_Price": "400", "Max_Price": "700", "Modal_Price": "550"}]
        market_data.sync_agmarknet(fetcher=lambda _request, timeout: FakeResponse({"records": rows}))
        request = AdvisoryRequest(crop="potato", qty_quintals=10, district="Kannauj")
        from unittest.mock import patch
        with patch("advisory.road_route_coordinates_km", return_value=0):
            advisory = build_advisory(request)
        self.assertEqual(len(advisory["official_market_prices"]), 1)
        self.assertEqual(advisory["official_market_prices"][0]["district"], "Kannauj")
        self.assertEqual(advisory["official_market_prices"][0]["modal_price_inr_per_quintal"], 550)
        self.assertEqual(len(advisory["official_price_comparisons"]), 1)
        comparison = advisory["official_price_comparisons"][0]
        self.assertEqual(comparison["market"], "Kannauj APMC")
        self.assertEqual(comparison["road_distance_km"], 0)
        self.assertIn("approximate bhuvan mandi pin", comparison["distance_basis"].lower())
        self.assertNotIn("estimated_net_inr", comparison)
        self.assertEqual(comparison["gross_revenue_inr"], 5500)
        self.assertIn("Configure transport", comparison["estimate_basis"])
        self.assertEqual(market_data.latest_market_prices("potato", "Barabanki"), [])

    def test_advisory_calculates_transport_and_net_from_configured_rate_card(self):
        rows = [{"State": "Uttar Pradesh", "District": "Kannuj", "Market": "Kannauj APMC", "Commodity": "Potato", "Arrival_Date": "03/12/2026", "Min_Price": "400", "Max_Price": "700", "Modal_Price": "550"}]
        market_data.sync_agmarknet(fetcher=lambda _request, timeout: FakeResponse({"records": rows}))
        from unittest.mock import patch
        with patch.dict(os.environ, {"TRANSPORT_SMALL_BASE_INR": "100", "TRANSPORT_SMALL_PER_KM_INR": "10"}, clear=False):
            with patch("advisory.road_route_coordinates_km", return_value=12.4):
                advisory = build_advisory(AdvisoryRequest(crop="potato", qty_quintals=10, district="Kannauj"))
        comparison = advisory["official_price_comparisons"][0]
        self.assertEqual(comparison["gross_revenue_inr"], 5500)
        self.assertEqual(comparison["estimated_transport_inr"], 220)
        self.assertEqual(comparison["estimated_net_inr"], 5280)
        self.assertIn("Configured transport", comparison["estimate_basis"])
        self.assertEqual(advisory["best_mandi"]["gross_revenue_inr"], 5500)
        self.assertEqual(advisory["best_mandi"]["transport_inr"], 220)
        self.assertEqual(advisory["best_mandi"]["net_take_home_inr"], 5280)

    def test_pilot_comparison_includes_official_rows_across_pilot_districts(self):
        rows = [
            {"State": "Uttar Pradesh", "District": district, "Market": f"{district} APMC", "Commodity": "Wheat", "Arrival_Date": "03/12/2026", "Min_Price": "2000", "Max_Price": "2600", "Modal_Price": str(price)}
            for district, price in (("Barabanki", 2400), ("Lucknow", 2500))
        ]
        market_data.sync_agmarknet(fetcher=lambda _request, timeout: FakeResponse({"records": rows}))
        from unittest.mock import patch
        with patch("advisory.road_route_coordinates_km", side_effect=lambda origin, dest: 0 if origin == dest else 35.5):
            advisory = build_advisory(AdvisoryRequest(crop="wheat", qty_quintals=20, district="Barabanki"))
        comparisons = advisory["official_price_comparisons"]
        self.assertEqual({row["district"] for row in comparisons}, {"Barabanki", "Lucknow"})
        self.assertEqual(comparisons[0]["district"], "Lucknow")
        self.assertEqual(comparisons[0]["road_distance_km"], 35.5)
        self.assertIn("Official gross only", comparisons[0]["estimate_basis"])

    def test_unavailable_route_does_not_fabricate_net_proceeds(self):
        rows = [{"State": "Uttar Pradesh", "District": "Barabanki", "Market": "Safdarganj APMC", "Commodity": "Potato", "Arrival_Date": "03/12/2026", "Min_Price": "500", "Max_Price": "800", "Modal_Price": "650"}]
        market_data.sync_agmarknet(fetcher=lambda _request, timeout: FakeResponse({"records": rows}))
        from unittest.mock import patch
        with patch("advisory.road_route_coordinates_km", return_value=None):
            advisory = build_advisory(AdvisoryRequest(crop="potato", qty_quintals=10, district="Barabanki"))
        self.assertEqual(advisory["official_price_comparisons"], [])
        self.assertIsNone(advisory["best_mandi"])
        self.assertEqual(advisory["recommendation"]["action"], "data_unavailable")

    def test_farmer_coordinates_route_to_curated_mandi_pin(self):
        rows = [{"State": "Uttar Pradesh", "District": "Barabanki", "Market": "Safdarganj APMC", "Commodity": "Potato", "Arrival_Date": "03/12/2026", "Min_Price": "500", "Max_Price": "800", "Modal_Price": "650"}]
        market_data.sync_agmarknet(fetcher=lambda _request, timeout: FakeResponse({"records": rows}))
        from unittest.mock import patch
        with patch("advisory.road_route_coordinates_km", return_value=13.2) as route:
            advisory = build_advisory(AdvisoryRequest(crop="potato", qty_quintals=10, district="Barabanki", origin_latitude=26.9, origin_longitude=81.35))
        comparison = advisory["official_price_comparisons"][0]
        self.assertEqual(comparison["road_distance_km"], 13.2)
        self.assertIn("Bhuvan mandi pin", comparison["distance_basis"])
        self.assertEqual(route.call_args.args[0], (81.35, 26.9))
        self.assertEqual(route.call_args.args[1], (81.353691, 26.905432))
        self.assertIn("used for this request only", advisory["official_comparison_basis"]["origin"])

    def test_farmer_coordinates_must_be_paired(self):
        with self.assertRaisesRegex(ValueError, "must be provided together"):
            AdvisoryRequest(crop="wheat", qty_quintals=3, district="Barabanki", origin_latitude=26.9)

    def test_msp_guardrail_returns_official_current_and_announced_rates(self):
        wheat = build_advisory(AdvisoryRequest(crop="wheat", qty_quintals=3, district="Barabanki"))["msp"]
        self.assertTrue(wheat["central_msp_eligible"])
        self.assertEqual(wheat["current"]["marketing_season"], "RMS 2026-27")
        self.assertEqual(wheat["current"]["rate_inr_per_quintal"], 2585)
        self.assertEqual(wheat["upcoming"]["marketing_season"], "RMS 2027-28")
        self.assertEqual(wheat["upcoming"]["rate_inr_per_quintal"], 2610)
        self.assertIn("not a guaranteed sale offer", wheat["procurement_status"])
        self.assertTrue(wheat["current"]["source_url"].startswith("https://www.pib.gov.in/"))

    def test_paddy_msp_includes_common_default_and_grade_a_rate(self):
        paddy = build_advisory(AdvisoryRequest(crop="paddy", qty_quintals=3, district="Barabanki"))["msp"]
        self.assertEqual(paddy["current"]["rate_inr_per_quintal"], 2441)
        self.assertEqual(paddy["alternate_grade"]["rate_inr_per_quintal"], 2461)
        self.assertEqual(paddy["current"]["marketing_season"], "KMS 2026-27")

    def test_non_msp_crop_does_not_receive_a_central_rate(self):
        msp = build_advisory(AdvisoryRequest(crop="potato", qty_quintals=3, district="Barabanki"))["msp"]
        self.assertFalse(msp["central_msp_eligible"])
        self.assertIsNone(msp["current"])
        self.assertIsNone(msp["upcoming"])

    def test_paddy_advisory_includes_dated_up_procurement_policy_not_live_claims(self):
        procurement = build_advisory(AdvisoryRequest(crop="paddy", qty_quintals=3, district="Varanasi"))["procurement"]
        self.assertTrue(procurement["program_available"])
        self.assertEqual(procurement["season"], "KMS 2026-27")
        self.assertEqual(procurement["reported_centres"], 5047)
        self.assertEqual(procurement["reported_on"], "2026-11-05")
        self.assertEqual(procurement["regional_windows"][0]["end"], "2027-02-15")
        self.assertEqual(procurement["regional_windows"][1]["end"], "2027-02-28")
        self.assertIn("not available in this prototype", procurement["district_center_status"])
        self.assertTrue(procurement["registration_url"].startswith("https://emandi.up.gov.in/"))

    def test_no_unverified_procurement_window_is_claimed_for_other_crops(self):
        procurement = build_advisory(AdvisoryRequest(crop="mustard", qty_quintals=3, district="Kannauj"))["procurement"]
        self.assertFalse(procurement["program_available"])
        self.assertEqual(procurement["regional_windows"], [])
        self.assertIsNone(procurement["reported_centres"])

    def test_market_history_endpoint_returns_only_imported_observations(self):
        from fastapi.testclient import TestClient
        from unittest.mock import patch
        import main
        rows = [
            {"arrival_date": "2026-12-01", "modal_price": 1200, "arrival_tonnes": None},
            {"arrival_date": "2026-12-02", "modal_price": 1300, "arrival_tonnes": 4.0},
        ]
        with patch("main.market_price_history", return_value=rows):
            response = TestClient(main.app).get("/api/v1/market/history?commodity=potato")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["series"], [
            {"reported_on": "2026-12-01", "modal_price_inr_per_quintal": 1200},
            {"reported_on": "2026-12-02", "modal_price_inr_per_quintal": 1300},
        ])
        self.assertFalse(response.json()["forecast_available"])
        self.assertEqual(TestClient(main.app).get("/api/v1/market/history?commodity=tomato").status_code, 200)

    def test_arrival_forecast_requires_enough_official_arrival_history(self):
        rows = [{"arrival_date": f"2026-12-{day:02d}", "modal_price": 1000 + day, "arrival_tonnes": 10 + day} for day in range(1, 10)]
        forecast = arrival_informed_forecast(rows)
        self.assertFalse(forecast["available"])
        self.assertIn("30 dated official reports", forecast["reason"])

    def test_arrival_forecast_uses_price_and_arrival_observations(self):
        arrivals = ([10, 15, 9, 18, 12, 21, 14, 23, 11, 19, 16, 25] * 3)[:30]
        rows = [
            {"arrival_date": f"2026-11-{index:02d}", "modal_price": 900 + 10 * index, "arrival_tonnes": arrival}
            for index, arrival in enumerate(arrivals, 1)
        ]
        forecast = arrival_informed_forecast(rows)
        self.assertTrue(forecast["available"])
        self.assertEqual(forecast["method"], "backtested_arrival_trend_ensemble")
        self.assertEqual(forecast["observations"], len(rows))
        self.assertIn("price_inr_per_quintal", forecast)
        self.assertIn("validated_mae_inr_per_quintal", forecast)

    def test_arrival_forecast_stays_hidden_when_backtest_cannot_beat_last_price(self):
        arrivals = ([10, 17, 8, 22, 12, 18, 9, 25, 13, 20, 11, 24, 15, 19, 7] * 2)[:30]
        rows = [
            {"arrival_date": f"2026-11-{index:02d}", "modal_price": 1000, "arrival_tonnes": arrival}
            for index, arrival in enumerate(arrivals, 1)
        ]
        forecast = arrival_informed_forecast(rows)
        self.assertFalse(forecast["available"])
        self.assertIn("stable enough", forecast["reason"])

    def test_timing_signal_requires_a_validated_three_or_four_day_gain(self):
        from unittest.mock import patch
        rows = [{"arrival_date": "2026-12-06", "modal_price": 1000}]
        projections = [{
            "forecast_for": "2026-12-09",
            "modal_price_inr_per_quintal": 1040,
            "range_inr_per_quintal": {"low": 1000, "high": 1080},
            "confidence": "moderate", "method": "backtested_arrival_trend_ensemble",
        }, {
            "forecast_for": "2026-12-10", "modal_price_inr_per_quintal": 1030,
            "range_inr_per_quintal": {"low": 990, "high": 1070},
            "confidence": "moderate", "method": "backtested_arrival_trend_ensemble",
        }]
        with patch("advisory.forecast_price_series", return_value=projections):
            signal = selling_timing_signal(rows, crop="wheat", cold_storage=False)
        self.assertEqual(signal["action"], "consider_wait")
        self.assertEqual(signal["best_after_days"], 3)
        self.assertEqual(signal["forecast_price_inr_per_quintal"], 1040)

    def test_timing_signal_sells_when_no_three_day_projection_is_above_today(self):
        from unittest.mock import patch
        rows = [{"arrival_date": "2026-12-06", "modal_price": 1000}]
        projections = [{
            "forecast_for": "2026-12-07", "modal_price_inr_per_quintal": 1000,
            "range_inr_per_quintal": {"low": 980, "high": 1020},
            "confidence": "low", "method": "recent_official_price_trend",
        }]
        with patch("advisory.forecast_price_series", return_value=projections):
            signal = selling_timing_signal(rows, crop="bajra", cold_storage=False)
        self.assertEqual(signal["action"], "no_supported_reason_to_wait")

    def test_forecast_plot_series_uses_only_validated_daily_predictions(self):
        from unittest.mock import patch
        rows = [{"arrival_date": "2026-12-06", "modal_price": 1000}]
        def candidate(horizon_days):
            return {
                "available": True, "confidence": "moderate", "horizon_days": horizon_days,
                "as_of": "2026-12-06", "price_inr_per_quintal": 1000 + 10 * horizon_days,
                "range_inr_per_quintal": {"low": 980, "high": 1080}, "method": "backtested_arrival_trend_ensemble",
            }
        with patch("advisory.arrival_informed_forecast", side_effect=lambda _rows, horizon_days: candidate(horizon_days)):
            series = forecast_price_series(rows, horizon_days=3)
        self.assertEqual([item["forecast_for"] for item in series], ["2026-12-07", "2026-12-08", "2026-12-09"])
        self.assertEqual(series[-1]["modal_price_inr_per_quintal"], 1030)

    def test_forecast_plot_series_can_use_recent_consecutive_prices_only(self):
        rows = [
            {"arrival_date": f"2026-12-{day:02d}", "modal_price": 1000 + day * 10}
            for day in range(1, 13)
        ]
        series = forecast_price_series(rows, horizon_days=3)
        self.assertEqual(len(series), 3)
        self.assertEqual(series[0]["method"], "recent_official_price_trend")
        self.assertEqual(series[0]["confidence"], "low")

    def test_channel_reply_speaks_the_validated_wait_window_after_the_mandi_quote(self):
        advisory = {
            "slots": {"crop_label": "Gehu"},
            "recommendation": {"action": "consider_wait_with_recheck"},
            "best_mandi": {
                "reported_at": "2026-12-06", "name": "Lucknow APMC, Lucknow",
                "modal_price_inr_per_quintal": 2500,
            },
            "selling_timing": {
                "action": "consider_wait", "best_after_days": 3,
                "forecast_price_inr_per_quintal": 2600, "expected_change_pct": 4.0,
            },
        }
        reply = concise_hindi_reply(advisory)
        self.assertIn("Lucknow APMC", reply)
        self.assertIn("3 दिन", reply)
        self.assertIn("पक्का भाव नहीं", reply)

    def test_hindi_timing_line_makes_sell_today_explicit_when_wait_is_not_supported(self):
        reply = hindi_sell_hold_line({"action": "no_supported_reason_to_wait"})
        self.assertIn("आज बेचने का संकेत", reply)
        self.assertIn("फसल रोकने की जरूरत नहीं", reply)

    def test_hindi_timing_line_does_not_invent_a_sell_or_hold_call_without_a_validated_signal(self):
        reply = hindi_sell_hold_line({"action": "unavailable"})
        self.assertIn("कोई पुष्ट संकेत उपलब्ध नहीं", reply)
        self.assertIn("आज का खरीदार भाव", reply)

    def test_scheme_endpoint_returns_the_official_source_payload(self):
        from fastapi.testclient import TestClient
        from unittest.mock import patch
        import main
        payload = {"available": True, "source_url": "https://agridarshan.up.gov.in/", "schemes": [{"title": "Official scheme", "summary": "", "url": "https://agridarshan.up.gov.in/"}]}
        with patch("main.official_schemes", return_value=payload) as fetch:
            response = TestClient(main.app).get("/api/v1/govt/schemes?crop=wheat&district=Barabanki")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["schemes"][0]["title"], "Official scheme")
        fetch.assert_called_once_with(crop="wheat", district="Barabanki")

    def test_channel_reply_skips_optional_scheme_network_lookup(self):
        from unittest.mock import patch
        import main
        options = {"crops": [{"key": "potato", "label": "Potato"}], "districts": [{"key": "Barabanki", "label": "Barabanki"}]}
        advisory = {"slots": {"crop_label": "Aloo"}, "best_mandi": None, "recommendation": {"reason": "No report"}}
        with patch("main.market_options", return_value=options), \
             patch("main.build_advisory", return_value=advisory) as build, \
             patch("main.concise_hindi_reply", return_value="उत्तर"):
            self.assertEqual(main._channel_reply("5 quintal potato Barabanki", channel="ivr"), "उत्तर")
        self.assertFalse(build.call_args.kwargs["include_schemes"])

    def test_browser_speech_slot_endpoint_uses_the_shared_hinglish_extractor(self):
        from fastapi.testclient import TestClient
        from unittest.mock import patch
        import main
        options = {
            "crops": [{"key": "onion", "label": "Onion"}],
            "districts": [{"key": "Mahoba", "label": "Mahoba"}],
        }
        with patch("main.market_options", return_value=options):
            response = TestClient(main.app).post(
                "/api/v1/advisory/extract-slots",
                json={"text": "Mere pass 10 quintal pyaaz hai mahoba mein"},
            )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(
            response.json()["slots"],
            {"crop": "onion", "qty_quintals": 10, "district": "Mahoba"},
        )

    def test_distress_endpoint_only_flags_imported_prices_below_official_msp(self):
        from fastapi.testclient import TestClient
        from unittest.mock import patch
        import main
        rows = [
            {"district": "Barabanki", "market": "Verified Wheat Mandi", "modal_price_inr_per_quintal": 2000,
             "reported_on": "2026-12-02", "freshness": "fresh", "source": "Agmarknet"},
        ]
        with patch("main.latest_up_market_prices", side_effect=lambda crop, limit: rows if crop == "wheat" else []):
            response = TestClient(main.app).get("/api/v1/govt/distress?district=Barabanki")
        self.assertEqual(response.status_code, 200)
        alerts = response.json()["alerts"]
        self.assertEqual(len(alerts), 1)
        self.assertEqual(alerts[0]["market"], "Verified Wheat Mandi")
        self.assertEqual(alerts[0]["reference_floor_inr_per_quintal"], 2585)
        self.assertEqual(alerts[0]["source"], "Agmarknet")

    def test_bareilly_has_district_centroid_routing_fallback(self):
        from advisory import AdvisoryRequest, _nearest_official_reports
        from locations import DISTRICT_CENTERS
        self.assertIn("Bareilly", DISTRICT_CENTERS)
        rows = [{"district": "Badaun", "market": "Badayoun APMC", "commodity": "Potato", "reported_on": "2026-12-05", "freshness": "fresh", "modal_price_inr_per_quintal": 900, "source": "Agmarknet 2.0"}]
        reports = _nearest_official_reports(AdvisoryRequest(crop="potato", qty_quintals=5, district="Bareilly"), rows)
        self.assertEqual(reports[0]["district"], "Badaun")
        self.assertGreater(reports[0]["approx_distance_km"], 0)

    def test_location_endpoint_matches_lucknow_to_lucknow_district(self):
        from fastapi.testclient import TestClient
        import main

        response = TestClient(main.app).get(
            "/api/v1/spatial/nearest-district",
            params={"latitude": 26.846694, "longitude": 80.946166},
        )
        self.assertEqual(response.status_code, 200)
        body = response.json()
        self.assertEqual(body["district"], "Lucknow")
        self.assertLess(body["distance_km"], 10)

    def test_session_store_never_accepts_raw_transcripts(self):
        from fastapi.testclient import TestClient
        import main
        response = TestClient(main.app).post("/api/v1/sessions", json={"slots": {"transcript": "private voice text"}})
        self.assertEqual(response.status_code, 422)

    def test_session_store_returns_safe_unconfigured_status(self):
        previous_url = os.environ.pop("UPSTASH_REDIS_REST_URL", None)
        previous_token = os.environ.pop("UPSTASH_REDIS_REST_TOKEN", None)
        try:
            status = session_store.session_store_status()
            self.assertFalse(status["configured"])
            self.assertNotIn("token", status.get("reason", "").lower())
        finally:
            if previous_url is not None:
                os.environ["UPSTASH_REDIS_REST_URL"] = previous_url
            if previous_token is not None:
                os.environ["UPSTASH_REDIS_REST_TOKEN"] = previous_token

    def test_anonymized_signal_aggregates_do_not_include_farmer_identity_or_text(self):
        from unittest.mock import patch
        commands = []
        with patch("session_store._settings", return_value=("https://redis.example", "token", 1800)), \
             patch("session_store._analytics_ttl_seconds", return_value=86_400), \
             patch("session_store._command", side_effect=lambda command: commands.append(command)):
            session_store.record_anonymized_signal(
                channel="whatsapp",
                slots={"crop": "potato", "district": "Barabanki", "qty_quintals": 7, "transcript": "private"},
                complete=True,
            )
        serialized = json.dumps(commands)
        self.assertIn("channel:whatsapp", serialized)
        self.assertIn("crop:potato", serialized)
        self.assertIn("district:Barabanki", serialized)
        self.assertIn("quintals", serialized)
        self.assertNotIn("private", serialized)
        self.assertNotIn("transcript", serialized)

    def test_analytics_endpoint_returns_aggregate_only(self):
        from fastapi.testclient import TestClient
        from unittest.mock import patch
        import main
        summary = {"days": 7, "query_count": 4, "completed_query_count": 3, "incomplete_query_count": 1,
                   "requested_quintals": 25, "by_channel": {"web": 2}, "by_crop": {"potato": 4},
                   "by_district": {"Barabanki": 4}, "privacy": "Daily aggregates only."}
        with patch("main.anonymized_signal_summary", return_value=summary):
            response = TestClient(main.app).get("/api/v1/analytics/signals?days=7")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["query_count"], 4)
        self.assertNotIn("phone", json.dumps(response.json()).lower())

    def test_voice_synthesis_does_not_call_provider_when_text_is_invalid(self):
        from fastapi.testclient import TestClient
        import main
        response = TestClient(main.app).post("/api/v1/voice/synthesize", json={"text": ""})
        self.assertEqual(response.status_code, 422)

    def test_voice_request_uses_live_official_options_instead_of_fixed_keywords(self):
        from channel_helpers import extract_slots, missing_slots
        options = {
            "crops": [{"key": "onion", "label": "Onion"}, {"key": "sesamum", "label": "Sesamum"}],
            "districts": [{"key": "Badaun", "label": "Badaun"}, {"key": "Barabanki", "label": "Barabanki"}],
        }
        slots = extract_slots(
            "I have 5 quintals of onion in Budaun",
            crops=options["crops"], districts=options["districts"],
        )
        self.assertEqual(missing_slots(slots), [])
        self.assertEqual(slots, {"crop": "onion", "district": "Badaun", "qty_quintals": 5})
        self.assertEqual(
            extract_slots("I have 4 quintals of sesame in Barabanki", crops=options["crops"], districts=options["districts"]),
            {"crop": "sesamum", "district": "Barabanki", "qty_quintals": 4},
        )
        self.assertEqual(
            extract_slots("I have onion 5 in Badaun", crops=options["crops"], districts=options["districts"]),
            {"crop": "onion", "district": "Badaun", "qty_quintals": 5},
        )
        self.assertEqual(
            extract_slots("I have five quintals of onion in Badaun", crops=options["crops"], districts=options["districts"]),
            {"crop": "onion", "district": "Badaun", "qty_quintals": 5},
        )

    def test_hindi_crop_district_and_quantity_aliases_use_live_official_options(self):
        from channel_helpers import extract_slots, missing_slots
        options = {
            "crops": [{"key": "groundnut", "label": "Groundnut"}, {"key": "onion", "label": "Onion"}, {"key": "wheat", "label": "Wheat"}],
            "districts": [{"key": "Badaun", "label": "Badaun"}, {"key": "Barabanki", "label": "Barabanki"}, {"key": "Agra", "label": "Agra"}],
        }
        cases = (
            ("मेरे पास सैंतीस क्विंटल मूंगफली है बदायूँ में", {"crop": "groundnut", "district": "Badaun", "qty_quintals": 37}),
            ("mere paas saitees quintal mungfali hai badaun mein", {"crop": "groundnut", "district": "Badaun", "qty_quintals": 37}),
            ("मेरे पास पाँच क्विंटल प्याज़ है बाराबंकी में", {"crop": "onion", "district": "Barabanki", "qty_quintals": 5}),
            ("mere pass anthawan quintal gehun hai agra mein", {"crop": "wheat", "district": "Agra", "qty_quintals": 58}),
        )
        for spoken_request, expected in cases:
            slots = extract_slots(spoken_request, crops=options["crops"], districts=options["districts"])
            self.assertEqual(missing_slots(slots), [], spoken_request)
            self.assertEqual(slots, expected)

    def test_phone_translation_equivalents_are_matched_to_official_crops(self):
        from channel_helpers import extract_slots, missing_slots
        options = {"crops": [{"key": "jowar", "label": "Jowar"}], "districts": [{"key": "Etawah", "label": "Etawah"}]}
        slots = extract_slots("I have sixteen quintals of sorghum in Itawah", crops=options["crops"], districts=options["districts"])
        self.assertEqual(missing_slots(slots), [])
        self.assertEqual(slots, {"crop": "jowar", "district": "Etawah", "qty_quintals": 16})

    def test_whatsapp_context_merges_a_follow_up_quantity_without_saving_identity_or_text(self):
        from unittest.mock import patch
        import main
        options = {"crops": [{"key": "wheat", "label": "Wheat"}], "districts": [{"key": "Agra", "label": "Agra"}]}
        with patch("main.market_options", return_value=options), \
             patch("main.get_channel_context", return_value={"crop": "wheat", "district": "Agra"}), \
             patch("main.clear_channel_context"), \
             patch("main.build_advisory", return_value={"slots": {"crop_label": "Gehu"}, "recommendation": {"action": "data_unavailable"}}):
            reply = main._channel_reply("anthawan", channel="whatsapp", conversation_id="private-sender")
        self.assertIn("Gehu", reply)

    def test_bilingual_lexicon_covers_every_current_live_crop_and_district(self):
        from voice_lexicon import CROP_ALIASES, DISTRICT_ALIASES, HINDI_NUMBER_ALIASES
        current_crops = {"Bajra", "Barley", "Cotton", "Groundnut", "Jowar", "Jute", "Maize", "Masoor", "Moong", "Mustard", "Onion", "Paddy", "Potato", "Ragi", "Safflower", "Sesamum", "Soyabean", "Tomato", "Tur", "Urad", "Wheat"}
        current_districts = {"Agra", "Aligarh", "Ambedkarnagar", "Amethi", "Amroha", "Auraiya", "Ayodhya", "Azamgarh", "Badaun", "Baghpat", "Bahraich", "Ballia", "Balrampur", "Banda", "Barabanki", "Bareilly", "Basti", "Bhadohi(Sant Ravi Nagar)", "Bijnor", "Bulandshahar", "Chandauli", "Chitrakut", "Deoria", "Etah", "Etawah", "Farukhabad", "Fatehpur", "Firozabad", "Gautam Budh Nagar", "Ghaziabad", "Ghazipur", "Gonda", "Gorakhpur", "Hamirpur", "Hardoi", "Hathras", "Jalaun (Orai)", "Jaunpur", "Jhansi", "Kannauj", "Kanpur", "Kanpur Dehat", "Kasganj", "Kaushambi", "Khiri (Lakhimpur)", "Kushinagar", "Lakhimpur", "Lalitpur", "Lucknow", "Maharajganj", "Mahoba", "Mainpuri", "Mathura", "Mau(Maunathbhanjan)", "Meerut", "Mirzapur", "Muzaffarnagar", "Pillibhit", "Pratapgarh", "Prayagraj", "Raebarelli", "Rampur", "Saharanpur", "Sambhal", "Sant Kabir Nagar", "Shahjahanpur", "Shamli", "Shravasti", "Siddharth Nagar", "Sitapur", "Sonbhadra", "Unnao", "Varanasi"}
        self.assertEqual(set(CROP_ALIASES), current_crops)
        self.assertEqual(set(DISTRICT_ALIASES), current_districts)
        self.assertEqual(HINDI_NUMBER_ALIASES["सैंतीस"], 37)
        self.assertEqual(HINDI_NUMBER_ALIASES["saitees"], 37)
        self.assertEqual(HINDI_NUMBER_ALIASES["anthawan"], 58)

    def test_ivr_recording_uses_the_shared_live_options_reply_path(self):
        from fastapi.testclient import TestClient
        from unittest.mock import patch
        import main
        with patch("main._verify_twilio"), \
             patch("main._download_twilio_recording", return_value=b"short-audio"), \
             patch("main.transcribe_audio", return_value="I have 5 quintals of onion in Budaun"), \
             patch("main._channel_reply", return_value="प्याज के लिए दर्ज सरकारी भाव उपलब्ध है।") as reply:
            response = TestClient(main.app).post("/webhooks/twilio/voice/recording", data={"RecordingUrl": "https://recording.example/call"})
        self.assertEqual(response.status_code, 200)
        self.assertIn("दर्ज सरकारी भाव", response.text)
        reply.assert_called_once_with("I have 5 quintals of onion in Budaun", channel="ivr")

    def test_whatsapp_webhook_acknowledges_a_retry_without_sending_a_second_reply(self):
        """A Meta retry must never look like a new unsolicited farmer message."""
        import hashlib
        import hmac
        from fastapi.testclient import TestClient
        from unittest.mock import patch
        import main

        payload = {
            "entry": [{"changes": [{"value": {"messages": [{
                "id": "wamid.unique-message", "from": "15551234567", "type": "text",
                "text": {"body": "mere paas 4 quintal pyaz hai barabanki mein"},
            }]}}]}]
        }
        raw = json.dumps(payload).encode("utf-8")
        secret = "test-meta-app-secret"
        signature = "sha256=" + hmac.new(secret.encode(), raw, hashlib.sha256).hexdigest()
        previous_secret = os.environ.get("META_APP_SECRET")
        os.environ["META_APP_SECRET"] = secret
        try:
            with patch("main.claim_whatsapp_message", side_effect=["lease-one", None]), \
                 patch("main.complete_whatsapp_message", return_value=True), \
                 patch("main.send_text") as send_text:
                client = TestClient(main.app)
                first = client.post("/webhooks/whatsapp", content=raw, headers={"x-hub-signature-256": signature})
                retry = client.post("/webhooks/whatsapp", content=raw, headers={"x-hub-signature-256": signature})
            self.assertEqual(first.status_code, 200)
            self.assertEqual(retry.status_code, 200)
            self.assertEqual(send_text.call_count, 1)
        finally:
            if previous_secret is None:
                os.environ.pop("META_APP_SECRET", None)
            else:
                os.environ["META_APP_SECRET"] = previous_secret

    def test_whatsapp_dedupe_store_hashes_message_id_and_uses_an_atomic_claim(self):
        from unittest.mock import patch
        commands = []
        with patch("session_store._settings", return_value=("https://redis.example", "token", 1800)), \
             patch("session_store._command", side_effect=lambda command: commands.append(command) or "OK"):
            lease = session_store.claim_whatsapp_message("wamid.private-provider-id")
            session_store.complete_whatsapp_message("wamid.private-provider-id", lease)
        serialized = json.dumps(commands)
        self.assertNotIn("wamid.private-provider-id", serialized)
        self.assertIn("NX", serialized)
        self.assertIn("EVAL", serialized)


if __name__ == "__main__":
    unittest.main()
