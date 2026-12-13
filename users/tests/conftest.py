"""
conftest.py — pytest setup for the TrinityX OOD users app.

The handlers under test are imported as they are; every call that would leave the
process (trixd, Luna, the directory) is stood in for by the test that makes it.
"""

import os
import sys

APP_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), '..'))
sys.path.insert(0, APP_DIR)
