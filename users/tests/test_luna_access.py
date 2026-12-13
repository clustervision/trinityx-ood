"""
test_luna_access.py — TRIX-2397

The users app manages Luna's users and usergroups through trixd's route to Luna, as the
signed-in person. These tests pin what it sends: the bodies the luna command line sends,
only what differs, a Luna user made before a role is given and only for a person in the
directory, with the source Luna resolved the signed-in person by, and Luna's refusals shown
with their reason and with what was done before them.
"""

import copy

import pytest

pytest.importorskip('toml')

from luna_access import LunaAccessHandler
from trixd_client import Declined
from trixd_requests import HalfDone, Invalid, TrixdRequestHandler

from tests.test_trixd_requests import Answer, Trixd


class Luna:
    """
    A stand-in for Luna behind trixd's /luna route: users and usergroups with members, as
    Luna answers them. Every call that changed something is remembered, less the luna/ prefix.
    """

    def __init__(self):
        self.users = {'carol': {'source': 'pam'}}
        self.usergroups = {'physics': {'name': 'physics', 'comment': None, 'hardware': False,
                                       'members': {'carol': 'reader'}}}
        self.writes = []
        self.refuse = None
        # refuse only the changes whose path ends so, after the others went through
        self.refuse_path = None
        # how Luna resolved the signed-in person
        self.source = 'pam'
        # a trixd without the route to Luna: its own 404, which is not Luna's
        self.no_route = False
        # Luna shows and changes its users and usergroups for its admins only
        self.admin = True
        # every call, to see what was never asked
        self.reads = []

    def call(self, method, path, body=None):
        if self.no_route:
            return Answer(404, {'detail': 'Not Found'})
        self.reads.append(path)
        answer = self.answer(method, path, body)
        # a copy, as JSON off the wire would be
        answer.body = copy.deepcopy(answer.body)
        return answer

    def answer(self, method, path, body):
        if path == 'luna/whoami':
            return Answer(200, {'user': 'admin', 'id': 3, 'source': self.source, 'admin': self.admin})
        parts = path.split('/')[2:]
        if method != 'GET' or parts[-1].startswith('_'):
            self.writes.append((method, path, body))
            if self.refuse:
                return Answer(403, {'message': self.refuse})
            if self.refuse_path and path.endswith(self.refuse_path):
                return Answer(403, {'message': f'refused {self.refuse_path}'})
        kind = parts[0]
        if not self.admin:
            return Answer(403, {'message': f'{kind} is not permitted: that is for rootus and admin users'})
        if kind == 'user':
            return self.user(method, parts[1:], body)
        return self.usergroup(method, parts[1:], body)

    def user(self, method, parts, body):
        if not parts:
            return Answer(200, {'config': {'user': self.users}}) if self.users else Answer(404, {'message': 'No users available'})
        name = parts[0]
        if method == 'POST':
            self.users[name] = body['config']['user'][name]
            return Answer(201, {'message': f'User {name} created.'})
        if name not in self.users:
            return Answer(404, {'message': f'User {name} is not available'})
        if parts[-1] == '_delete':
            del self.users[name]
            return Answer(204)
        return Answer(200, {'config': {'user': {name: self.users[name]}}})

    def usergroup(self, method, parts, body):
        if not parts:
            if not self.usergroups:
                return Answer(404, {'message': 'No usergroups available'})
            return Answer(200, {'config': {'usergroup': self.usergroups}})
        name, rest = parts[0], parts[1:]
        if method == 'POST' and not rest:
            created = name not in self.usergroups
            held = self.usergroups.setdefault(name, {'name': name, 'comment': None, 'hardware': False, 'members': {}})
            held.update(body['config']['usergroup'][name])
            return Answer(201 if created else 204)
        if name not in self.usergroups:
            return Answer(404, {'message': f'Usergroup {name} is not available'})
        sent = body['config']['usergroup'][name] if body else None
        if rest == ['members']:
            self.usergroups[name]['members'][sent['username']] = sent['role']
            return Answer(201)
        if rest == ['members', '_remove']:
            del self.usergroups[name]['members'][sent['username']]
            return Answer(204)
        if rest == ['_delete']:
            del self.usergroups[name]
            return Answer(204)
        return Answer(200, {'config': {'usergroup': {name: self.usergroups[name]}}})


def stand_in_luna(monkeypatch) -> Luna:
    """Luna behind trixd's /luna route, and trixd's own routes beside it."""
    stand_in, trixd = Luna(), Trixd()
    monkeypatch.setattr(TrixdRequestHandler, 'call', lambda self, method, path, body=None:
                        stand_in.call(method, path, body) if path.startswith('luna/')
                        else trixd.call(method, path, body))
    stand_in.trixd = trixd
    return stand_in


@pytest.fixture
def luna(monkeypatch):
    return stand_in_luna(monkeypatch)


@pytest.fixture
def rights(luna):
    return LunaAccessHandler(TrixdRequestHandler())


# ── Luna users ──────────────────────────────────────────────────────────

def test_a_directory_person_is_made_a_luna_user_with_the_source_luna_resolved_you_by(rights, luna):
    luna.trixd.users['dave'] = {'uid': 'dave'}
    luna.source = 'ldap'
    rights.ensure_user('dave')
    assert luna.writes == [('POST', 'luna/config/user/dave', {'config': {'user': {'dave': {'source': 'ldap'}}}})]


def test_a_name_the_directory_does_not_have_is_not_made_a_luna_user(rights, luna):
    with pytest.raises(LookupError, match='User ghost is not available'):
        rights.ensure_user('ghost')
    assert luna.writes == []


def test_without_a_directory_source_of_your_own_no_luna_user_is_made_and_that_is_said(rights, luna):
    luna.trixd.users['dave'] = {'uid': 'dave'}
    luna.source = 'local'
    assert rights.ensure_user('dave').startswith('Luna resolves you through local, not the directory')
    assert luna.writes == []


def test_without_a_directory_source_of_your_own_no_role_is_given_to_a_person_luna_does_not_know(rights, luna):
    luna.trixd.users['dave'] = {'uid': 'dave'}
    luna.source = 'local'
    with pytest.raises(Invalid, match='Luna resolves you through local'):
        rights.save_usergroup('physics', {'members': {'carol': 'reader', 'dave': 'reader'}})
    assert luna.writes == []


def test_a_name_that_would_read_as_another_path_never_reaches_luna(rights, luna):
    with pytest.raises(Invalid, match='should be a valid name'):
        rights.save_usergroup('physics', {'members': {'carol': 'reader', 'carol/_delete': 'reader'}})
    assert luna.writes == [] and 'carol' in luna.users
    assert not [path for path in luna.reads if '_delete' in path]


def test_a_luna_that_will_not_say_who_you_are_is_shown_with_its_reason(rights, luna, monkeypatch):
    luna.trixd.users['dave'] = {'uid': 'dave'}
    answer = luna.answer
    monkeypatch.setattr(luna, 'answer', lambda method, path, body:
                        Answer(403, {'message': 'user is not permitted'}) if path == 'luna/whoami'
                        else answer(method, path, body))
    with pytest.raises(Exception, match='Error user is not permitted while asking Luna who you are, '
                                        'received status code 403'):
        rights.ensure_user('dave')
    assert luna.writes == []


def test_a_luna_user_already_there_is_left_alone(rights, luna):
    rights.ensure_user('carol')
    assert luna.writes == []


def test_what_luna_refuses_is_shown_with_its_reason(rights, luna):
    luna.trixd.users['dave'] = {'uid': 'dave'}
    luna.refuse = 'user is not permitted: that is for rootus and admin users'
    with pytest.raises(Exception, match='user is not permitted: that is for rootus and admin users'):
        rights.ensure_user('dave')
    assert 'dave' not in luna.users


def test_a_person_who_left_the_directory_leaves_luna_too(rights, luna):
    assert rights.remove_user('carol') == ''
    assert 'carol' not in luna.users
    assert [path for _, path, _ in luna.writes] == ['luna/config/user/carol/_delete']


def test_a_person_luna_never_knew_needs_no_removal(rights, luna):
    assert rights.remove_user('ghost') == ''
    assert luna.writes == []


def test_a_local_luna_user_is_never_removed(rights, luna):
    luna.users['carol'] = {'source': 'local'}
    left = rights.remove_user('carol')
    assert left.startswith('Luna still has user carol: its source is local, not the directory')
    assert 'carol' in luna.users and luna.writes == []


def test_when_luna_refuses_the_removal_the_user_is_said_to_be_still_there(rights, luna):
    luna.refuse = 'user is not permitted: that is for rootus and admin users'
    assert rights.remove_user('carol') == (
        'Luna still has user carol: user is not permitted: that is for rootus and admin users, '
        'received status code 403')
    assert 'carol' in luna.users


def test_a_person_who_is_not_a_luna_admin_is_told_that_the_luna_user_stays(rights, luna):
    luna.admin = False
    assert rights.remove_user('carol') == (
        'Luna still has user carol, if it had one: you may not look it up or remove it '
        '(user is not permitted: that is for rootus and admin users, received status code 403)')
    assert 'carol' in luna.users and luna.writes == []


def test_a_luna_that_cannot_be_asked_leaves_the_user_and_says_so(rights, luna, monkeypatch):
    monkeypatch.setattr(luna, 'answer', lambda method, path, body: Answer(502, {'message': 'Luna did not answer'}))
    assert rights.remove_user('carol') == (
        'Luna may still have user carol: it could not be looked up, Luna did not answer, received status code 502')


def test_a_trixd_without_the_route_to_luna_is_not_read_as_luna_not_knowing_them(rights, luna):
    luna.no_route = True
    assert rights.remove_user('carol') == (
        'Luna may still have user carol: trixd answered 404 on its route to Luna, so Luna was not asked')
    assert 'carol' in luna.users


def test_a_trixd_without_the_route_to_luna_is_an_error_and_never_an_empty_answer(rights, luna):
    luna.no_route = True
    for asked in (rights.usergroups, lambda: rights.delete_usergroup('physics')):
        with pytest.raises(Declined, match='trixd answered 404 on its route to Luna, so Luna was not asked') as raised:
            asked()
        assert raised.value.status == 404


# ── usergroups ──────────────────────────────────────────────────────────

def test_no_usergroups_is_an_empty_list_not_an_error(rights, luna):
    luna.usergroups.clear()
    assert rights.usergroups() == []


def test_a_new_usergroup_is_made_and_its_members_given_their_roles(rights, luna):
    luna.trixd.users['dave'] = {'uid': 'dave'}
    rights.save_usergroup('chemistry', {'comment': None, 'hardware': True,
                                        'members': {'carol': 'admin', 'dave': 'operator'}}, create=True)
    assert luna.writes == [
        ('POST', 'luna/config/user/dave', {'config': {'user': {'dave': {'source': 'pam'}}}}),
        ('POST', 'luna/config/usergroup/chemistry', {'config': {'usergroup': {'chemistry': {'comment': None, 'hardware': True}}}}),
        ('POST', 'luna/config/usergroup/chemistry/members', {'config': {'usergroup': {'chemistry': {'username': 'carol', 'role': 'admin'}}}}),
        ('POST', 'luna/config/usergroup/chemistry/members', {'config': {'usergroup': {'chemistry': {'username': 'dave', 'role': 'operator'}}}})]


def test_a_member_nobody_knows_stops_the_save_before_anything_changes(rights, luna):
    with pytest.raises(LookupError, match='User ghost is not available'):
        rights.save_usergroup('chemistry', {'members': {'carol': 'admin', 'ghost': 'reader'}}, create=True)
    assert luna.writes == []
    assert 'chemistry' not in luna.usergroups


def test_a_save_that_stops_halfway_says_what_was_done(rights, luna):
    luna.users['erin'] = {'source': 'pam'}
    luna.refuse_path = '/members/_remove'
    with pytest.raises(HalfDone) as raised:
        rights.save_usergroup('physics', {'members': {'erin': 'reader'}})
    assert 'while taking carol out of usergroup physics' in str(raised.value)
    assert 'Done before that: giving erin the role reader in usergroup physics' in str(raised.value)


def test_an_edit_sends_only_what_differs(rights, luna):
    luna.usergroups['physics']['members']['erin'] = 'reader'
    luna.users['erin'] = {'source': 'pam'}
    rights.save_usergroup('physics', {'comment': None, 'hardware': False,
                                      'members': {'carol': 'manager', 'erin': 'reader'}})
    assert luna.writes == [
        ('POST', 'luna/config/usergroup/physics/members', {'config': {'usergroup': {'physics': {'username': 'carol', 'role': 'manager'}}}})]


def test_a_member_left_out_is_taken_out(rights, luna):
    rights.save_usergroup('physics', {'members': {}})
    assert luna.writes == [
        ('POST', 'luna/config/usergroup/physics/members/_remove', {'config': {'usergroup': {'physics': {'username': 'carol'}}}})]
    assert luna.usergroups['physics']['members'] == {}


def test_an_edit_of_a_usergroup_that_is_gone_does_not_create_it_again(rights, luna):
    with pytest.raises(LookupError, match='The usergroup ghosts no longer exists'):
        rights.save_usergroup('ghosts', {'comment': 'back again', 'members': {'carol': 'reader'}})
    assert luna.writes == [] and 'ghosts' not in luna.usergroups


def test_creating_a_usergroup_that_is_there_is_refused_before_luna_is_changed(rights, luna):
    with pytest.raises(Exception, match='Usergroup physics already exists'):
        rights.save_usergroup('physics', {'members': {}}, create=True)
    assert luna.writes == []
