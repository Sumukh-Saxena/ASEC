"""Command line entry point: ``python -m model_service``."""

from __future__ import annotations

import logging
import sys

from model_service.config import load_settings
from model_service.errors import ConfigError, ModelServiceError
from model_service.server import create_server


def main(argv: list[str] | None = None) -> int:
    args = list(sys.argv[1:] if argv is None else argv)
    if args and args[0] not in {"serve"}:
        print("usage: python -m model_service [serve]", file=sys.stderr)
        return 2
    try:
        settings = load_settings()
        server = create_server(settings)
    except ConfigError as error:
        print(f"model_service configuration error: {error}", file=sys.stderr)
        return 2
    except ModelServiceError as error:
        print(f"model_service startup error: {error}", file=sys.stderr)
        return 2
    logging.basicConfig(
        level=logging.INFO,
        format="%(levelname)s %(name)s %(message)s",
        stream=sys.stderr,
    )
    host, port = server.server_address[:2]
    logging.getLogger("model_service").info("model_service listening host=%s port=%s", host, port)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        return 0
    finally:
        server.server_close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
