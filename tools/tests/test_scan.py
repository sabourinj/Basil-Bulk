"""The paged product scan, against a Grocy-shaped stub server.

The scan is the one piece of the panel with real control flow in it - ask for a
page, decide whether there is another one, stop when you are full - and it is
the piece that would be most tedious to debug by reflashing. The stub answers
the two endpoints the panel uses, in Grocy's own shape (everything a string),
so the paging can be run end to end on a laptop.

    cd tools && python3 -m unittest discover -s tests
"""
import json
import pathlib
import sys
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent))

from bulk_preview import scan_products
from grocy import Grocy, GrocyError

API_KEY = "test-key"


def make_products(count, ticked_ids):
    """`count` products, Grocy-shaped: every value a string, userfields last."""
    rows = []
    for i in range(1, count + 1):
        rows.append({
            "id": str(i),
            "name": f"Product {i:03d}",
            "active": "1",
            "min_stock_amount": "0",
            "quick_consume_amount": "1",
            "userfields": {"bulk": "1"} if i in ticked_ids else {"bulk": None},
        })
    return rows


class StubGrocy(BaseHTTPRequestHandler):
    products: list = []
    seen_keys: list = []
    requests: list = []

    def do_GET(self):                                    # noqa: N802 (stdlib name)
        StubGrocy.seen_keys.append(self.headers.get("GROCY-API-KEY"))
        parsed = urlparse(self.path)
        StubGrocy.requests.append(self.path)

        if parsed.path == "/api/objects/products":
            query = parse_qs(parsed.query)
            limit = int(query.get("limit", ["20"])[0])
            offset = int(query.get("offset", ["0"])[0])
            self._json(StubGrocy.products[offset:offset + limit])
            return

        if parsed.path.startswith("/api/stock/products/"):
            product_id = parsed.path.rsplit("/", 1)[-1]
            self._json({
                "stock_amount": "12",
                "quantity_unit_stock": {"name": "Piece", "name_plural": "Pieces"},
                "product": {"id": product_id, "min_stock_amount": "4"},
            })
            return

        self.send_error(404)

    def _json(self, payload):
        body = json.dumps(payload).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *args):                        # keep the test output clean
        pass


class ScanTestCase(unittest.TestCase):
    def setUp(self):
        StubGrocy.seen_keys = []
        StubGrocy.requests = []
        self.server = ThreadingHTTPServer(("127.0.0.1", 0), StubGrocy)
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()
        host, port = self.server.server_address
        self.grocy = Grocy(f"http://{host}:{port}/api", API_KEY)

    def tearDown(self):
        self.server.shutdown()
        self.server.server_close()

    def test_pages_until_a_short_page(self):
        # 45 products at 20 a page: 20, 20, 5 - and the third page, being
        # short, is what says the list is over.
        StubGrocy.products = make_products(45, ticked_ids={3, 22, 41})
        kept, truncated, biggest = scan_products(self.grocy, 20, 32, "bulk", False)
        self.assertEqual([p["name"] for p in kept],
                         ["Product 003", "Product 022", "Product 041"])
        self.assertFalse(truncated)
        self.assertEqual(len([r for r in StubGrocy.requests if "objects/products" in r]), 3)
        self.assertGreater(biggest, 0)

    def test_an_exact_multiple_still_asks_once_more(self):
        # 40 products at 20 a page gives two full pages; nothing in the second
        # page says it was the last, so a third request is the only way to
        # find out. The panel does the same.
        StubGrocy.products = make_products(40, ticked_ids={1})
        kept, _, _ = scan_products(self.grocy, 20, 32, "bulk", False)
        self.assertEqual(len(kept), 1)
        self.assertEqual(len([r for r in StubGrocy.requests if "objects/products" in r]), 3)

    def test_stops_early_once_full(self):
        # Every product ticked, but the panel only holds 5. It should stop
        # asking rather than reading a catalogue it has no room for.
        StubGrocy.products = make_products(100, ticked_ids=set(range(1, 101)))
        kept, truncated, _ = scan_products(self.grocy, 20, 5, "bulk", False)
        self.assertEqual(len(kept), 5)
        self.assertTrue(truncated)
        self.assertEqual(len([r for r in StubGrocy.requests if "objects/products" in r]), 1)

    def test_nothing_ticked_is_a_clean_empty(self):
        StubGrocy.products = make_products(10, ticked_ids=set())
        kept, truncated, _ = scan_products(self.grocy, 20, 32, "bulk", False)
        self.assertEqual(kept, [])
        self.assertFalse(truncated)

    def test_every_request_carries_the_api_key(self):
        StubGrocy.products = make_products(5, ticked_ids={1})
        scan_products(self.grocy, 20, 32, "bulk", False)
        self.assertTrue(StubGrocy.seen_keys)
        self.assertEqual(set(StubGrocy.seen_keys), {API_KEY})

    def test_asks_for_grocys_own_ordering(self):
        StubGrocy.products = make_products(5, ticked_ids={1})
        scan_products(self.grocy, 20, 32, "bulk", False)
        self.assertIn("order=name", StubGrocy.requests[0])

    def test_an_unreachable_grocy_says_so(self):
        dead = Grocy("http://127.0.0.1:1/api", API_KEY)
        with self.assertRaises(GrocyError):
            scan_products(dead, 20, 32, "bulk", False)


if __name__ == "__main__":
    unittest.main()
