"""
conftest.py — tests over every app at once.

Each app is a folder of its own whose modules share names (app, rest, constant, log), so
a tile is imported with its own folder first on the path, and its modules leave
sys.modules again afterwards; the next tile gets its own copies.
"""

import importlib
import logging
import os
import sys
import types

import pytest

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), '..'))

# every copy of rest.py, each with its own check of the cached Luna token
REST_COPIES = ['alertx', 'bmcsetup', 'cluster', 'control', 'dns', 'group', 'infiniband', 'network',
               'node', 'osimage', 'osimagetag', 'otherdev', 'rack', 'secrets', 'switch']


@pytest.fixture(autouse=True)
def no_proxy(monkeypatch):
    """The tests' own servers listen on the loopback address: no proxy is asked for it."""
    for name in ('NO_PROXY', 'no_proxy'):
        monkeypatch.setenv(name, '127.0.0.1,localhost')


class _Log:
    """The tiles' logger, without the log file under /var/log/luna."""

    @classmethod
    def get_logger(cls):
        return logging.getLogger('luna2-web-test')


def load(tile: str, *names: str) -> list:
    """
    The tile's modules by name, imported from its own folder.
    """
    folder = os.path.join(ROOT, tile)
    log = types.ModuleType('log')
    log.Log = _Log
    stubs = {'log': log}
    sys.modules.update(stubs)
    sys.path.insert(0, folder)
    try:
        return [importlib.import_module(name) for name in names]
    finally:
        sys.path.remove(folder)
        for name in list(stubs):
            sys.modules.pop(name, None)
        for name, module in list(sys.modules.items()):
            if (getattr(module, '__file__', None) or '').startswith(folder + os.sep):
                del sys.modules[name]
