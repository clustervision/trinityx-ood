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
    A stand-in for Luna behind trixd's /luna route: users, usergroups with members and the
    map of directory groups, as Luna answers them. Every call that changed something is
    remembered.
    """

    def __init__(self):
        self.users = {'carol': {'source': 'pam'}}
        self.usergroups = {'physics': {'name': 'physics', 'comment': None, 'hardware': False,
                                       'members': {'carol': 'reader'}}}
        # the directory groups Luna gives a role, as its usergroupmap lists them
        self.map = []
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
        # the usergroups whose members it shows to, and takes from, someone it shows no more
        self.readable = set()
        # the usergroups the signed-in person is in, as whoami lists them
        self.mine = {}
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
            return Answer(200, {'user': 'admin', 'id': 3, 'source': self.source, 'admin': self.admin,
                                'usergroups': self.mine})
        parts = path.split('/')[2:]
        if method != 'GET' or parts[-1].startswith('_'):
            self.writes.append((method, path, body))
            if self.refuse:
                return Answer(403, {'message': self.refuse})
            if self.refuse_path and path.endswith(self.refuse_path):
                return Answer(403, {'message': f'refused {self.refuse_path}'})
        kind = parts[0]
        if not self.admin and not (parts[2:3] == ['members'] and parts[1] in self.readable):
            return Answer(403, {'message': f'{kind} is not permitted: that is for rootus and admin users'})
        if kind == 'user':
            return self.user(method, parts[1:], body)
        if kind == 'usergroupmap':
            return self.mapped(parts[1:], body)
        return self.usergroup(method, parts[1:], body)

    def mapped(self, parts, body):
        if body is None:
            if not self.map:
                return Answer(404, {'message': 'No usergroup map entries available'})
            return Answer(200, {'config': {'usergroupmap': self.map}})
        sent = body['config']['usergroupmap']
        key = (sent['source'], sent['external_group'])
        there = [entry for entry in self.map if (entry['source'], entry['external_group']) == key]
        if parts == ['_remove']:
            if not there:
                return Answer(404, {'message': f'Map entry {key[0]} {key[1]} is not available'})
            self.map.remove(there[0])
            return Answer(204)
        if sent['usergroup'] not in self.usergroups:
            return Answer(404, {'message': f"Usergroup {sent['usergroup']} is not available"})
        if there:
            there[0].update(sent)
            return Answer(204)
        self.map.append(dict(sent))
        return Answer(201)

    def user(self, method, parts, body):
        # Luna answers every user with its flags
        users = {name: {'admin': False, **user} for name, user in self.users.items()}
        if not parts:
            return Answer(200, {'config': {'user': users}}) if users else Answer(404, {'message': 'No users available'})
        name = parts[0]
        if method == 'POST':
            created = name not in self.users
            self.users.setdefault(name, {}).update(body['config']['user'][name])
            return Answer(201 if created else 204, {'message': f'User {name} created.'})
        if name not in self.users:
            return Answer(404, {'message': f'User {name} is not available'})
        if parts[-1] == '_delete':
            del self.users[name]
            return Answer(204)
        return Answer(200, {'config': {'user': {name: users[name]}}})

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
        if rest == ['members'] and method == 'GET':
            return Answer(200, {'config': {'usergroup': {name: {'members': self.usergroups[name]['members']}}}})
        if rest == ['members']:
            if sent['username'] not in self.users:
                return Answer(404, {'message': f"User {sent['username']} is not available"})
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
    rights.give_user('dave', 'physics', 'reader')
    assert luna.writes[0] == ('POST', 'luna/config/user/dave', {'config': {'user': {'dave': {'source': 'ldap'}}}})


def test_a_name_the_directory_does_not_have_is_not_made_a_luna_user(rights, luna):
    with pytest.raises(LookupError, match='User ghost is not available'):
        rights.give_user('ghost', 'physics', 'reader')
    assert luna.writes == []


def test_without_a_directory_source_of_your_own_no_role_is_given_to_a_person_luna_does_not_know(rights, luna):
    luna.trixd.users['dave'] = {'uid': 'dave'}
    luna.source = 'local'
    with pytest.raises(Invalid, match='Luna resolves you through local'):
        rights.give_user('dave', 'physics', 'reader')
    assert luna.writes == []


def test_a_name_that_would_read_as_another_path_never_reaches_luna(rights, luna):
    with pytest.raises(Invalid, match='should be a valid name'):
        rights.give_user('carol/_delete', 'physics', 'reader')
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
        rights.give_user('dave', 'physics', 'reader')
    assert luna.writes == []


def test_a_luna_user_already_there_is_left_alone(rights, luna):
    rights.give_user('carol', 'physics', 'manager')
    assert [path for _, path, _ in luna.writes] == ['luna/config/usergroup/physics/members']


def test_what_luna_refuses_is_shown_with_its_reason(rights, luna):
    luna.trixd.users['dave'] = {'uid': 'dave'}
    luna.refuse = 'user is not permitted: that is for rootus and admin users'
    with pytest.raises(Exception, match='user is not permitted: that is for rootus and admin users'):
        rights.give_user('dave', 'physics', 'reader')
    assert 'dave' not in luna.users


def test_a_luna_user_that_may_not_be_looked_up_does_not_stop_the_membership(rights, luna):
    luna.admin, luna.readable = False, {'physics'}
    rights.give_user('carol', 'physics', 'operator')
    assert luna.usergroups['physics']['members'] == {'carol': 'operator'}
    assert [path for _, path, _ in luna.writes] == ['luna/config/usergroup/physics/members']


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


def test_a_new_usergroup_is_made_without_members(rights, luna):
    rights.save_usergroup('chemistry', {'comment': None, 'hardware': True,
                                        'members': {'carol': 'admin'}}, create=True)
    assert luna.writes == [
        ('POST', 'luna/config/usergroup/chemistry', {'config': {'usergroup': {'chemistry': {'comment': None, 'hardware': True}}}})]


def test_an_edit_sends_only_what_differs(rights, luna):
    rights.save_usergroup('physics', {'comment': None, 'hardware': False})
    assert luna.writes == []
    rights.save_usergroup('physics', {'comment': 'Physics department', 'hardware': False})
    assert luna.writes == [
        ('POST', 'luna/config/usergroup/physics', {'config': {'usergroup': {'physics': {'comment': 'Physics department'}}}})]


def test_an_edit_of_a_usergroup_that_is_gone_does_not_create_it_again(rights, luna):
    with pytest.raises(LookupError, match='The usergroup ghosts no longer exists'):
        rights.save_usergroup('ghosts', {'comment': 'back again'})
    assert luna.writes == [] and 'ghosts' not in luna.usergroups


def test_creating_a_usergroup_that_is_there_is_refused_before_luna_is_changed(rights, luna):
    with pytest.raises(Exception, match='Usergroup physics already exists'):
        rights.save_usergroup('physics', {}, create=True)
    assert luna.writes == []


# ── what Luna shows someone it does not show everything ─────────────────

def a_thousand_usergroups(luna):
    for number in range(1000):
        luna.usergroups[f'team{number}'] = {'name': f'team{number}', 'comment': None, 'hardware': False,
                                            'members': {'carol': 'reader'}}


def test_when_luna_shows_all_usergroups_one_read_is_made(rights, luna):
    a_thousand_usergroups(luna)
    assert len(rights.manageable()) == 1001
    assert luna.reads == ['luna/config/usergroup']


def test_when_luna_refuses_the_list_the_reads_are_two_plus_the_persons_own_usergroups(rights, luna):
    a_thousand_usergroups(luna)
    luna.admin, luna.mine = False, {'physics': 'admin', 'team1': 'reader', 'team2': 'reader'}
    luna.readable = {'physics'}
    assert rights.manageable() == [{'name': 'physics', 'members': {'carol': 'reader'}}]
    assert luna.reads == ['luna/config/usergroup', 'luna/whoami', 'luna/config/usergroup/physics/members',
                          'luna/config/usergroup/team1/members', 'luna/config/usergroup/team2/members']


def test_a_usergroup_the_person_is_in_but_may_not_read_is_left_out(rights, luna):
    luna.usergroups['chemistry'] = {'name': 'chemistry', 'comment': None, 'hardware': False, 'members': {}}
    luna.admin, luna.mine, luna.readable = False, {'physics': 'admin', 'chemistry': 'reader'}, {'physics'}
    assert [usergroup['name'] for usergroup in rights.manageable()] == ['physics']


def test_with_no_usergroup_readable_the_answer_is_lunas_refusal_of_the_list(rights, luna):
    luna.admin, luna.mine = False, {'physics': 'reader'}
    with pytest.raises(Declined, match='usergroup is not permitted: that is for rootus and admin users') as raised:
        rights.manageable()
    assert raised.value.status == 403


# ── roles ───────────────────────────────────────────────────────────────

def test_a_role_moved_to_another_usergroup_is_given_there_before_it_is_taken_here(rights, luna):
    luna.usergroups['chemistry'] = {'name': 'chemistry', 'comment': None, 'hardware': False, 'members': {}}
    rights.give_user('carol', 'chemistry', 'operator', was='physics')
    assert [path for _, path, _ in luna.writes] == ['luna/config/usergroup/chemistry/members',
                                                   'luna/config/usergroup/physics/members/_remove']
    assert luna.usergroups['physics']['members'] == {}
    assert luna.usergroups['chemistry']['members'] == {'carol': 'operator'}


def test_a_move_that_stops_halfway_says_what_was_done(rights, luna):
    luna.usergroups['chemistry'] = {'name': 'chemistry', 'comment': None, 'hardware': False, 'members': {}}
    luna.refuse_path = '/members/_remove'
    with pytest.raises(HalfDone) as raised:
        rights.give_user('carol', 'chemistry', 'reader', was='physics')
    assert 'while taking carol out of usergroup physics' in str(raised.value)
    assert 'Done before that: giving carol the role reader in usergroup chemistry' in str(raised.value)


def test_a_role_taken_leaves_the_luna_user(rights, luna):
    rights.take_user('carol', 'physics')
    assert luna.writes == [
        ('POST', 'luna/config/usergroup/physics/members/_remove', {'config': {'usergroup': {'physics': {'username': 'carol'}}}})]
    assert luna.usergroups['physics']['members'] == {} and 'carol' in luna.users


def test_a_role_for_a_directory_group_is_a_map_entry_with_the_source_luna_resolved_you_by(rights, luna):
    luna.source = 'ldap'
    rights.give_group('hpc', 'physics', 'operator')
    assert luna.writes == [('POST', 'luna/config/usergroupmap', {'config': {'usergroupmap': {
        'source': 'ldap', 'external_group': 'hpc', 'usergroup': 'physics', 'role': 'operator'}}})]
    assert luna.trixd.writes == []


def test_a_second_role_for_a_directory_group_replaces_the_first(rights, luna):
    luna.usergroups['chemistry'] = {'name': 'chemistry', 'comment': None, 'hardware': False, 'members': {}}
    rights.give_group('hpc', 'physics', 'operator')
    rights.give_group('hpc', 'chemistry', 'reader')
    assert luna.map == [{'source': 'pam', 'external_group': 'hpc', 'usergroup': 'chemistry', 'role': 'reader'}]
    assert rights.usergroup_map() == luna.map


def test_a_group_the_directory_does_not_have_gets_no_role(rights, luna):
    with pytest.raises(LookupError, match='Group ghosts is not available'):
        rights.give_group('ghosts', 'physics', 'reader')
    assert luna.writes == []


def test_without_a_directory_source_of_your_own_a_new_group_row_is_refused_with_the_reason(rights, luna):
    luna.source = 'ini'
    with pytest.raises(Invalid, match='Luna resolves you through ini, not the directory'):
        rights.give_group('hpc', 'physics', 'reader')
    assert luna.writes == []


def test_changing_and_removing_a_groups_role_use_the_rows_own_source(rights, luna):
    luna.map.append({'source': 'ldap', 'external_group': 'hpc', 'usergroup': 'physics', 'role': 'reader'})
    luna.source = 'ini'
    rights.give_group('hpc', 'physics', 'manager', source='ldap')
    assert luna.map == [{'source': 'ldap', 'external_group': 'hpc', 'usergroup': 'physics', 'role': 'manager'}]
    rights.take_group('hpc', 'ldap')
    assert luna.map == [] and rights.usergroup_map() == []
    assert 'luna/whoami' not in luna.reads
