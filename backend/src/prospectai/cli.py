"""Command line entry point: `prospectai init | paths | serve | backup`."""

from __future__ import annotations

import argparse
import dataclasses
import sys
import threading
import webbrowser

from prospectai import __version__
from prospectai.config import ConfigError, Settings
from prospectai.paths import UnsafeLocationError, resolve_paths, source_repo_root


def _settings(args: argparse.Namespace) -> Settings:
    settings = Settings.from_env()
    if getattr(args, "port", None):
        settings = dataclasses.replace(settings, port=args.port)
    return settings


def cmd_paths(args: argparse.Namespace) -> int:
    paths = resolve_paths(_settings(args))
    repo = source_repo_root()
    print(f"ProspectAI {__version__}")
    for key, value in paths.as_dict().items():
        print(f"  {key:15} {value}")
    print(f"  {'source repo':15} {repo or '(not running from a Git checkout)'}")
    print("Private data and the exchange folder are both outside the source repository.")
    return 0


def cmd_init(args: argparse.Namespace) -> int:
    from prospectai.db.migrate import upgrade_to_head
    from prospectai.db.session import create_db_engine
    from prospectai.services.exchange_files import install_exchange_files

    paths = resolve_paths(_settings(args))
    paths.ensure()
    install_exchange_files(paths)
    engine = create_db_engine(paths.database_file)
    upgrade_to_head(engine)
    engine.dispose()
    print(f"Initialized data directory: {paths.data_root}")
    print(f"Initialized exchange directory: {paths.exchange_root}")
    return 0


def cmd_backup(args: argparse.Namespace) -> int:
    from prospectai.db.session import create_db_engine
    from prospectai.services.data_management import backup_database

    paths = resolve_paths(_settings(args))
    paths.ensure()
    engine = create_db_engine(paths.database_file)
    target = backup_database(engine, paths)
    engine.dispose()
    print(f"Backup written to {target}")
    return 0


def cmd_serve(args: argparse.Namespace) -> int:
    import uvicorn

    from prospectai.main import create_app

    settings = _settings(args)
    app = create_app(settings)
    url = f"http://{settings.host}:{settings.port}/"
    print(f"ProspectAI is running at {url} (press Ctrl+C to stop)")
    if not args.no_browser:
        threading.Timer(1.5, webbrowser.open, args=(url,)).start()
    uvicorn.run(app, host=settings.host, port=settings.port, log_level="warning")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="prospectai", description="ProspectAI local server")
    parser.add_argument("--version", action="version", version=__version__)
    sub = parser.add_subparsers(dest="command", required=True)

    sub.add_parser("paths", help="show where private data is stored").set_defaults(func=cmd_paths)
    sub.add_parser("init", help="create data folders and the database").set_defaults(func=cmd_init)
    sub.add_parser("backup", help="back up the database").set_defaults(func=cmd_backup)
    serve = sub.add_parser("serve", help="start the local server")
    serve.add_argument("--port", type=int)
    serve.add_argument("--no-browser", action="store_true", help="do not open a browser")
    serve.set_defaults(func=cmd_serve)

    args = parser.parse_args(argv)
    try:
        return args.func(args)
    except (ConfigError, UnsafeLocationError) as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
