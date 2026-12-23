"""The one tokenizer used to enforce the communication token limit for every agent.

It is deliberately independent of any model vendor, so the same message costs the
same number of tokens whichever model wrote it. A token is a run of up to eight
word characters, or a single punctuation mark or symbol.
"""

import re

_TOKEN = re.compile(r"\w{1,8}|[^\w\s]")


def count_tokens(text: str) -> int:
    """Return the number of tokens in ``text`` under the simulation's tokenizer."""
    return len(_TOKEN.findall(text))
