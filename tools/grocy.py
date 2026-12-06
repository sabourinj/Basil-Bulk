"""A very small Grocy REST client for the helper scripts in this folder.

Not used by the panel - the panel speaks to Grocy itself, from ESPHome. This
is only so `setup_userfield.py` and `bulk_preview.py` can reach the same Grocy
with the same credentials, which means reading the same secrets.yaml the
firmware is built with. One place to put the URL and the key.
"""
from __future__ import annotations

import json
import os
import pathlib
import urllib.error
import urllib.parse
import urllib.request

DEFAULT_SECRETS = pathlib.Path(__file__).resolve().parent.parent / "hmi" / "secrets.yaml"


class GrocyError(RuntimeError):
    """Grocy answered, and the answer was no."""


def read_secrets(path: pathlib.Path = DEFAULT_SECRETS) -> dict[str, str]:
    """The handful of `key: "value"` lines we care about out of secrets.yaml.

    Deliberately not a YAML parser: secrets.yaml is flat, and a hard dependency
    on PyYAML for four lines would be the only thing these scripts needed
    installing.
    """
    values: dict[str, str] = {}
    if not path.is_file():
        return values
    for line in path.read_text().splitlines():
        line = line.strip()
        if not line or line.startswith("#") or ":" not in line:
            continue
        key, _, raw = line.partition(":")
        raw = raw.strip()
        if raw[:1] in {'"', "'"} and raw[-1:] == raw[:1] and len(raw) >= 2:
            raw = raw[1:-1]
        values[key.strip()] = raw
    return values


def resolve(url: str | None, key: str | None,
            secrets_path: pathlib.Path = DEFAULT_SECRETS) -> tuple[str, str]:
    """Where Grocy is and how to talk to it.

    Command line wins, then the environment, then hmi/secrets.yaml - so a
    one-off run against a test instance never means editing the file the
    firmware is built from.
    """
    secrets = read_secrets(secrets_path)
    resolved_url = url or os.environ.get("GROCY_URL") or secrets.get("grocy_url")
    resolved_key = key or os.environ.get("GROCY_API_KEY") or secrets.get("grocy_api_key")
    if not resolved_url or not resolved_key:
        raise SystemExit(
            "No Grocy URL or API key.\n"
            f"  Put grocy_url and grocy_api_key in {secrets_path},\n"
            "  or set GROCY_URL and GROCY_API_KEY,\n"
            "  or pass --url and --key."
        )
    return resolved_url.rstrip("/"), resolved_key


class Grocy:
    def __init__(self, base_url: str, api_key: str, timeout: float = 10.0):
        self.base_url = base_url.rstrip("/")
        self.api_key = api_key
        self.timeout = timeout
        #: Bytes of every response body so far, by path. bulk_preview reports
        #: the largest, because that is the number the panel's response buffer
        #: has to be bigger than.
        self.last_sizes: list[tuple[str, int]] = []

    def request(self, method: str, path: str, body: dict | None = None) -> tuple[int, object]:
        """(status, parsed body). Raises only when Grocy cannot be reached."""
        url = f"{self.base_url}{path}"
        data = json.dumps(body).encode() if body is not None else None
        request = urllib.request.Request(url, data=data, method=method)
        request.add_header("GROCY-API-KEY", self.api_key)
        request.add_header("Accept", "application/json")
        if data is not None:
            request.add_header("Content-Type", "application/json")
        try:
            with urllib.request.urlopen(request, timeout=self.timeout) as response:
                raw = response.read()
                status = response.status
        except urllib.error.HTTPError as exc:          # 4xx/5xx still has a body
            raw = exc.read()
            status = exc.code
        except urllib.error.URLError as exc:
            raise GrocyError(f"Could not reach Grocy at {url}: {exc.reason}") from exc

        self.last_sizes.append((path, len(raw)))
        if not raw:
            return status, None
        try:
            return status, json.loads(raw)
        except json.JSONDecodeError:
            return status, raw.decode(errors="replace")

    def get(self, path: str) -> tuple[int, object]:
        return self.request("GET", path)

    def post(self, path: str, body: dict) -> tuple[int, object]:
        return self.request("POST", path, body)

    def products_page(self, limit: int, offset: int) -> tuple[int, object]:
        """One page of products, asked for exactly the way the panel asks."""
        query = urllib.parse.urlencode({"order": "name", "limit": limit, "offset": offset})
        return self.get(f"/objects/products?{query}")

    def stock_detail(self, product_id: int) -> tuple[int, object]:
        return self.get(f"/stock/products/{int(product_id)}")
