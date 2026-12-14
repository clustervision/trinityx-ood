"""
test_copies.py — TRIX-2393

The Luna tiles carry one credentials.py and the trixd tiles one trixd_client.py, copied
into each tile because every tile is installed on its own. A change made to one copy only
fails here.
"""

import filecmp
import os

import pytest

from conftest import LUNA_TILES, ROOT, TRIXD_TILES

# alertx calls Luna itself where trixd does not run, with the Luna tiles' credentials.py
COPIES = [('credentials.py', LUNA_TILES + ['alertx']), ('trixd_client.py', TRIXD_TILES)]


@pytest.mark.parametrize('name, tiles', COPIES, ids=[name for name, _ in COPIES])
def test_every_tile_carries_the_same_copy(name, tiles):
    first = os.path.join(ROOT, tiles[0], name)
    differ = [tile for tile in tiles[1:]
              if not filecmp.cmp(first, os.path.join(ROOT, tile, name), shallow=False)]
    assert differ == [], f'{name} in {", ".join(differ)} differs from the copy in {tiles[0]}'


@pytest.mark.parametrize('name, tiles', COPIES, ids=[name for name, _ in COPIES])
def test_no_other_app_carries_one(name, tiles):
    others = [folder for folder in sorted(os.listdir(ROOT))
              if folder not in tiles and os.path.isfile(os.path.join(ROOT, folder, name))]
    assert others == [], f'{name} is also in {", ".join(others)}'
