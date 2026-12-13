"""
test_live.py — TRIX-2397

The Luna code against a real trixd and the Luna behind it, where the other tests
use a stand-in. Skipped unless asked for. Run it on a controller, as a trixd manager who
is a Luna admin, from the users folder:

    python -m pytest tests/test_live.py --live

It makes a usergroup and a directory user with its Luna user, both named
zztlive<pid>, and a directory group zztlive<pid>g, changes only those, and removes them. The directory keeps the home folder
of a deleted user, so the test has it made in the temporary folder.
"""

import os
import tempfile

import pytest

pytest.importorskip('toml')

from luna_access import LunaAccessHandler, NotFromDirectory
from trixd_client import Declined
from trixd_requests import TrixdRequestHandler

pytestmark = pytest.mark.live

NAME = f'zztlive{os.getpid()}'
GROUP = f'{NAME}g'


@pytest.fixture(scope='module')
def rights():
    handler = LunaAccessHandler(TrixdRequestHandler())
    try:
        handler.usergroups()
    except Declined as refused:
        if refused.status != 403:
            raise
        pytest.skip(f'Luna does not show you its usergroups: {refused}')
    return handler


@pytest.fixture
def own(rights):
    """The names this test may make; whatever is left of them is removed afterwards."""
    yield NAME
    for entry in rights.usergroup_map():
        if entry['external_group'] == GROUP:
            rights.take_group(GROUP, entry['source'])
    for target, name in (('users', NAME), ('groups', GROUP)):
        if rights.trixd.call('GET', f'directory/{target}/{name}').status_code == 200:
            rights.trixd.delete(target, name)
    for path in (f'config/usergroup/{NAME}', f'config/user/{NAME}'):
        if rights.trixd.call('GET', f'luna/{path}').status_code == 200:
            rights.send(f'{path}/_delete', doing=f'removing {path}')


def test_a_usergroup_through_every_change(rights, own):
    rights.save_usergroup(own, {'comment': 'made by the live test', 'hardware': False}, create=True)
    assert rights.usergroup(own)['comment'] == 'made by the live test'
    with pytest.raises(Exception, match=f'Usergroup {own} already exists'):
        rights.save_usergroup(own, {}, create=True)
    rights.save_usergroup(own, {'comment': 'changed by the live test'})
    assert rights.usergroup(own)['comment'] == 'changed by the live test'
    assert own in [usergroup['name'] for usergroup in rights.manageable()]

    rights.delete_usergroup(own)
    with pytest.raises(LookupError):
        rights.usergroup(own)


def test_a_role_through_every_change(rights, own):
    rights.trixd.create('users', own, {'homeDirectory': os.path.join(tempfile.gettempdir(), own)})
    rights.trixd.create('groups', GROUP, {})
    rights.save_usergroup(own, {'comment': None, 'hardware': False}, create=True)
    try:
        rights.give_user(own, own, 'reader')
    except NotFromDirectory as waits:
        pytest.skip(str(waits))
    source = rights.whoami()['source']
    assert rights.read(f'config/user/{own}', 'user')[own]['source'] == source
    rights.give_user(own, own, 'operator')
    assert rights.usergroup(own)['members'] == {own: 'operator'}
    rights.take_user(own, own)
    assert rights.usergroup(own)['members'] == {}

    entry = {'source': source, 'external_group': GROUP, 'usergroup': own, 'role': 'reader'}
    rights.give_group(GROUP, own, 'reader')
    assert entry in rights.usergroup_map()
    rights.give_group(GROUP, own, 'manager', source)
    assert {**entry, 'role': 'manager'} in rights.usergroup_map()
    rights.take_group(GROUP, source)
    assert GROUP not in [held['external_group'] for held in rights.usergroup_map()]

    rights.trixd.delete('users', own)
    assert rights.remove_user(own) == ''
