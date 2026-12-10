"""
conftest.py — pytest setup for the TrinityX OOD users app.

The handlers under test are imported as they are; every call that would leave the
process (trixd, Luna, the directory) is stood in for by the test that makes it.
"""

import os
import sys

import pytest

APP_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), '..'))
sys.path.insert(0, APP_DIR)


def pytest_addoption(parser):
    parser.addoption('--live', action='store_true',
                     help='also run the tests that change a real trixd and Luna on this controller')


def pytest_collection_modifyitems(config, items):
    if config.getoption('--live'):
        return
    skipped = pytest.mark.skip(reason='needs a real trixd and Luna: run with --live')
    for item in items:
        if 'live' in item.keywords:
            item.add_marker(skipped)
