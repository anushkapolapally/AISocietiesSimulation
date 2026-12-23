"""Rule-based agents for validating the simulation. Importing this package registers them."""

from . import human, scripted  # noqa: F401
from harness import example_agent  # noqa: F401

__all__ = ["human", "scripted"]
