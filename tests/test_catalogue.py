"""Fails if a requirement or use case flow has no test, or a test claims one that doesn't exist."""

import re
from pathlib import Path

from tests.catalogue import ALL


def test_every_requirement_and_flow_has_a_test():
    claimed = set()
    for path in Path(__file__).parent.glob("test_*.py"):
        for group in re.findall(r"^@covers\((.*?)\)\n", path.read_text(), flags=re.S | re.M):
            claimed |= set(re.findall(r'"([^"]+)"', group))
    assert sorted(set(ALL) - claimed) == [], "no test"
    assert sorted(claimed - set(ALL)) == [], "unknown"
