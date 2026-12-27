"""
Unit tests for FredApiClient and FRED interest rate integration.
Tests URL formatting, mock JSON response parsing, fallback handling, and IRSTCI01KRM156N series retrieval.
"""

import io
import json
import unittest
import urllib.error
from unittest.mock import MagicMock, patch

from src.data_layer.fred_client import FredApiClient
from src.data_layer.global_market import GlobalMarketClient


class TestFredApiClient(unittest.TestCase):
    def setUp(self):
        self.api_key = "dummy_fred_api_key_12345"
        self.client = FredApiClient(api_key=self.api_key)

    def test_configuration(self):
        self.assertTrue(self.client.is_configured())

        empty_client = FredApiClient(api_key="")
        with patch.dict("os.environ", {}, clear=True):
            empty_client.api_key = ""
            self.assertFalse(empty_client.is_configured())

    @patch("urllib.request.urlopen")
    def test_fetch_series_observations_success(self, mock_urlopen):
        mock_response = MagicMock()
        mock_response.status = 200
        mock_payload = {
            "observations": [
                {"date": "2026-08-01", "value": "3.50"},
                {"date": "2026-08-02", "value": "3.55"},
                {"date": "2026-08-03", "value": "3.60"},
            ]
        }
        mock_response.read.return_value = json.dumps(mock_payload).encode("utf-8")
        mock_urlopen.return_value.__enter__.return_value = mock_response

        df = self.client.fetch_series_observations("IRSTCI01KRM156N", limit=5)
        self.assertFalse(df.empty)
        self.assertIn("value", df.columns)
        self.assertEqual(len(df), 3)

    @patch("urllib.request.urlopen")
    def test_get_latest_rate_korea_short_term(self, mock_urlopen):
        mock_response = MagicMock()
        mock_response.status = 200
        mock_payload = {
            "observations": [
                {"date": "2026-08-01", "value": "3.50"},
                {"date": "2026-08-02", "value": "3.55"},
            ]
        }
        mock_response.read.return_value = json.dumps(mock_payload).encode("utf-8")
        mock_urlopen.return_value.__enter__.return_value = mock_response

        snapshot = self.client.fetch_korea_short_term_rate()
        self.assertIsNotNone(snapshot)
        self.assertEqual(snapshot["series_id"], "IRSTCI01KRM156N")
        self.assertEqual(snapshot["name"], "Korea Short-Term Interest Rate")
        self.assertEqual(snapshot["value"], 3.55)
        self.assertAlmostEqual(snapshot["change_pct"], 1.43, places=2)

    @patch.object(FredApiClient, "is_configured", return_value=True)
    @patch.object(FredApiClient, "fetch_all_fred_indicators")
    def test_global_market_client_integration(self, mock_fetch_all, mock_is_configured):
        mock_fetch_all.return_value = {
            "IRSTCI01KRM156N": {
                "series_id": "IRSTCI01KRM156N",
                "name": "Korea Short-Term Interest Rate",
                "price": 3.55,
                "change_pct": 1.43,
                "timestamp": "2026-08-09T00:00:00",
            }
        }

        gm_client = GlobalMarketClient()
        macros = gm_client.get_all_macro_commodities()

        self.assertIn("IRSTCI01KRM156N", macros)
        self.assertEqual(macros["IRSTCI01KRM156N"]["price"], 3.55)
        self.assertEqual(macros["IRSTCI01KRM156N"]["name"], "Korea Short-Term Interest Rate")

    @patch("urllib.request.urlopen")
    def test_api_key_is_stripped_before_request(self, mock_urlopen):
        client = FredApiClient(api_key="  padded_key_abc123\n ")
        self.assertEqual(client.api_key, "padded_key_abc123")

        mock_response = MagicMock()
        mock_response.status = 200
        mock_response.read.return_value = json.dumps(
            {"observations": [{"date": "2026-08-03", "value": "3.60"}]}
        ).encode("utf-8")
        mock_urlopen.return_value.__enter__.return_value = mock_response

        df = client.fetch_series_observations("DGS10", limit=1)
        self.assertEqual(len(df), 1)
        req = mock_urlopen.call_args.args[0]
        self.assertIn("api_key=padded_key_abc123", req.full_url)
        self.assertNotIn("padded_key_abc123%0A", req.full_url)

    @patch("time.sleep")
    @patch("urllib.request.urlopen")
    def test_http_400_logs_sanitized_body_without_leaking_key(self, mock_urlopen, _mock_sleep):
        secret = "super_secret_fred_key_999"
        client = FredApiClient(api_key=secret)
        body = json.dumps(
            {"error_code": 400, "error_message": f"Bad Request. api_key={secret} is not registered."}
        ).encode("utf-8")

        def _raise_400(*_args, **_kwargs):
            raise urllib.error.HTTPError(
                url="https://api.stlouisfed.org/fred/series/observations",
                code=400,
                msg="Bad Request",
                hdrs=None,
                fp=io.BytesIO(body),
            )

        mock_urlopen.side_effect = _raise_400

        with self.assertLogs("src.data_layer.fred_client", level="WARNING") as cm:
            df = client.fetch_series_observations("DGS10", limit=1, max_retries=1)

        self.assertTrue(df.empty)
        joined = "\n".join(cm.output)
        self.assertIn("Bad Request", joined)
        self.assertIn("is not registered", joined)
        self.assertNotIn(secret, joined)
        self.assertIn("***", joined)


if __name__ == "__main__":
    unittest.main()
