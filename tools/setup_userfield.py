#!/usr/bin/env python3
"""Create the product userfield that decides what Basil Bulk shows.

Basil Bulk shows a product when its `bulk` checkbox userfield is ticked. Grocy
has no such field out of the box; this makes it, once, and then you tick boxes
in the Grocy web UI like any other product setting.

    python3 tools/setup_userfield.py --dry-run     # say what it would do
    python3 tools/setup_userfield.py               # do it

Credentials come from hmi/secrets.yaml, or GROCY_URL / GROCY_API_KEY, or
--url / --key. Running it twice is safe: it checks for the field first and
leaves an existing one alone.
"""
from __future__ import annotations

import argparse
import sys

from grocy import Grocy, GrocyError, resolve

# Must match `grocy_bulk_field` in hmi/basil-bulk.yaml. Grocy userfield names
# are identifiers - letters, digits and underscores, no spaces.
DEFAULT_FIELD = "bulk"


def find_field(grocy: Grocy, name: str) -> dict | None:
    status, body = grocy.get("/objects/userfields")
    if status != 200 or not isinstance(body, list):
        raise GrocyError(f"Could not list userfields (HTTP {status}): {body}")
    for field in body:
        if field.get("entity") == "products" and field.get("name") == name:
            return field
    return None


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--url", help="Grocy API root, e.g. http://grocy.local/api")
    parser.add_argument("--key", help="Grocy API key")
    parser.add_argument("--field", default=DEFAULT_FIELD,
                        help=f"userfield name (default: {DEFAULT_FIELD})")
    parser.add_argument("--caption", default="Bulk item (Basil Bulk)",
                        help="the label Grocy shows beside the checkbox")
    parser.add_argument("--dry-run", action="store_true",
                        help="say what would happen and change nothing")
    args = parser.parse_args()

    url, key = resolve(args.url, args.key)
    grocy = Grocy(url, key)
    print(f"Grocy: {url}")

    try:
        existing = find_field(grocy, args.field)
    except GrocyError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1

    if existing:
        print(f"Userfield '{args.field}' already exists on products "
              f"(id {existing.get('id')}, type {existing.get('type')}).")
        if existing.get("type") != "checkbox":
            print(f"warning: its type is '{existing.get('type')}', not 'checkbox'. "
                  "Basil Bulk treats 1/true/yes/on as ticked and everything "
                  "else as not, so a text field still works - but a checkbox "
                  "is what the Grocy UI makes easy.", file=sys.stderr)
        print("Nothing to do. Tick it on a product in Grocy: "
              "Manage master data -> Products -> the product.")
        return 0

    payload = {
        "entity": "products",
        "name": args.field,
        "caption": args.caption,
        "type": "checkbox",
        # Shows the tick in the products table, so "what is on the bulk panel?"
        # is answerable from the Grocy product list at a glance.
        "show_as_column_in_tables": 1,
    }

    if args.dry_run:
        print("Would create a product userfield:")
        for k, v in payload.items():
            print(f"  {k}: {v}")
        return 0

    status, body = grocy.post("/objects/userfields", payload)
    if status not in (200, 204):
        print(f"error: Grocy refused it (HTTP {status}): {body}", file=sys.stderr)
        return 1

    print(f"Created userfield '{args.field}' on products.")
    print("Now tick it on the products you buy in bulk: "
          "Grocy -> Manage master data -> Products -> the product.")
    print("Then tap Resync products on the panel's settings page, or wait for "
          "its next scheduled resync.")
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except GrocyError as exc:
        print(f"error: {exc}", file=sys.stderr)
        raise SystemExit(1)
