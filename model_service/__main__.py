"""Command line entry point: ``python -m model_service``."""

from __future__ import annotations

import argparse
import logging
import signal
import sys

from model_service.config import load_settings
from model_service.errors import ConfigError, ModelServiceError
from model_service.realcheck import run_realcheck
from model_service.server import create_server
from model_service.tooling import run_compare, run_try


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="python -m model_service")
    subcommands = parser.add_subparsers(dest="command")
    subcommands.add_parser("serve", help="run the HTTP model service")

    try_parser = subcommands.add_parser(
        "try", help="call one synthetic bucket file outside the repository"
    )
    try_parser.add_argument("--file", required=True)
    try_parser.add_argument("--stage", required=True, choices=("relevance", "proposals"))
    try_parser.add_argument("--model", required=True)
    try_parser.add_argument("--timeout-seconds", type=float, default=None)

    compare_parser = subcommands.add_parser(
        "compare", help="run synthetic golden cases and print a metrics table"
    )
    compare_parser.add_argument("--models", default=None)
    compare_parser.add_argument("--dry-run", action="store_true")
    compare_parser.add_argument("--state", default=None)
    compare_parser.add_argument("--timeout-seconds", type=float, default=None)

    real_parser = subcommands.add_parser(
        "realcheck", help="evaluate a canonical real-chat dataset end to end"
    )
    real_parser.add_argument("--dataset", default=None, help="canonical dataset JSON file")
    real_parser.add_argument("--tasks", default=None, help="legacy PR Markdown tasks file")
    real_parser.add_argument("--negatives", default=None, help="legacy PR Markdown negatives file")
    real_parser.add_argument("--models", default=None)
    real_parser.add_argument("--dry-run", action="store_true")
    real_parser.add_argument("--state", default=None)
    real_parser.add_argument("--timeout-seconds", type=float, default=None)
    real_parser.add_argument("--whatsapp-export", default=None)
    real_parser.add_argument("--context-window", type=int, default=3)
    return parser


def _serve() -> int:
    logging.basicConfig(
        level=logging.INFO,
        format="%(levelname)s %(name)s %(message)s",
        stream=sys.stderr,
    )
    try:
        settings = load_settings()
        server = create_server(settings)
    except ConfigError as error:
        print(f"model_service configuration error: {error}", file=sys.stderr)
        return 2
    except ModelServiceError as error:
        print(f"model_service startup error: {error}", file=sys.stderr)
        return 2
    host, port = server.server_address[:2]
    logging.getLogger("model_service").info("model_service listening host=%s port=%s", host, port)

    def _stop(signum: int, frame: object) -> None:
        raise KeyboardInterrupt

    if hasattr(signal, "SIGTERM"):
        signal.signal(signal.SIGTERM, _stop)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        return 0
    finally:
        server.server_close()
    return 0


def main(argv: list[str] | None = None) -> int:
    args_list = list(sys.argv[1:] if argv is None else argv)
    parser = _parser()
    if not args_list:
        args_list = ["serve"]
    args = parser.parse_args(args_list)
    if args.command == "serve":
        return _serve()
    try:
        if args.command == "try":
            return run_try(
                file=args.file,
                stage=args.stage,
                model=args.model,
                timeout_seconds=args.timeout_seconds,
            )
        if args.command == "compare":
            return run_compare(
                models=args.models,
                dry_run=args.dry_run,
                state=args.state,
                timeout_seconds=args.timeout_seconds,
            )
        if args.command == "realcheck":
            return run_realcheck(
                dataset=args.dataset,
                tasks=args.tasks,
                negatives=args.negatives,
                models=args.models,
                dry_run=args.dry_run,
                state=args.state,
                timeout_seconds=args.timeout_seconds,
                whatsapp_export=args.whatsapp_export,
                context_window=args.context_window,
            )
    except ConfigError as error:
        print(f"model_service configuration error: {error}", file=sys.stderr)
        return 2
    except ModelServiceError as error:
        print(f"model_service call failed: {error}", file=sys.stderr)
        return 1
    parser.print_help(sys.stderr)
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
