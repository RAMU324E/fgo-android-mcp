"""Read public Chaldea teams. Never send account data, follow redirects or run jobs."""

import base64
import json
import ssl
import zlib
from http.client import HTTPException
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import HTTPRedirectHandler, HTTPSHandler, Request, build_opener


_BASE = "https://api.chaldea.center/api/v1/teams/"
_MAX_RESPONSE = 2_000_000
_MAX_DOC = 512_000


class _NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def _number(n, field, low=1, high=2_147_483_647):
    if type(n) is not int or not low <= n <= high:
        raise ValueError(f"Invalid {field}: expected integer {low}..{high}")
    return n


def _unique(pairs):
    result = dict(pairs)
    if len(result) != len(pairs):
        raise ValueError("Duplicate JSON key")
    return result


def _object(raw):
    try:
        result = json.loads(raw.decode("utf-8"), object_pairs_hook=_unique)
        # Reject NaN, infinity (including overflowing exponents) and lone surrogates.
        json.dumps(result, allow_nan=False, ensure_ascii=False).encode("utf-8")
    except (ValueError, RecursionError):
        raise ValueError("Invalid Chaldea JSON") from None
    if not isinstance(result, dict):
        raise ValueError("Expected a Chaldea JSON object")
    return result


def _get(suffix):
    opener = build_opener(
        _NoRedirect(), HTTPSHandler(context=ssl.create_default_context())
    )
    request = Request(
        _BASE + suffix,
        headers={"Accept": "application/json", "User-Agent": "FGO-Android-MCP/1"},
    )
    for attempt in range(2):
        try:
            with opener.open(request, timeout=6) as response:
                if response.status != 200 or response.geturl() != request.full_url:
                    raise ValueError("Unexpected Chaldea response or redirect")
                if response.headers.get_content_type() != "application/json":
                    raise ValueError("Expected a Chaldea JSON response")
                data = response.read(_MAX_RESPONSE + 1)
            if len(data) > _MAX_RESPONSE:
                raise ValueError("Chaldea response exceeds 2 MB")
            return _object(data)
        except HTTPError as exc:
            exc.close()
            raise ValueError(f"Chaldea HTTP {exc.code}; request not followed") from None
        except (OSError, HTTPException) as exc:
            reason = exc.reason if isinstance(exc, URLError) else exc
            if isinstance(reason, ssl.SSLCertVerificationError):
                raise ValueError("Chaldea certificate verification failed") from None
            if attempt:
                raise ValueError(
                    "Chaldea network or TLS failure; retry later"
                ) from None


def _metadata(row):
    if not isinstance(row, dict):
        raise ValueError("Invalid Chaldea team record")
    votes = row.get("votes", row)
    if not isinstance(votes, dict):
        raise ValueError("Invalid votes")
    return dict(
        id=_number(row.get("id"), "team_id"),
        quest_id=_number(row.get("quest_id", row.get("questId")), "quest_id"),
        phase=_number(row.get("phase"), "phase", 1, 999),
        created_at=_number(
            row.get("created_at", row.get("createdAt")), "created_at", 0, 253402300799
        ),
        up=_number(votes.get("up", votes.get("upvotes", 0)), "upvotes", 0),
        down=_number(votes.get("down", votes.get("downvotes", 0)), "downvotes", 0),
    )


def _decode(row, meta):
    content = row.get("data") or row.get("content")
    if not isinstance(content, str) or not content.startswith(("GH4s", "H4s")):
        raise ValueError("Unsupported Chaldea team encoding")
    encoded = content.removeprefix("G")
    try:
        compressed = base64.b64decode(
            encoded + "=" * (-len(encoded) % 4), altchars=b"-_", validate=True
        )
        stream = zlib.decompressobj(16 + zlib.MAX_WBITS)
        raw = stream.decompress(compressed, _MAX_DOC + 1)
    except (ValueError, zlib.error):
        raise ValueError("Invalid compressed Chaldea team") from None
    if len(raw) > _MAX_DOC or not stream.eof or stream.unused_data:
        raise ValueError("Oversized, incomplete or trailing Chaldea team data")
    doc = _object(raw)
    quest = doc.get("quest")
    if (
        not isinstance(quest, dict)
        or _number(quest.get("id"), "quest.id") != meta["quest_id"]
        or _number(quest.get("phase"), "quest.phase") != meta["phase"]
        or (row.get("enemy_hash") and quest.get("enemyHash") != row["enemy_hash"])
    ):
        raise ValueError("Chaldea team quest, phase or enemy mismatch")
    if not isinstance(doc.get("team"), dict) or not isinstance(
        doc.get("actions"), list
    ):
        raise ValueError("Missing Chaldea team or actions")
    return doc


def fetch_team(team_id: int) -> tuple[dict, dict]:
    """Fetch one numeric ID. Internal only: the full document is untrusted."""
    row = _get(str(_number(team_id, "team_id")))
    meta = _metadata(row)
    if meta["id"] != team_id:
        raise ValueError("Chaldea team ID mismatch")
    return meta, _decode(row, meta)


def search_page(
    quest_id: int,
    phase: int | None = None,
    sort: str = "upvotes",
    limit: int = 5,
    offset: int = 0,
) -> tuple[dict, dict[int, dict]]:
    """Internal: return compact page plus decoded documents indexed by team ID."""
    _number(quest_id, "quest_id")
    _number(limit, "limit", 1, 10)
    _number(offset, "offset", 0, 1_000_000)
    if sort not in ("upvotes", "latest"):
        raise ValueError("Use upvotes or latest")
    query = {"questId": quest_id, "sort": "created" if sort == "latest" else "upvotes"}
    if phase is not None:
        query["phase"] = _number(phase, "phase", 1, 999)

    def page(start, size):
        result = _get("?" + urlencode(dict(query, offset=start, limit=size)))
        total = _number(result.get("total"), "total", 0)
        rows = result.get("data")
        if (
            result.get("offset") != start
            or result.get("limit") != size
            or not isinstance(rows, list)
            or len(rows) != min(size, max(total - start, 0))
        ):
            raise ValueError("Inconsistent Chaldea page; retry search")
        return total, rows

    if sort == "latest":
        # Chaldea 'created' is oldest first. Offsets here count from the newest.
        total, rows = page(0, limit)
        end = max(0, total - offset)
        start = max(0, end - limit)
        if start:
            actual, rows = page(start, limit)
            if actual != total:
                raise ValueError(
                    "Chaldea teams changed during pagination; retry search"
                )
        rows = rows[: end - start][::-1]
    else:
        total, rows = page(offset, limit)

    teams = []
    docs = {}
    seen = set()
    for row in rows:
        meta = _metadata(row)
        if meta["quest_id"] != quest_id or (
            phase is not None and meta["phase"] != phase
        ):
            raise ValueError("Chaldea search returned another quest or phase")
        if meta["id"] in seen:
            raise ValueError("Duplicate Chaldea team ID")
        seen.add(meta["id"])
        if sort == "latest" and teams and meta["created_at"] > teams[-1]["created_at"]:
            raise ValueError("Unexpected Chaldea date order")
        try:
            docs[meta["id"]] = _decode(row, meta)
        except ValueError as exc:
            meta["error"] = str(exc)
        teams.append(meta)
    return dict(
        quest_id=quest_id,
        phase=phase,
        sort=sort,
        total=total,
        limit=limit,
        offset=offset,
        teams=teams,
    ), docs


def search_teams(
    quest_id: int,
    phase: int | None = None,
    sort: str = "upvotes",
    limit: int = 5,
    offset: int = 0,
) -> dict:
    """Public Chaldea quest teams, latest or upvotes. Limit 1..10; created_at is Unix seconds."""
    return search_page(quest_id, phase, sort, limit, offset)[0]
