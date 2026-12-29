"""No network, device, saved files or accounts."""

import base64
import gzip
import json
import ssl
import unittest
from email.message import Message
from io import BytesIO
from unittest.mock import patch
from urllib.error import URLError
from urllib.parse import parse_qs, urlsplit

import chaldea_search as search


def _row(i, *, legacy=False):
    doc = {
        "quest": {"id": 1200, "phase": 3, "enemyHash": "A"},
        "team": {},
        "actions": [],
    }
    raw = gzip.compress(json.dumps(doc).encode())
    encoded = base64.b64encode(raw) if legacy else b"G" + base64.urlsafe_b64encode(raw)
    return dict(
        id=i,
        quest_id=1200,
        phase=3,
        enemy_hash="A",
        created_at=10000 + i,
        up=i,
        down=0,
        username="not for output",
        data=encoded.decode().rstrip("="),
    )


class PublicTeams(unittest.TestCase):
    def test_newest_pages_and_partial_tail(self):
        # Upstream is oldest first. Public offsets must count from the newest.
        def get(suffix):
            q = parse_qs(urlsplit(suffix).query)
            self.assertEqual(
                (q["questId"], q["phase"], q["sort"]), (["1200"], ["3"], ["created"])
            )
            start, size = int(q["offset"][0]), int(q["limit"][0])
            return dict(
                total=7,
                offset=start,
                limit=size,
                data=[_row(i) for i in range(1, 8)][start : start + size],
            )

        with patch.object(search, "_get", side_effect=get) as calls:
            for start, expected in [(0, [7, 6, 5]), (3, [4, 3, 2]), (6, [1]), (7, [])]:
                report, docs = search.search_page(1200, 3, "latest", 3, start)
                self.assertEqual([item["id"] for item in report["teams"]], expected)
                self.assertEqual(list(docs), expected)
                self.assertNotIn("username", json.dumps(report))
                self.assertNotIn("data", report["teams"][0] if expected else {})
            self.assertEqual(calls.call_count, 6)

    def test_legacy_and_bad_documents_isolated(self):
        rows = [_row(4, legacy=True), _row(3), _row(2), _row(1)]
        rows[1]["enemy_hash"] = "B"
        rows[2]["data"] = "GH4s!"
        rows[3]["data"] = (
            "G"
            + base64.urlsafe_b64encode(
                gzip.compress(b"x" * (search._MAX_DOC + 1))
            ).decode()
        )
        with patch.object(
            search, "_get", return_value=dict(offset=0, limit=4, total=4, data=rows)
        ) as get:
            page, docs = search.search_page(1200, limit=4)
            self.assertEqual(list(docs), [4])
            self.assertEqual(
                ["error" in r for r in page["teams"]], [False, True, True, True]
            )
            get.assert_called_once()

    def test_refuse_wrong_page_or_unrelated_quest(self):
        p = dict(total=1, limit=1, offset=0, data=[_row(1)])
        with patch.object(search, "_get", return_value=p):
            with self.assertRaises(ValueError):
                search.search_teams(1200, 1, limit=1)
            with self.assertRaises(ValueError):
                search.search_teams(1300, limit=1)
            with self.assertRaises(ValueError):
                search.search_teams(1200, limit=1, offset=1)

    def test_single_id_and_inner_quest_agree(self):
        row = _row(3)
        with patch.object(search, "_get", return_value=row):
            meta, doc = search.fetch_team(3)
            self.assertEqual(meta["quest_id"], doc["quest"]["id"])
            with self.assertRaisesRegex(ValueError, "ID mismatch"):
                search.fetch_team(4)
            row["phase"] = 1
            with self.assertRaisesRegex(ValueError, "mismatch"):
                search.fetch_team(3)
            row["phase"] = 3
            row["quest_id"] = 1400
            with self.assertRaisesRegex(ValueError, "mismatch"):
                search.fetch_team(3)

    def test_invalid_input_stays_offline(self):
        with patch.object(search, "_get") as get:
            for invalid in (True, 0, -1, "1?args", [], 1.5, 2**38):
                with self.assertRaises(ValueError):
                    search.fetch_team(invalid)
            for kwargs in (
                dict(limit=11),
                dict(phase=False),
                dict(offset=-1),
                dict(sort="bad"),
            ):
                with self.assertRaises(ValueError):
                    search.search_teams(1200, **kwargs)
            get.assert_not_called()

    def test_transport_rejects_redirects_certs_and_large_responses(self):
        with patch("urllib.request.HTTPSHandler.https_open") as http:

            def redirect(req):
                response = BytesIO()
                response.code = response.status = 302
                response.msg = "redirect"
                response.info = Message
                response.headers = Message()
                response.headers["Location"] = "https://example.org/"
                return response

            http.side_effect = redirect
            with self.assertRaisesRegex(ValueError, "302"):
                search.fetch_team(3)
            http.assert_called_once()

        with patch.object(search, "build_opener") as factory:
            opener = factory.return_value
            opener.open.side_effect = URLError(ssl.SSLCertVerificationError())
            with self.assertRaisesRegex(ValueError, "certificate"):
                search.fetch_team(3)
            opener.open.assert_called_once()
            opener.open.side_effect = None
            response = opener.open.return_value.__enter__.return_value
            response.status = 200
            response.geturl.return_value = search._BASE + "3"
            response.headers.get_content_type.return_value = "application/json"
            response.read.return_value = b"x" * (search._MAX_RESPONSE + 1)
            with self.assertRaisesRegex(ValueError, "exceeds"):
                search.fetch_team(3)
            response.read.assert_called_once_with(search._MAX_RESPONSE + 1)

    def test_bad_json(self):
        for bad in (b'{"id":1,"id":2}', b'{"a":NaN}', b'{"n":1e999}', b"[]"):
            with self.assertRaises(ValueError):
                search._object(bad)
