"""Start the interface: ``python -m server``."""

import argparse
import os
import sys
from pathlib import Path

import uvicorn

import agents  # noqa: F401  registers the rule-based agents
from interfaces import load_plugins

from .app import create_app


def main() -> None:
    parser = argparse.ArgumentParser(prog="python -m server", description="Run the AI Society interface on this computer.")
    parser.add_argument("--port", type=int, default=8000)
    parser.add_argument("--plugin", action="append", default=[], metavar="MODULE", help="import a module that registers agents")
    parser.add_argument("--configs", type=Path, default=Path("saved_configs"), help="folder for saved configurations")
    args = parser.parse_args()
    sys.path.insert(0, os.getcwd())
    load_plugins(args.plugin)
    examples = Path(__file__).resolve().parent.parent / "examples"
    print(f"AI Society is at http://localhost:{args.port}  (Ctrl+C to stop)")
    uvicorn.run(create_app(args.configs, examples if examples.is_dir() else None), host="127.0.0.1",
                port=args.port, log_level="warning")


if __name__ == "__main__":
    main()
