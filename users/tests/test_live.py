"""
test_live.py — TRIX-2397

The Luna access code against a real trixd and the Luna behind it, where the other tests
use a stand-in. Skipped unless asked for. Run it on a controller, as a trixd manager who
is a Luna admin, from the users folder:

    python -m pytest tests/test_live.py --live

It makes a usergroup, a Luna group and a directory user with its Luna user, all named
zztlive<pid>, changes only those, and removes them. The directory keeps the home folder
of a deleted user, so the test has it made in the temporary folder.
"""

import os
import tempfile

import pytest

pytest.importorskip('toml')

from luna_access import LunaAccessHandler, owner_names, split_names
from trixd_requests import TrixdRequestHandler

pytestmark = pytest.mark.live

NAME = f'zztlive{os.getpid()}'


@pytest.fixture(scope='module')
def rights():
    handler = LunaAccessHandler(TrixdRequestHandler())
    if not handler.whoami().get('admin'):
        pytest.skip('Luna shows and changes its users and usergroups for its admins only')
    return handler


@pytest.fixture
def own(rights):
    """The names this test may make; whatever is left of them is removed afterwards."""
    yield NAME
    if rights.trixd.call('GET', f'directory/users/{NAME}').status_code == 200:
        rights.trixd.delete('users', NAME)
    for path in (f'config/group/{NAME}', f'config/usergroup/{NAME}', f'config/user/{NAME}'):
        if rights.trixd.call('GET', f'luna/{path}').status_code == 200:
            rights.send(f'{path}/_delete', doing=f'removing {path}')


def test_the_names_luna_says_you_hold_are_the_names_of_its_own_listing(rights):
    for kind in rights.objects:
        listed = rights.read(f'config/{kind}', kind)
        names = [listed['name']] if kind == 'cluster' else sorted(listed)
        assert rights.access_names(kind) == names, kind


def test_a_page_shows_each_object_as_luna_shows_it(rights):
    page = rights.access_page('node', 1, 5)
    listed = rights.read('config/node', 'node')
    assert page['last_page'] == max(1, -(-len(listed) // 5))
    assert page['data'] == [{'kind': 'node', 'name': name, 'owners': listed[name]['owners'],
                             'usergroups': listed[name]['usergroups'], 'access': listed[name]['access']}
                            for name in sorted(listed)[:5]]


def test_a_usergroup_and_the_access_of_an_object_through_every_change(rights, own):
    me = rights.whoami()['user']

    rights.save_usergroup(own, {'comment': 'made by the live test', 'hardware': False,
                                'members': {me: 'reader'}}, create=True)
    made = rights.usergroup(own)
    assert (made['comment'], made['members']) == ('made by the live test', {me: 'reader'})
    with pytest.raises(Exception, match=f'Usergroup {own} already exists'):
        rights.save_usergroup(own, {}, create=True)
    rights.save_usergroup(own, {'members': {me: 'operator'}})
    assert rights.usergroup(own)['members'] == {me: 'operator'}
    assert own in [usergroup['name'] for usergroup in rights.usergroups()]

    rights.send(f'config/group/{own}', {'config': {'group': {own: {}}}}, f'making group {own}')
    rights.save_access('group', own, {'owners': [me], 'usergroups': [own], 'access': 'rwxr-x---'})
    held = rights.access_object('group', own)
    assert (owner_names(held['owners']), split_names(held['usergroups']), held['access']) == ([me], [own], 'rwxr-x---')
    assert rights.access_page('group', 1, 20, like=own)['data'] == [
        {'kind': 'group', 'name': own, 'owners': me, 'usergroups': own, 'access': 'rwxr-x---'}]
    assert own in rights.usergroup_holds(own)['group']
    assert own in rights.user_holds(me)['access']['group']

    rights.save_access('group', own, {'owners': [], 'usergroups': []})
    bare = rights.access_object('group', own)
    assert (owner_names(bare['owners']), split_names(bare['usergroups'])) == ([], [])

    rights.save_usergroup(own, {'members': {}})
    assert rights.usergroup(own)['members'] == {}
    rights.send(f'config/group/{own}/_delete', doing=f'removing group {own}')
    rights.delete_usergroup(own)
    with pytest.raises(LookupError):
        rights.usergroup(own)
    with pytest.raises(LookupError):
        rights.access_object('group', own)


def test_a_new_person_becomes_a_luna_user_and_leaves_luna_with_the_directory(rights, own):
    rights.trixd.create('users', own, {'homeDirectory': os.path.join(tempfile.gettempdir(), own)})
    waits = rights.ensure_user(own)
    if waits:
        pytest.skip(waits)
    assert rights.read(f'config/user/{own}', 'user')[own]['source'] == rights.whoami()['source']
    assert rights.user_holds(own) is not None
    rights.trixd.delete('users', own)
    assert rights.remove_user(own) == ''
    assert rights.user_holds(own) is None
