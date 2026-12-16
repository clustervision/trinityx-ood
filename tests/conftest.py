"""
conftest.py — tests over every app at once.

Each app is a folder of its own whose modules share names (app, rest, constant,
credentials, log), so a tile is imported with its own folder first on the path, and its
modules leave sys.modules again afterwards; the next tile gets its own copies.
"""

import importlib
import logging
import os
import sys
import types

import pytest

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), '..'))

# the tiles that talk to Luna only, and carry the same credentials.py
LUNA_TILES = ['bmcsetup', 'cluster', 'control', 'dns', 'group', 'network', 'node', 'nodeboot',
              'osimage', 'osimagetag', 'otherdev', 'rack', 'secrets', 'switch']
# the tiles that talk to trixd, and carry the same trixd_client.py
TRIXD_TILES = ['alertx', 'infiniband', 'slurm', 'users']
# every copy of the Luna tiles' rest.py, and infiniband's own
REST_COPIES = [tile for tile in LUNA_TILES if tile != 'nodeboot'] + ['infiniband']


@pytest.fixture(autouse=True)
def no_proxy(monkeypatch):
    """The tests' own servers listen on the loopback address: no proxy is asked for it."""
    for name in ('NO_PROXY', 'no_proxy'):
        monkeypatch.setenv(name, '127.0.0.1,localhost')


class _Log:
    """The tiles' logger, without the log file under /var/log/luna."""

    @classmethod
    def init_log(cls, log_level=None):
        return logging.getLogger('luna2-web-test')

    @classmethod
    def get_logger(cls):
        return logging.getLogger('luna2-web-test')


def _boot_tables() -> dict:
    """
    nodeboot imports its stage tables from luna2-cli (luna.boot). Where that is not
    installed, the stage names its import reads stand in, which is all its sign-in needs;
    the tables themselves are tested in nodeboot/tests, with luna2-cli.
    """
    try:
        importlib.import_module('luna.boot')
        return {}
    except ImportError:
        pass

    class Boot:
        BOOT_STAGES = [('prepare', (), 0), ('download', (), 50), ('booted', (), 100)]

    boot = types.ModuleType('luna.boot')
    boot.Boot = Boot
    luna = types.ModuleType('luna')
    luna.boot = boot
    return {'luna': luna, 'luna.boot': boot}


def load(tile: str, *names: str) -> list:
    """
    The tile's modules by name, imported from its own folder.
    """
    folder = os.path.join(ROOT, tile)
    log = types.ModuleType('log')
    log.Log = _Log
    stubs = {'log': log}
    if tile == 'nodeboot':
        stubs.update(_boot_tables())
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
