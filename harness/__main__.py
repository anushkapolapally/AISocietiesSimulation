"""Check a controller: ``python -m harness my_package.my_agent:MyAgent --params '{"x": 1}'``."""

import argparse
import asyncio
import json
import os
import sys

from .contract import CHECKS, resolve_controller, run_contract_checks
from .mock_env import MockEnvironment


def main() -> int:
    parser = argparse.ArgumentParser(prog="python -m harness", description=__doc__)
    parser.add_argument("target", help="module:ClassName")
    parser.add_argument("--params", default="{}", help="controller parameters as JSON")
    parser.add_argument("--trace", type=int, metavar="N", help="also print N steps in the mock environment")
    args = parser.parse_args()
    sys.path.insert(0, os.getcwd())
    factory = resolve_controller(args.target, json.loads(args.params))
    results = run_contract_checks(factory)
    for name, failure in results.items():
        print(f"{'FAIL' if failure else 'ok  '}  {name:16} {failure or CHECKS[name].__doc__}")
    if args.trace:
        for o in asyncio.run(MockEnvironment(seed=1).run(factory(), args.trace)):
            print(json.dumps(o.to_payload()))
    return int(any(results.values()))


if __name__ == "__main__":
    raise SystemExit(main())
