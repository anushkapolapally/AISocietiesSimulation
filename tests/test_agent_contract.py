"""Interface compliance tests for agent controllers. Needs only ``interfaces`` and ``harness``.

By default this checks the example controller. To check yours:

    AGENT_UNDER_TEST=my_package.my_agent:MyAgent pytest tests/test_agent_contract.py
    AGENT_PARAMS='{"model": "..."}'   # optional controller parameters, as JSON
"""

import asyncio
import json
import os

import pytest

from harness import CHECKS, resolve_controller

TARGET = os.environ.get("AGENT_UNDER_TEST", "harness.example_agent:ExampleAgent")
PARAMS = json.loads(os.environ.get("AGENT_PARAMS", "{}"))


@pytest.mark.parametrize("check", CHECKS.values(), ids=CHECKS.keys())
def test_agent_contract(check):
    asyncio.run(check(resolve_controller(TARGET, PARAMS)))
