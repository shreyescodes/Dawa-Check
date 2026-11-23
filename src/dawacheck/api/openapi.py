"""Export the deterministic OpenAPI 3.1 contract without opening a database."""

from __future__ import annotations

import argparse
import json
from pathlib import Path

from dawacheck.api.app import create_app
from dawacheck.core.config import Environment, Settings


def export_openapi_json() -> str:
    """Return the API's OpenAPI schema as formatted, key-sorted JSON."""
    settings = Settings(_env_file=None, app_env=Environment.LOCAL)
    app = create_app(settings)
    return json.dumps(app.openapi(), indent=2, sort_keys=True) + "\n"


def main() -> None:
    parser = argparse.ArgumentParser(description="Export the DawaCheck OpenAPI schema.")
    parser.add_argument("--out", type=Path, default=None, help="Write JSON to PATH.")
    args = parser.parse_args()
    rendered = export_openapi_json()
    if args.out is not None:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(rendered, encoding="utf-8")
    else:
        import sys

        sys.stdout.write(rendered)


if __name__ == "__main__":
    main()
