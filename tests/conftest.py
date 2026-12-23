"""QoreBit sets itself apart by changing its own environment (qoreteam/apart.py): undo that after each test."""
import os

import pytest

from qoreteam import apart


@pytest.fixture(autouse=True)
def same_environment_for_every_test():
    before = dict(os.environ)
    apart._computer.clear()
    yield
    apart._computer.clear()
    os.environ.clear()
    os.environ.update(before)
