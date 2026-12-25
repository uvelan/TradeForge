"""In-memory HTTP transport only. Exercise all eleven stdio tools without an app or credentials."""
import unittest
from unittest.mock import patch

import httpx
from scripts import research_mcp as m

RUN = "a" * 64
CLIENT = httpx.Client


def offline(request):
    raise httpx.ConnectError("offline", request=request)


def factory(response):
    return lambda **kwargs: CLIENT(transport=httpx.MockTransport(response), **kwargs)


class ResearchTools(unittest.TestCase):
    def test_offline_fails_closed(self):
        with patch.object(m.httpx, "Client", factory(offline)):
            for fn in (m.get_data_quality, m.scan_stocks):
                with self.assertRaises(httpx.ConnectError):
                    fn("NSE")
            for fn in (m.review_journal, m.get_risk_report, m.compare_models, m.get_fundamentals,
                       m.analyze_news, m.evaluate_strategy):
                with self.assertRaises(httpx.ConnectError):
                    fn("BSE", RUN)
                with self.assertRaises(ValueError):
                    fn("NSE", "../bad")
            with self.assertRaises(httpx.ConnectError):
                m.get_market_data("NSE", RUN, 0)
            with self.assertRaises(httpx.ConnectError):
                m.run_backtest("NSE", "UPSTOX", ["TEST"], "2025-01-01", "2025-01-02", [])
            with self.assertRaises(httpx.ConnectError):
                m.simulate_order("NSE", "UPSTOX", "TEST", "2025-01-01", 1, "SELL")

    def test_bounded_and_scoped(self):
        with patch.object(m.httpx, "Client", factory(lambda r: httpx.Response(200, content=b"x"*2000001))):
            with self.assertRaisesRegex(ValueError, "limit"):
                m.get_data_quality("BSE")
            with self.assertRaises(ValueError):
                m.get("OTHER", RUN)
            with self.assertRaises(ValueError):
                m.get("NSE", RUN, -1)
        def respond(req):
            self.assertEqual(req.method, "POST")
            self.assertEqual(req.url.params["direction"], "SELL")
            self.assertEqual(req.url.params["offset"], "50")
            return httpx.Response(200, json=dict(fills=[], count=50, truncated=False, limitations=[]))
        with patch.object(m.httpx, "Client", factory(respond)):
            result = m.simulate_order("NSE", "UPSTOX", "TEST", "2025-01-01", 1, "SELL", offset=50)
            self.assertFalse(result["order_authority"])
