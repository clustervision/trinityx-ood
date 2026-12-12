"""
test_trixd_requests.py — TRIX-2391

The users app manages users and groups through trixd as the signed-in person. These
tests pin what it sends: the form's LDAP names as trixd's directory fields, a create that
never overwrites, a role through trixd's own users, the role trixd applies, and what was
done when only the first of two steps worked.
"""

import pytest

pytest.importorskip('toml')

import trixd_client
from trixd_requests import HalfDone, Invalid, TrixdRequestHandler, named


class Answer:
    """What requests answers with, as far as the handler reads it."""

    def __init__(self, status_code, body=None):
        self.status_code = status_code
        self.body = body
        self.text = str(body)

    def json(self):
        return self.body


class Trixd:
    """
    A stand-in for trixd's directory and identity routes, holding users, groups, stored
    roles and the roles GROUP_ROLES gives, and remembering every call that changed something.
    """

    def __init__(self):
        self.users = {'carol': {'uid': 'carol', 'cn': 'carol', 'uidNumber': '1052',
                                'loginShell': '/bin/bash', 'memberOf': ['carol'],
                                'passwordState': 'configured'}}
        self.groups = {'hpc': {'cn': 'hpc', 'gidNumber': '2000', 'member': ['carol']}}
        self.roles = {'carol': 'reader'}
        # what a group gives, as trixd's GROUP_ROLES would
        self.by_group = {}
        # the users trixd holds as disabled: no role is applied to them
        self.disabled = set()
        self.refuse_roles = None
        # a trixd from before it said which role it applies
        self.says_applied = True
        # the (method, path) trixd gives no answer to
        self.lost = None
        self.writes = []

    def effective(self, who):
        ladder = ('none', 'reader', 'operator', 'manager')
        if who in self.disabled:
            return 'none'
        if self.roles.get(who) not in (None,) + ladder:
            return self.roles[who]
        return max(self.roles.get(who, 'none'), self.by_group.get(who, 'none'), key=ladder.index)

    def call(self, method, path, body=None):
        if (method, path) == self.lost:
            raise trixd_client.Unanswered('trixd did not answer: connection refused')
        if method != 'GET':
            self.writes.append((method, path, body))
        kind, _, name = path.partition('/')
        if path == 'identity/users':
            users = [{'name': who, 'role': self.roles.get(who, 'none'), 'effective': self.effective(who),
                      'enabled': True, 'local': False} for who in sorted(set(self.roles) | set(self.by_group))]
            if not self.says_applied:
                users = [{key: value for key, value in user.items() if key != 'effective'} for user in users]
            return Answer(200, {'users': users})
        if kind == 'identity':
            who = name.split('/')[1]
            if method == 'PUT':
                if self.refuse_roles:
                    return Answer(403, {'message': self.refuse_roles})
                self.roles[who] = body['role']
                return Answer(200, {'name': who, 'role': body['role']})
            return Answer(200 if self.roles.pop(who, None) else 404, {'deleted': who})
        target, _, name = name.partition('/')
        held = self.users if target == 'users' else self.groups
        if not name:
            if method == 'POST':
                key = body['username'] if target == 'users' else body['groupname']
                if key in held:
                    return Answer(400, {'message': f'{target[:-1]} {key} already exists'})
                held[key] = {'uid' if target == 'users' else 'cn': key}
                return Answer(201, held[key])
            return Answer(200, [dict(item) for item in held.values()])
        if name not in held:
            return Answer(404, {'message': f'no {target[:-1]} named {name}'})
        if method == 'DELETE':
            del held[name]
        return Answer(200, dict(held.get(name, {})))


@pytest.fixture
def trixd(monkeypatch):
    stand_in = Trixd()
    monkeypatch.setattr(TrixdRequestHandler, 'call', lambda self, method, path, body=None:
                        stand_in.call(method, path, body))
    return stand_in


# ── reading ─────────────────────────────────────────────────────────────

def test_a_user_is_listed_with_its_roles_and_the_password_state(trixd):
    trixd.users['dave'] = {'uid': 'dave', 'passwordState': 'unset'}
    listed = {user['uid']: user for user in TrixdRequestHandler().list('users')}
    assert (listed['carol']['role'], listed['carol']['effective']) == ('reader', 'reader')
    assert listed['carol']['passwordState'] == 'configured'
    assert (listed['dave']['role'], listed['dave']['effective']) == ('none', 'none')
    assert listed['dave']['passwordState'] == 'unset'


def test_the_role_a_group_gives_is_shown_beside_the_stored_one(trixd):
    trixd.by_group['carol'] = 'manager'
    carol = TrixdRequestHandler().get('users', 'carol')
    assert (carol['role'], carol['effective']) == ('reader', 'manager')


def test_a_trixd_that_does_not_say_which_role_it_applies_is_not_guessed_for(trixd):
    trixd.says_applied = False
    carol = TrixdRequestHandler().get('users', 'carol')
    assert (carol['role'], carol['effective']) == ('reader', None)


def test_groups_are_listed_as_trixd_answers_them(trixd):
    assert TrixdRequestHandler().list('groups') == [{'cn': 'hpc', 'gidNumber': '2000', 'member': ['carol']}]


def test_a_user_that_is_gone_is_a_lookup_error(trixd):
    with pytest.raises(LookupError, match='no longer exists'):
        TrixdRequestHandler().get('users', 'ghost')


def test_what_trixd_refuses_is_shown_with_its_reason(monkeypatch):
    monkeypatch.setattr(TrixdRequestHandler, 'call', lambda self, method, path, body=None:
                        Answer(403, {'message': 'this needs manager; you hold none'}))
    with pytest.raises(Exception, match='this needs manager; you hold none'):
        TrixdRequestHandler().list('users')


# ── changing ────────────────────────────────────────────────────────────

def test_a_change_goes_as_trixds_field_names_and_only_what_was_sent(trixd):
    TrixdRequestHandler().update('users', 'carol', {
        'loginShell': '/bin/zsh', 'uidNumber': '1060', 'cn': 'Carol Roe', 'sn': None,
        'memberOf': ['carol', 'hpc'], 'userPassword': 'a long passphrase', 'role': 'reader',
        'passwordState': 'configured'})
    assert trixd.writes == [('PATCH', 'directory/users/carol', {
        'shell': '/bin/zsh', 'uid': 1060, 'commonname': 'Carol Roe', 'groups': ['carol', 'hpc'],
        'password': 'a long passphrase'})]


def test_an_update_never_creates_a_name_that_is_gone(trixd):
    with pytest.raises(LookupError, match='no longer exists'):
        TrixdRequestHandler().update('users', 'ghost', {'loginShell': '/bin/bash'})
    assert 'ghost' not in trixd.users


def test_a_create_never_overwrites_a_user_that_is_there(trixd):
    with pytest.raises(Exception, match='user carol already exists'):
        TrixdRequestHandler().create('users', 'carol', {'loginShell': '/bin/zsh', 'role': 'manager'})
    assert trixd.users['carol']['loginShell'] == '/bin/bash'
    assert trixd.roles['carol'] == 'reader'
    assert trixd.writes == [('POST', 'directory/users', {'username': 'carol', 'shell': '/bin/zsh'})]


def test_a_new_user_is_created_and_none_is_not_stored_as_a_role(trixd):
    TrixdRequestHandler().create('users', 'dave', {'loginShell': '/bin/bash', 'role': 'none'})
    assert trixd.writes == [('POST', 'directory/users', {'username': 'dave', 'shell': '/bin/bash'})]


def test_a_role_is_given_through_trixds_own_users(trixd):
    TrixdRequestHandler().update('users', 'carol', {'role': 'manager'})
    assert trixd.writes == [('PUT', 'identity/users/carol', {'role': 'manager'})]
    assert trixd.roles['carol'] == 'manager'


def test_a_new_user_can_be_given_a_role_at_once(trixd):
    TrixdRequestHandler().create('users', 'dave', {'role': 'operator'})
    assert trixd.writes == [('POST', 'directory/users', {'username': 'dave'}),
                            ('PUT', 'identity/users/dave', {'role': 'operator'})]


def test_a_refused_role_after_a_create_says_the_user_was_created(trixd):
    trixd.refuse_roles = 'this needs manager; you hold operator'
    with pytest.raises(HalfDone, match='User dave was created, but the role operator was not given: '
                                       'this needs manager; you hold operator'):
        TrixdRequestHandler().create('users', 'dave', {'role': 'operator'})
    assert 'dave' in trixd.users


def test_a_refused_role_after_a_change_says_the_change_was_made(trixd):
    trixd.refuse_roles = 'this needs manager; you hold operator'
    with pytest.raises(HalfDone, match='User carol was changed, but the role manager was not given'):
        TrixdRequestHandler().update('users', 'carol', {'loginShell': '/bin/zsh', 'role': 'manager'})


def test_a_role_step_trixd_gives_no_answer_to_says_the_change_was_made(trixd):
    trixd.lost = ('PUT', 'identity/users/carol')
    with pytest.raises(HalfDone, match='User carol was changed, but the next step failed: trixd did not answer') as raised:
        TrixdRequestHandler().update('users', 'carol', {'loginShell': '/bin/zsh', 'role': 'manager'})
    assert raised.value.status == 503
    assert 'Tried: trixd address' in str(raised.value)
    assert trixd.writes == [('PATCH', 'directory/users/carol', {'shell': '/bin/zsh'})]


def test_roles_that_cannot_be_read_stop_a_change_before_anything_is_made(trixd):
    trixd.lost = ('GET', 'identity/users')
    for change in (lambda: TrixdRequestHandler().update('users', 'carol', {'loginShell': '/bin/zsh', 'role': 'manager'}),
                   lambda: TrixdRequestHandler().create('users', 'dave', {'role': 'manager'})):
        with pytest.raises(trixd_client.Unanswered):
            change()
    assert trixd.writes == []


def test_a_role_left_under_a_name_is_not_taken_over_by_a_new_user(trixd):
    trixd.roles['dave'] = 'manager'
    TrixdRequestHandler().create('users', 'dave', {'role': 'none'})
    assert trixd.writes == [('POST', 'directory/users', {'username': 'dave'}),
                            ('PUT', 'identity/users/dave', {'role': 'none'})]


def test_a_refused_role_alone_is_a_plain_error(trixd):
    trixd.refuse_roles = 'this needs manager; you hold operator'
    with pytest.raises(Exception, match='while giving carol the role manager') as raised:
        TrixdRequestHandler().update('users', 'carol', {'role': 'manager'})
    assert not isinstance(raised.value, HalfDone)


def test_nothing_changed_sends_nothing(trixd):
    TrixdRequestHandler().update('users', 'carol', {'loginShell': None, 'role': None})
    assert trixd.writes == []


@pytest.mark.parametrize('value', ['twelve', '12.5', 12.5, ['1060'], True])
def test_a_number_that_is_not_one_is_refused_before_trixd_is_asked(trixd, value):
    with pytest.raises(Invalid, match='uidNumber should be a number'):
        TrixdRequestHandler().update('users', 'carol', {'uidNumber': value})
    assert trixd.writes == []


@pytest.mark.parametrize('name', ['', '.', '..', 'a/b', 'carol/_delete', 'carol?x', 'carol#x', '%2e%2e', None, 7])
def test_a_name_that_would_read_as_another_path_is_turned_down(name):
    with pytest.raises(Invalid, match='should be a valid name'):
        named(name)


def test_an_ordinary_name_passes_as_it_is():
    assert [named(name) for name in ('carol', 'node001', 'Domain Users', 'a.b-c_d')] == [
        'carol', 'node001', 'Domain Users', 'a.b-c_d']


def test_a_group_change_goes_as_gid_and_members(trixd):
    TrixdRequestHandler().update('groups', 'hpc', {'gidNumber': '2001', 'member': ['carol', 'dave']})
    TrixdRequestHandler().create('groups', 'gpu', {'member': ['carol']})
    assert trixd.writes == [
        ('PATCH', 'directory/groups/hpc', {'gid': 2001, 'members': ['carol', 'dave']}),
        ('POST', 'directory/groups', {'groupname': 'gpu', 'members': ['carol']})]


def test_deleting_a_user_takes_their_role_with_them(trixd):
    TrixdRequestHandler().delete('users', 'carol')
    assert trixd.writes == [('DELETE', 'directory/users/carol', None),
                            ('DELETE', 'identity/users/carol', None)]
    assert 'carol' not in trixd.roles


def test_deleting_a_user_without_a_role_is_not_an_error(trixd):
    trixd.users['dave'] = {'uid': 'dave'}
    TrixdRequestHandler().delete('users', 'dave')
    assert 'dave' not in trixd.users


def test_deleting_a_group_leaves_trixds_users_alone(trixd):
    TrixdRequestHandler().delete('groups', 'hpc')
    assert trixd.writes == [('DELETE', 'directory/groups/hpc', None)]
