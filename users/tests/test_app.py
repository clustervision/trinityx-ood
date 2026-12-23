"""
test_app.py — TRIX-2391, TRIX-2397

The users app's own routes with trixd and Luna behind it stood in for: what reaches the
browser, what the forms offer, what a submitted form turns into and in which order, and
what a person sees when trixd will not take their sign-in or answers a call with an error.
"""

import os
import pwd
import re

import pytest

pytest.importorskip('toml')

import trixd_client
from trixd_requests import TrixdRequestHandler

from tests.test_luna_access import stand_in_luna
from tests.test_trixd_requests import Answer

NOWHERE = {'endpoint': 'localhost:7071', 'protocol': 'http', 'verify': False,
           'socket': '/run/trixd/peercred.sock', 'file': None}
HTML = {'Accept': 'text/html'}
TRIED = ('. Tried: trixd address http://localhost:7071 (the default, as no trixd ini is readable), '
         'peercred socket /run/trixd/peercred.sock')


@pytest.fixture
def luna(monkeypatch):
    return stand_in_luna(monkeypatch)


@pytest.fixture
def trixd(luna):
    return luna.trixd


@pytest.fixture
def source(monkeypatch):
    """The account the tile signs in to trixd with; peercred unless a test says otherwise."""
    chosen = {'source': trixd_client.PEERCRED}
    monkeypatch.setattr(trixd_client, 'place', lambda: dict(NOWHERE))
    monkeypatch.setattr(trixd_client, 'choose', lambda where: chosen['source'])
    monkeypatch.setattr(trixd_client.Trixd, 'token', lambda self, fresh=False: 'a token')
    return chosen


@pytest.fixture
def client(trixd, source):
    import app
    app.app.config['TESTING'] = True
    return app.app.test_client()


@pytest.fixture
def order(luna, monkeypatch):
    """Every change sent to trixd or to Luna behind it, in the order it was sent."""
    sent = []
    stand_in = TrixdRequestHandler.call

    def call(self, method, path, body=None):
        if method != 'GET' or path.rsplit('/', 1)[-1] in ('_delete', '_remove'):
            sent.append((method, path))
        return stand_in(self, method, path, body)
    monkeypatch.setattr(TrixdRequestHandler, 'call', call)
    return sent


# ── users and groups, TRIX-2391 ─────────────────────────────────────────

def test_the_user_list_carries_both_roles_and_password_state_and_no_hash(client):
    users = client.get('/users').get_json()
    assert users == [{'uid': 'carol', 'cn': 'carol', 'uidNumber': '1052', 'loginShell': '/bin/bash',
                      'memberOf': ['carol'], 'passwordState': 'configured',
                      'role': 'reader', 'effective': 'reader'}]


def test_a_role_a_group_gives_is_listed_as_the_role_applied(client, trixd):
    trixd.by_group['carol'] = 'manager'
    carol = client.get('/users').get_json()[0]
    assert (carol['role'], carol['effective']) == ('reader', 'manager')


def test_the_user_form_has_no_role_field(client):
    page = client.get('/modal/users/update/carol').get_data(as_text=True)
    assert 'Password is configured; enter a new one to change it' in page
    assert 'role' not in page
    assert 'role' not in client.get('/modal/users/create').get_data(as_text=True)


def test_a_role_posted_with_a_user_form_is_not_written(client, trixd):
    answer = client.post('/action/users/carol/_update', json={'uid': 'carol', 'loginShell': '/bin/zsh', 'role': 'manager'})
    assert answer.status_code == 200
    assert trixd.writes == [('PATCH', 'directory/users/carol', {'shell': '/bin/zsh'})]
    answer = client.post('/action/users/_create', json={'uid': 'dave', 'role': 'manager'})
    assert answer.status_code == 200
    assert trixd.roles == {'carol': 'reader'}


def test_the_group_form_has_no_role(client):
    assert 'role-select' not in client.get('/modal/groups/update/hpc').get_data(as_text=True)


def test_a_submitted_form_changes_only_what_differs(client, trixd):
    answer = client.post('/action/users/carol/_update', json={
        'uid': 'carol', 'cn': 'carol', 'uidNumber': '1052', 'loginShell': '/bin/zsh',
        'userPassword': '', 'memberOf': ['carol']})
    assert answer.status_code == 200
    assert trixd.writes == [('PATCH', 'directory/users/carol', {'shell': '/bin/zsh'})]


def test_groups_left_as_they_are_are_not_sent_and_changed_ones_are(client, trixd):
    trixd.users['carol']['memberOf'] = ['carol', 'hpc']
    client.post('/action/users/carol/_update', json={'uid': 'carol', 'memberOf': ['hpc', 'carol']})
    assert trixd.writes == []
    client.post('/action/users/carol/_update', json={'uid': 'carol', 'memberOf': []})
    assert trixd.writes == [('PATCH', 'directory/users/carol', {'groups': []})]


def test_an_update_of_a_user_that_is_gone_creates_nothing(client, trixd, luna):
    answer = client.post('/action/users/ghost/_update', json={'uid': 'ghost', 'loginShell': '/bin/zsh'})
    assert answer.status_code == 404
    assert 'ghost' not in trixd.users
    assert trixd.writes == [] and luna.writes == []


def test_creating_a_name_that_is_taken_changes_nothing(client, trixd, luna):
    answer = client.post('/action/users/_create', json={'uid': 'carol', 'loginShell': '/bin/zsh'})
    assert answer.status_code == 400
    assert 'user carol already exists' in answer.get_json()['message']
    assert trixd.users['carol']['loginShell'] == '/bin/bash'
    assert luna.writes == []


# ── Luna's rights, TRIX-2397 ────────────────────────────────────────────

def test_the_page_has_the_luna_tabs_and_says_which_trixd_account_it_uses(client, monkeypatch):
    monkeypatch.setattr(trixd_client.pwd, 'getpwuid', lambda uid: pwd.struct_passwd(('admin',) + ('',) * 6))
    page = client.get('/', headers=HTML).get_data(as_text=True)
    assert 'id="usergroups-tab"' in page and 'id="roles-tab"' in page
    assert 'trixd: signed in as admin</div>' in page
    # never laid over the page's tables: on the footer's row only where the three texts fit
    assert 'position:fixed' not in page
    narrow, wide = page.partition('<style>.tx-account')[2].partition('@media (min-width:1200px)')[::2]
    assert 'margin-top:-' in wide and 'margin' not in narrow


def test_the_page_asks_neither_daemon_who_you_are(client, luna, monkeypatch):
    asked, call = [], luna.trixd.call
    monkeypatch.setattr(luna.trixd, 'call', lambda method, path, body=None:
                        asked.append(path) or call(method, path, body))
    assert client.get('/', headers=HTML).status_code == 200
    assert asked == [] and luna.reads == []


def test_a_new_person_goes_into_the_directory_and_luna_is_not_asked(client, luna, order):
    answer = client.post('/action/users/_create', json={'uid': 'dave', 'loginShell': '/bin/bash'})
    assert answer.status_code == 200
    assert order == [('POST', 'directory/users')]
    assert luna.reads == [] and 'dave' not in luna.users


def test_a_deleted_person_leaves_the_directory_and_then_luna(client, luna, order):
    answer = client.post('/action/users/carol/_delete')
    assert answer.status_code == 200
    assert answer.get_json() == {'message': 'users carol deleted successfully'}
    assert order == [('DELETE', 'directory/users/carol'), ('DELETE', 'identity/users/carol'),
                     ('GET', 'luna/config/user/carol/_delete')]
    assert 'carol' not in luna.users and 'carol' not in luna.trixd.users


def test_when_luna_refuses_the_delete_still_succeeds_and_says_luna_has_the_user(client, luna):
    luna.refuse = 'user is not permitted: that is for rootus and admin users'
    answer = client.post('/action/users/carol/_delete')
    assert answer.status_code == 200
    said = answer.get_json()
    assert said['warning'] is True
    assert said['message'] == ('User carol was deleted. Luna still has user carol: user is not permitted: '
                               'that is for rootus and admin users, received status code 403')
    assert 'carol' not in luna.trixd.users and 'carol' in luna.users


def test_a_local_luna_user_stays_when_the_person_is_deleted(client, luna, order):
    luna.users['carol'] = {'source': 'local'}
    answer = client.post('/action/users/carol/_delete')
    assert answer.status_code == 200
    assert 'Luna still has user carol: its source is local' in answer.get_json()['message']
    assert ('GET', 'luna/config/user/carol/_delete') not in order
    assert 'carol' in luna.users and 'carol' not in luna.trixd.users


def test_without_a_route_to_luna_the_delete_says_luna_was_not_asked(client, luna):
    luna.no_route = True
    answer = client.post('/action/users/carol/_delete')
    assert answer.status_code == 200
    assert answer.get_json()['message'] == (
        'User carol was deleted. Luna may still have user carol: trixd answered 404 on its route '
        'to Luna, so Luna was not asked')
    assert 'carol' not in luna.trixd.users


def test_a_sign_in_lost_before_luna_does_not_hide_that_the_person_is_gone(client, luna, monkeypatch):
    def lost(method, path, body):
        raise trixd_client.Unanswered('trixd did not answer')
    monkeypatch.setattr(luna, 'answer', lost)
    answer = client.post('/action/users/carol/_delete')
    assert answer.status_code == 200
    assert answer.get_json()['message'] == (
        'User carol was deleted. Luna may still have user carol: Luna was not asked, trixd did not answer' + TRIED)
    assert 'carol' not in luna.trixd.users


def test_a_person_luna_never_knew_is_deleted_without_a_remark(client, luna, order):
    luna.trixd.users['dave'] = {'uid': 'dave'}
    answer = client.post('/action/users/dave/_delete')
    assert answer.get_json() == {'message': 'users dave deleted successfully'}
    assert ('GET', 'luna/config/user/dave/_delete') not in order


def test_luna_is_still_asked_when_the_role_could_not_be_removed(client, trixd, luna, monkeypatch):
    call = trixd.call
    monkeypatch.setattr(trixd, 'call', lambda method, path, body=None:
                        Answer(403, {'message': 'this needs manager; you hold operator'})
                        if (method, path) == ('DELETE', 'identity/users/carol') else call(method, path, body))
    answer = client.post('/action/users/carol/_delete')
    assert answer.status_code == 403
    assert answer.get_json()['message'].startswith('User carol was deleted from the directory, but its trixd role')
    assert 'carol' not in luna.users


def test_a_deleted_directory_group_takes_its_map_entry_with_it(client, luna):
    luna.trixd.groups['hpc']['member'] = []
    luna.map += [{'source': 'pam', 'external_group': 'hpc', 'usergroup': 'physics', 'role': 'reader'},
                 {'source': 'pam', 'external_group': 'staff', 'usergroup': 'physics', 'role': 'reader'}]
    answer = client.post('/action/groups/hpc/_delete')
    assert answer.get_json() == {'message': 'groups hpc deleted successfully'}
    assert [entry['external_group'] for entry in luna.map] == ['staff']


def test_when_luna_will_not_show_its_map_a_group_is_still_deleted_and_that_is_said(client, luna):
    luna.trixd.groups['hpc']['member'] = []
    luna.admin = False
    answer = client.post('/action/groups/hpc/_delete')
    assert answer.status_code == 200
    said = answer.get_json()
    assert said['warning'] is True
    assert said['message'].startswith('Group hpc was deleted. Luna may still give a group named hpc a role: '
                                      'Error usergroupmap is not permitted')
    assert 'hpc' not in luna.trixd.groups


def test_the_usergroups_tab_lists_members_with_their_roles(client):
    assert client.get('/usergroups').get_json() == [
        {'name': 'physics', 'comment': None, 'hardware': False, 'members': {'carol': 'reader'}}]


def test_when_luna_refuses_the_list_the_usergroups_whose_members_it_shows_are_listed(client, luna):
    luna.usergroups['chemistry'] = {'name': 'chemistry', 'comment': None, 'hardware': False, 'members': {}}
    luna.admin, luna.mine, luna.readable = False, {'physics': 'admin'}, {'physics'}
    assert client.get('/usergroups').get_json() == [{'name': 'physics', 'members': {'carol': 'reader'}}]


def test_a_luna_403_on_the_usergroups_list_with_nothing_readable_answers_403(client, luna):
    luna.admin, luna.mine = False, {'physics': 'reader'}
    answer = client.get('/usergroups')
    assert answer.status_code == 403
    assert 'usergroup is not permitted: that is for rootus and admin users' in answer.get_json()['message']


def test_the_usergroup_form_lists_members_read_only(client, luna):
    luna.map.append({'source': 'pam', 'external_group': 'hpc', 'usergroup': 'physics', 'role': 'operator'})
    page = client.get('/luna/modal/usergroups/update/physics').get_data(as_text=True)
    assert '<tr><td>carol</td><td>user</td><td>reader</td></tr>' in page
    assert '<tr><td>hpc</td><td>directory group</td><td>operator</td></tr>' in page
    assert '<select' not in page and '<button' not in page


def test_a_submitted_usergroup_form_changes_no_member(client, luna):
    answer = client.post('/luna/action/usergroups/_create', json={
        'name': 'chemistry', 'comment': '', 'hardware': False, 'members': {'carol': 'admin'}})
    assert answer.status_code == 200
    answer = client.post('/luna/action/usergroups/physics/_update', json={'comment': 'Physics', 'members': {}})
    assert answer.status_code == 200
    assert luna.usergroups['chemistry']['members'] == {}
    assert luna.usergroups['physics']['members'] == {'carol': 'reader'}
    assert [path for _, path, _ in luna.writes] == ['luna/config/usergroup/chemistry', 'luna/config/usergroup/physics']


def test_a_request_the_app_itself_turns_down_is_a_bad_request_never_a_500(client):
    for route, said in (('/modal/nodes/update/carol', 'Invalid target nodes'),
                        ('/modal/users/rename/carol', 'Invalid mode rename')):
        answer = client.get(route)
        assert answer.status_code == 400, route
        assert said in answer.get_json()['message'], route
    for route, sent, said in (('/action/users/_create', {'cn': 'no name'}, 'should contain username'),
                              ('/action/users/carol/_rename', {}, 'Invalid action rename'),
                              ('/action/nodes/node001/_delete', {}, 'Invalid target nodes'),
                              ('/action/users/carol/_update', {'uid': 'carol', 'uidNumber': 'abc'},
                               'uidNumber should be a number, not abc')):
        answer = client.post(route, json=sent)
        assert answer.status_code == 400, route
        assert said in answer.get_json()['message'], route


def test_a_name_that_would_read_as_another_path_is_a_bad_request_and_nothing_is_asked(client, trixd):
    for route in ('/modal/users/update/%2e%2e', '/modal/groups/update/hpc%3Fx'):
        assert client.get(route).status_code == 400, route
    for route, sent in (('/action/users/_create', {'uid': 'dave/../carol'}),
                        ('/action/users/carol/_update', {'uid': 'carol#x', 'loginShell': '/bin/zsh'}),
                        ('/action/groups/_create', {'cn': '..'}),
                        ('/action/users/%2e%2e/_delete', None)):
        answer = client.post(route, json=sent)
        assert answer.status_code == 400, route
        assert 'should be a valid name' in answer.get_json()['message'], route
    assert trixd.writes == []


def test_the_luna_usergroups_tab_turns_such_a_name_down_too(client, luna):
    for route, sent in (('/luna/action/usergroups/_create', {'name': 'a/b', 'members': {}}),
                        ('/luna/action/usergroups/_delete', {}),
                        ('/roles/action/_assign', {'kind': 'user', 'name': 'carol/_delete', 'role': 'reader', 'usergroup': 'physics'}),
                        ('/roles/action/_assign', {'kind': 'user', 'name': 'carol', 'role': 'reader', 'usergroup': 'a/b'}),
                        ('/roles/action/_remove', {'kind': 'user', 'name': '..', 'usergroup': 'physics'}),
                        ('/roles/action/_assign', {'kind': 'user', 'name': 'carol', 'role': 'owner', 'usergroup': 'physics'}),
                        ('/roles/action/_assign', {'kind': 'node', 'name': 'carol', 'role': 'reader', 'usergroup': 'physics'}),
                        ('/roles/action/_rename', {'kind': 'user', 'name': 'carol'})):
        answer = client.post(route, json=sent)
        assert answer.status_code == 400, route
    assert luna.writes == [] and 'carol' in luna.users


def test_what_the_luna_usergroups_tab_turns_down_itself_is_a_bad_request_too(client):
    answer = client.get('/luna/modal/usergroups/rename/physics')
    assert answer.status_code == 400
    assert 'Invalid mode rename' in answer.get_json()['message']
    taken = client.post('/luna/action/usergroups/_create', json={'name': 'physics', 'members': {}})
    assert taken.status_code == 400
    assert 'Usergroup physics already exists' in taken.get_json()['message']


def test_an_edit_of_a_usergroup_that_is_gone_is_a_404_and_does_not_create_it(client, luna):
    answer = client.post('/luna/action/usergroups/ghosts/_update', json={'comment': 'back', 'members': {}})
    assert answer.status_code == 404
    assert 'ghosts' not in luna.usergroups and luna.writes == []


def test_without_a_route_to_luna_the_usergroups_tab_says_so_and_shows_no_empty_list(client, luna):
    luna.no_route = True
    answer = client.get('/usergroups')
    assert answer.status_code == 404
    assert 'trixd answered 404 on its route to Luna, so Luna was not asked' in answer.get_json()['message']


# ── roles, TRIX-2397 ────────────────────────────────────────────────────

def refusing(monkeypatch, stand_in, said, when=lambda path: True):
    """trixd, or Luna behind it, answers 403 with this message where when says so."""
    call = stand_in.call
    monkeypatch.setattr(stand_in, 'call', lambda method, path, body=None:
                        Answer(403, {'message': said}) if when(path) else call(method, path, body))


def assign(client, **sent):
    return client.post('/roles/action/_assign', json={'kind': 'user', 'usergroup': 'physics', **sent})


def test_the_roles_tab_lists_users_groups_and_trixd_only_roles(client, luna):
    luna.trixd.roles['dave'] = 'operator'
    luna.trixd.roles['erin'] = 'none'
    luna.map.append({'source': 'ldap', 'external_group': 'hpc', 'usergroup': 'physics', 'role': 'manager'})
    assert client.get('/roles').get_json() == {'refused': [], 'rows': [
        {'kind': 'user', 'name': 'carol', 'role': 'reader', 'usergroup': 'physics', 'administrator': False},
        {'kind': 'user', 'name': 'dave', 'role': 'operator', 'usergroup': '', 'administrator': False},
        {'kind': 'group', 'name': 'hpc', 'role': 'manager', 'usergroup': 'physics', 'source': 'ldap'}]}


def test_the_roles_listing_is_four_reads_for_a_thousand_users(client, luna, monkeypatch):
    for number in range(1000):
        luna.trixd.roles[f'user{number}'] = 'reader'
        luna.usergroups['physics']['members'][f'user{number}'] = 'reader'
    asked, call = [], luna.trixd.call
    monkeypatch.setattr(luna.trixd, 'call', lambda method, path, body=None:
                        asked.append(path) or call(method, path, body))
    assert len(client.get('/roles').get_json()['rows']) == 1001
    assert asked + luna.reads == ['identity/users', 'luna/config/usergroup', 'luna/config/usergroupmap', 'luna/config/user']


def test_the_roles_list_keeps_what_each_daemon_gave_and_names_what_was_refused(client, luna, monkeypatch):
    luna.admin, luna.mine, luna.readable = False, {'physics': 'admin'}, {'physics'}
    refusing(monkeypatch, luna.trixd, 'this needs manager; you hold operator')
    listed = client.get('/roles').get_json()
    assert listed['rows'] == [{'kind': 'user', 'name': 'carol', 'role': 'reader', 'usergroup': 'physics',
                               'administrator': False}]
    assert listed['refused'] == [
        'Error this needs manager; you hold operator while listing roles, received status code 403',
        'Error usergroupmap is not permitted: that is for rootus and admin users while reading '
        'config/usergroupmap, received status code 403',
        'Error user is not permitted: that is for rootus and admin users while reading '
        'config/user, received status code 403']


def test_everything_refused_the_roles_list_answers_403_with_the_reasons(client, luna, monkeypatch):
    luna.admin = False
    refusing(monkeypatch, luna.trixd, 'this needs manager; you hold reader')
    answer = client.get('/roles')
    assert answer.status_code == 403
    said = answer.get_json()['message']
    assert 'this needs manager; you hold reader' in said and 'that is for rootus and admin users' in said


def test_a_daemon_that_fails_is_an_error_on_the_roles_list_and_not_a_refusal(client, luna, monkeypatch):
    monkeypatch.setattr(luna, 'answer', lambda method, path, body: Answer(502, {'message': 'Luna did not answer'}))
    answer = client.get('/roles')
    assert answer.status_code == 502 and 'Luna did not answer' in answer.get_json()['message']


def test_a_role_for_a_user_is_written_to_luna_and_then_trixd(client, luna, order):
    luna.trixd.users['dave'] = {'uid': 'dave'}
    answer = assign(client, name='dave', role='operator')
    assert answer.status_code == 200, answer.get_json()
    assert order == [('POST', 'luna/config/user/dave'), ('POST', 'luna/config/usergroup/physics/members'),
                     ('PUT', 'identity/users/dave')]
    assert luna.usergroups['physics']['members']['dave'] == 'operator'
    assert luna.trixd.roles['dave'] == 'operator'


def test_a_role_change_lists_trixds_users_once(client, luna, monkeypatch):
    asked, call = [], luna.trixd.call
    monkeypatch.setattr(luna.trixd, 'call', lambda method, path, body=None:
                        asked.append((method, path)) or call(method, path, body))
    assert assign(client, name='carol', role='operator').status_code == 200
    assert luna.trixd.roles['carol'] == 'operator'
    assert asked.count(('GET', 'identity/users')) == 1


def test_the_role_admin_is_written_to_luna_only(client, luna):
    answer = assign(client, name='carol', role='admin')
    assert answer.status_code == 200
    assert luna.usergroups['physics']['members'] == {'carol': 'admin'}
    assert luna.trixd.writes == [] and luna.trixd.roles == {'carol': 'reader'}


def test_trixd_gets_the_highest_role_the_user_holds(client, luna):
    luna.usergroups['chemistry'] = {'name': 'chemistry', 'comment': None, 'hardware': False,
                                    'members': {'carol': 'manager'}}
    assert assign(client, name='carol', role='operator').status_code == 200
    assert luna.trixd.roles['carol'] == 'manager'
    assert luna.usergroups['physics']['members'] == {'carol': 'operator'}


def test_a_role_changed_to_another_usergroup_leaves_the_old_one(client, luna):
    luna.usergroups['chemistry'] = {'name': 'chemistry', 'comment': None, 'hardware': False, 'members': {}}
    answer = assign(client, name='carol', role='operator', usergroup='chemistry', was='physics')
    assert answer.status_code == 200
    assert luna.usergroups['physics']['members'] == {}
    assert luna.usergroups['chemistry']['members'] == {'carol': 'operator'}
    assert luna.trixd.roles['carol'] == 'operator'


def test_a_role_for_a_directory_group_is_a_map_entry_and_nothing_in_trixd(client, luna):
    answer = client.post('/roles/action/_assign', json={'kind': 'group', 'name': 'hpc', 'role': 'operator',
                                                       'usergroup': 'physics', 'source': ''})
    assert answer.status_code == 200
    assert luna.map == [{'source': 'pam', 'external_group': 'hpc', 'usergroup': 'physics', 'role': 'operator'}]
    assert luna.trixd.writes == []


def test_a_name_the_directory_does_not_have_gets_no_role(client, luna):
    for kind in ('user', 'group'):
        answer = assign(client, kind=kind, name='ghost', role='reader')
        assert answer.status_code == 404, kind
        assert 'ghost is not available' in answer.get_json()['message'], kind
    assert luna.writes == [] and luna.trixd.writes == []


def test_a_name_luna_knows_and_the_directory_does_not_gets_no_role(client, luna):
    luna.users['ghost'] = {'source': 'local'}
    answer = assign(client, name='ghost', role='manager', administrator=True)
    assert answer.status_code == 404
    assert answer.get_json()['message'] == 'User ghost is not available: the directory has no such person'
    assert luna.writes == [] and luna.trixd.writes == []


def test_a_name_luna_will_not_look_up_and_the_directory_does_not_have_gets_no_role(client, luna):
    luna.admin = False
    answer = assign(client, name='ghost', role='manager')
    assert answer.status_code == 404
    assert luna.writes == [] and luna.trixd.writes == [] and 'ghost' not in luna.trixd.roles


def test_a_name_trixd_will_not_look_up_gets_no_role(client, luna, monkeypatch):
    refusing(monkeypatch, luna.trixd, 'this needs manager; you hold operator', lambda path: path.startswith('directory'))
    answer = assign(client, name='carol', role='manager')
    assert answer.status_code == 403
    assert 'this needs manager; you hold operator while looking up carol in the directory' in answer.get_json()['message']
    assert luna.writes == [] and luna.trixd.writes == []


def test_an_admin_of_a_usergroup_luna_shows_no_users_to_gives_a_role_in_it(client, luna):
    luna.admin, luna.mine, luna.readable = False, {'physics': 'admin'}, {'physics'}
    answer = assign(client, name='carol', role='operator')
    assert answer.status_code == 200, answer.get_json()
    assert luna.usergroups['physics']['members'] == {'carol': 'operator'}
    assert [path for _, path, _ in luna.writes] == ['luna/config/usergroup/physics/members']
    assert luna.trixd.roles['carol'] == 'operator'


def test_a_usergroup_luna_hides_keeps_the_trixd_role_from_being_lowered(client, luna):
    luna.usergroups['chemistry'] = {'name': 'chemistry', 'comment': None, 'hardware': False,
                                    'members': {'carol': 'manager'}}
    luna.trixd.roles['carol'] = 'manager'
    luna.admin, luna.mine, luna.readable = False, {'physics': 'admin'}, {'physics'}
    answer = client.post('/roles/action/_remove', json={'kind': 'user', 'name': 'carol', 'usergroup': 'physics'})
    assert answer.status_code == 200
    assert luna.usergroups['physics']['members'] == {}
    assert luna.trixd.roles['carol'] == 'manager' and luna.trixd.writes == []
    assert answer.get_json()['message'] == (
        'The role of carol was removed. The trixd role of carol was left as it is, manager: '
        'Luna does not show you every usergroup carol may be in')


def test_a_role_given_while_luna_hides_usergroups_does_not_lower_the_trixd_role(client, luna):
    luna.trixd.roles['carol'] = 'manager'
    luna.admin = False
    answer = assign(client, name='carol', role='reader')
    assert luna.trixd.roles['carol'] == 'manager' and luna.trixd.writes == []
    said = answer.get_json()['message']
    assert 'The trixd role of carol was left as it is, manager' in said and 'Not written to Luna: ' in said


def test_a_stored_role_trixd_does_not_offer_is_kept_while_luna_hides_usergroups(client, luna):
    luna.trixd.roles['carol'] = 'node'
    luna.admin = False
    assign(client, name='carol', role='manager')
    assert luna.trixd.roles['carol'] == 'node' and luna.trixd.writes == []


@pytest.fixture
def own_accounts(luna):
    """trixd's own accounts, as its users listing carries them: the ini account and the node account."""
    luna.trixd.roles.update({'trixd': 'rootus', 'trixd-node': 'node'})
    return dict(luna.trixd.roles)


def test_trixds_own_accounts_are_not_rows_of_the_roles_tab(client, luna, own_accounts):
    luna.trixd.roles['dave'] = 'operator'
    rows = client.get('/roles').get_json()['rows']
    assert [row['name'] for row in rows] == ['carol', 'dave']
    assert [user['uid'] for user in client.get('/users').get_json()] == ['carol']
    page = client.get('/roles/modal').get_data(as_text=True)
    assert 'trixd-node' not in page and 'rootus' not in page


@pytest.mark.parametrize('name', ['trixd', 'trixd-node'])
@pytest.mark.parametrize('sent', [{}, {'usergroup': 'physics'}, {'administrator': True}])
def test_a_remove_posted_for_one_of_trixds_own_accounts_changes_nothing(client, luna, own_accounts, name, sent):
    before = (dict(luna.usergroups['physics']['members']), dict(luna.users))
    answer = client.post('/roles/action/_remove', json={'kind': 'user', 'name': name, 'usergroup': '', **sent})
    assert luna.trixd.roles == own_accounts and luna.trixd.writes == []
    assert (luna.usergroups['physics']['members'], luna.users) == before
    assert answer.status_code >= 400
    assert 'is not one given here' in answer.get_json()['message']


@pytest.mark.parametrize('name', ['trixd', 'trixd-node'])
def test_a_role_posted_for_one_of_trixds_own_accounts_changes_nothing(client, luna, own_accounts, name):
    answer = assign(client, name=name, role='reader')
    assert luna.trixd.roles == own_accounts and luna.trixd.writes == [] and luna.writes == []
    assert answer.status_code == 404


def test_a_person_holding_a_role_not_given_here_keeps_it_when_given_another(client, luna):
    luna.trixd.roles['carol'] = 'rootus'
    answer = assign(client, name='carol', role='manager')
    assert luna.trixd.roles['carol'] == 'rootus' and luna.trixd.writes == []
    assert luna.usergroups['physics']['members'] == {'carol': 'manager'}
    assert 'Not written to trixd: The trixd role of carol, rootus, is not one given here' in answer.get_json()['message']


def test_removing_a_users_role_takes_the_membership_sets_trixd_to_none_and_keeps_the_luna_user(client, luna, order):
    answer = client.post('/roles/action/_remove', json={'kind': 'user', 'name': 'carol', 'role': 'reader',
                                                       'usergroup': 'physics'})
    assert answer.status_code == 200
    assert order == [('POST', 'luna/config/usergroup/physics/members/_remove'), ('PUT', 'identity/users/carol')]
    assert luna.usergroups['physics']['members'] == {}
    assert luna.trixd.roles['carol'] == 'none' and 'carol' in luna.users and 'carol' in luna.trixd.users


def test_removing_one_of_two_roles_leaves_trixd_at_the_higher(client, luna):
    luna.usergroups['chemistry'] = {'name': 'chemistry', 'comment': None, 'hardware': False,
                                    'members': {'carol': 'operator'}}
    luna.usergroups['physics']['members']['carol'] = 'manager'
    luna.trixd.roles['carol'] = 'manager'
    client.post('/roles/action/_remove', json={'kind': 'user', 'name': 'carol', 'usergroup': 'physics'})
    assert luna.trixd.roles['carol'] == 'operator'


def test_removing_a_role_held_in_trixd_alone_asks_luna_for_no_change(client, luna):
    luna.trixd.roles['dave'] = 'operator'
    answer = client.post('/roles/action/_remove', json={'kind': 'user', 'name': 'dave', 'usergroup': ''})
    assert answer.status_code == 200
    assert luna.trixd.roles['dave'] == 'none' and luna.writes == []


def test_removing_a_groups_role_uses_the_rows_own_source(client, luna):
    luna.map.append({'source': 'ldap', 'external_group': 'hpc', 'usergroup': 'physics', 'role': 'reader'})
    answer = client.post('/roles/action/_remove', json={'kind': 'group', 'name': 'hpc', 'usergroup': 'physics',
                                                       'source': 'ldap'})
    assert answer.status_code == 200
    assert luna.map == [] and luna.trixd.writes == []


def test_luna_refusing_its_half_leaves_the_trixd_role_set_and_says_so(client, luna):
    luna.admin = False
    answer = assign(client, name='carol', role='manager')
    assert answer.status_code == 403
    said = answer.get_json()['message']
    assert said.startswith('carol has the role manager, in trixd only. Not written to Luna: ')
    assert 'usergroup is not permitted: that is for rootus and admin users' in said
    assert luna.trixd.roles['carol'] == 'manager'
    assert luna.usergroups['physics']['members'] == {'carol': 'reader'}


def test_with_no_usergroup_picked_the_trixd_role_is_set_and_lunas_refusal_is_the_reason(client, luna):
    luna.admin = False
    answer = assign(client, name='carol', role='manager', usergroup='')
    assert answer.status_code == 403
    said = answer.get_json()['message']
    assert said.startswith('carol has the role manager, in trixd only. Not written to Luna: ')
    assert 'usergroup is not permitted: that is for rootus and admin users' in said
    assert luna.trixd.roles['carol'] == 'manager' and luna.writes == []


def test_trixd_refusing_its_half_leaves_the_membership_made_and_says_so(client, luna, monkeypatch):
    refusing(monkeypatch, luna.trixd, 'this needs manager; you hold operator', lambda path: path.startswith('identity'))
    answer = assign(client, name='carol', role='manager')
    assert answer.status_code == 403
    said = answer.get_json()['message']
    assert said.startswith('carol has the role manager, in Luna only. Not written to trixd: ')
    assert 'this needs manager; you hold operator' in said
    assert luna.usergroups['physics']['members'] == {'carol': 'manager'}
    assert luna.trixd.roles['carol'] == 'reader'


def test_both_halves_refused_gives_both_reasons_and_changes_nothing(client, luna, monkeypatch):
    luna.admin = False
    refusing(monkeypatch, luna.trixd, 'this needs manager; you hold reader', lambda path: path.startswith('identity'))
    answer = assign(client, name='carol', role='manager')
    assert answer.status_code == 403
    said = answer.get_json()['message']
    assert 'only' not in said
    assert 'Not written to Luna: ' in said and 'that is for rootus and admin users' in said
    assert 'Not written to trixd: ' in said and 'this needs manager; you hold reader' in said
    assert luna.usergroups['physics']['members'] == {'carol': 'reader'} and luna.trixd.roles['carol'] == 'reader'


def test_without_a_directory_source_of_your_own_a_new_luna_user_is_refused_and_trixd_still_written(client, luna):
    luna.trixd.users['dave'] = {'uid': 'dave'}
    luna.source = 'ini'
    answer = assign(client, name='dave', role='reader')
    assert answer.status_code == 400
    said = answer.get_json()['message']
    assert said.startswith('dave has the role reader, in trixd only. Not written to Luna: Luna resolves you through ini')
    assert luna.writes == [] and luna.trixd.roles['dave'] == 'reader'


def test_luna_administrators_are_listed_with_and_without_a_role(client, luna):
    luna.users['carol']['admin'] = True
    luna.users['frank'] = {'source': 'pam', 'admin': True}
    assert client.get('/roles').get_json()['rows'] == [
        {'kind': 'user', 'name': 'carol', 'role': 'reader', 'usergroup': 'physics', 'administrator': True},
        {'kind': 'user', 'name': 'frank', 'role': '', 'usergroup': '', 'administrator': True}]


def test_the_administrator_rights_are_written_to_the_luna_user_and_nothing_to_trixd(client, luna, order):
    luna.trixd.users['dave'] = {'uid': 'dave'}
    answer = assign(client, name='dave', role='', usergroup='', administrator=True)
    assert answer.status_code == 200, answer.get_json()
    assert order == [('POST', 'luna/config/user/dave'), ('POST', 'luna/config/user/dave')]
    assert luna.users['dave'] == {'source': 'pam', 'admin': True}
    assert luna.trixd.writes == [] and luna.usergroups['physics']['members'] == {'carol': 'reader'}


def test_a_role_given_without_touching_the_box_asks_luna_nothing_about_administrators(client, luna):
    luna.users['carol']['admin'] = True
    assert assign(client, name='carol', role='operator').status_code == 200
    assert luna.users['carol']['admin'] is True
    assert [path for _, path, _ in luna.writes] == ['luna/config/usergroup/physics/members']


def test_a_role_and_the_administrator_rights_together(client, luna):
    assert assign(client, name='carol', role='manager', administrator=True).status_code == 200
    assert luna.users['carol']['admin'] is True and luna.trixd.roles['carol'] == 'manager'
    assert assign(client, name='carol', role='manager', administrator=False).status_code == 200
    assert luna.users['carol']['admin'] is False


def test_luna_refusing_the_administrator_rights_is_shown_with_its_reason(client, luna):
    luna.refuse = 'user is not permitted: that is for rootus and admin users'
    answer = assign(client, name='carol', role='', usergroup='', administrator=True)
    assert answer.status_code == 403
    assert 'Not written to Luna: Error user is not permitted: that is for rootus and admin users' in answer.get_json()['message']
    assert 'admin' not in luna.users['carol'] and luna.trixd.writes == []


def test_removing_a_row_that_is_the_administrator_rights_alone_takes_them(client, luna):
    luna.users['frank'] = {'source': 'pam', 'admin': True}
    answer = client.post('/roles/action/_remove', json={'kind': 'user', 'name': 'frank', 'role': '', 'usergroup': '',
                                                       'administrator': True})
    assert answer.status_code == 200
    assert luna.users['frank']['admin'] is False


def test_removing_a_role_leaves_the_administrator_rights(client, luna):
    luna.users['carol']['admin'] = True
    client.post('/roles/action/_remove', json={'kind': 'user', 'name': 'carol', 'usergroup': 'physics', 'administrator': True})
    assert luna.users['carol']['admin'] is True and luna.usergroups['physics']['members'] == {}


def test_no_role_and_no_change_of_the_administrator_rights_is_a_bad_request(client, luna):
    answer = assign(client, name='carol', role='', usergroup='')
    assert answer.status_code == 400 and 'Invalid role' in answer.get_json()['message']
    assert luna.writes == [] and luna.trixd.writes == []


def test_the_dialog_offers_the_names_trixd_lists_and_a_typed_name_when_it_refuses(client, luna, monkeypatch):
    page = client.get('/roles/modal').get_data(as_text=True)
    assert '<option value="carol">carol</option>' in page and '<option value="hpc">hpc</option>' in page
    assert '<option value="physics" >physics</option>' in page
    assert '<input type="text" class="form-control role-name"' not in page
    luna.admin, luna.mine, luna.readable = False, {'physics': 'admin'}, {'physics'}
    refusing(monkeypatch, luna.trixd, 'this needs manager; you hold operator')
    page = client.get('/roles/modal').get_data(as_text=True)
    assert page.count('<input type="text" class="form-control role-name" value="" >') == 2
    assert '<option value="carol">' not in page
    assert '<option value="physics" >physics</option>' in page


def test_the_dialog_gives_lunas_reason_when_it_shows_no_usergroup(client, luna):
    luna.admin = False
    page = client.get('/roles/modal').get_data(as_text=True)
    assert 'Luna shows you no usergroups: Error usergroup is not permitted' in page
    assert '<option value="physics"' not in page


def test_the_dialog_for_a_change_holds_the_row(client):
    page = client.get('/roles/modal?kind=user&name=carol&role=reader&usergroup=physics').get_data(as_text=True)
    assert 'value="carol" disabled' in page and 'data-was="physics"' in page
    assert '<option value="reader" selected >reader</option>' in page
    assert '<option value="physics" selected>physics</option>' in page


def test_the_roles_offered_match_both_ladders(client):
    import constant
    page = client.get('/roles/modal').get_data(as_text=True)
    offered = re.findall(r'<option value="(\w+)" *(data-luna)?>', page.split('id="role-role"')[1].split('</select>')[0])
    assert [role for role, _ in offered] == list(constant.LUNA_ROLES[::-1])
    assert [role for role, luna_only in offered if luna_only] == [
        role for role in constant.LUNA_ROLES[::-1] if role not in constant.TRIXD_ROLES]


def test_no_role_name_gates_anything_in_tile_code():
    """
    Role names are quoted in constant.py only, and neither whoami's admin, rootus or role
    is read: what a person may do is what trixd and Luna answer. Coarse: it finds a
    literal, not a threshold built some other way.
    """
    import constant
    app_dir = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    tile = ['app.py', 'luna_access.py', 'trixd_requests.py', 'static/js/custom.js'] + [
        os.path.join('templates', name) for name in os.listdir(os.path.join(app_dir, 'templates')) if name.endswith('.html')]
    names = '|'.join(sorted(set(constant.TRIXD_ROLES + constant.LUNA_ROLES)) + ['rootus'])
    quoted = re.compile(rf"""['"]({names})['"]""")
    found = []
    for name in tile:
        with open(os.path.join(app_dir, name), encoding='utf-8') as source:
            found += [f'{name}: {line.strip()}' for line in source if quoted.search(line)]
    assert found == []


# ── an error trixd or Luna answers a call with ──────────────────────────

def test_what_trixd_refuses_reaches_the_browser_under_its_own_status_never_a_500(client, monkeypatch):
    monkeypatch.setattr(TrixdRequestHandler, 'call', lambda self, method, path, body=None:
                        Answer(403, {'message': 'this needs reader; you hold none'}))
    for route in ('/users', '/groups', '/usergroups', '/roles', '/modal/users/update/carol'):
        answer = client.get(route)
        assert answer.status_code == 403, route
        assert 'this needs reader; you hold none' in answer.get_json()['message'], route


# ── signing in to trixd ─────────────────────────────────────────────────

def test_with_nobody_to_sign_in_as_the_page_is_the_password_prompt(client, source):
    source['source'] = trixd_client.LOGIN
    answer = client.get('/', headers=HTML)
    assert answer.status_code == 401
    page = answer.get_data(as_text=True)
    assert 'name="password"' in page and 'You are not logged in to trixd' in page
    assert 'name="endpoint"' in page
    # a site can move the socket and the port, so the page names what was tried
    assert 'no peercred socket at /run/trixd/peercred.sock and no trixd ini is readable' in page
    assert ('Tried: trixd address http://localhost:7071 (the default, as no trixd ini is readable), '
            'peercred socket /run/trixd/peercred.sock.') in page


def test_with_nobody_to_sign_in_as_the_tiles_own_calls_get_the_reason(client, source):
    source['source'] = trixd_client.LOGIN
    answer = client.get('/users')
    assert answer.status_code == 401
    assert answer.get_json() == {'message': 'You are not logged in to trixd: no peercred socket at '
                                            '/run/trixd/peercred.sock and no trixd ini is readable' + TRIED}


def test_the_prompt_itself_passes_the_gate(client, source):
    source['source'] = trixd_client.LOGIN
    assert client.get('/login').status_code == 200


def test_a_login_trixd_takes_goes_back_to_the_tile(client, source, monkeypatch):
    source['source'] = trixd_client.LOGIN
    logged_in = []
    monkeypatch.setattr(trixd_client, 'login', lambda username, password, where: logged_in.append((username, where)))
    answer = client.post('/login', data={'username': 'carol', 'password': 'a long passphrase', 'endpoint': ''})
    assert answer.status_code == 302
    assert answer.headers['Location'].endswith('/')
    assert logged_in == [('carol', {'endpoint': 'localhost:7071', 'protocol': 'http', 'verify': False,
                                    'socket': '/run/trixd/peercred.sock', 'file': None})]


def test_with_an_ini_readable_the_login_goes_to_its_address_whatever_is_posted(client, source, monkeypatch):
    source['source'] = trixd_client.PERSON
    from_ini = {'endpoint': 'controller:7070', 'protocol': 'https', 'verify': False,
                'socket': '/run/trixd/peercred.sock', 'file': '/an/ondemand/trixd.ini'}
    monkeypatch.setattr(trixd_client, 'place', lambda: dict(from_ini))
    logged_in = []
    monkeypatch.setattr(trixd_client, 'login', lambda username, password, where: logged_in.append(where))
    answer = client.post('/login', data={'username': 'carol', 'password': 'a long passphrase',
                                         'endpoint': 'elsewhere:1'})
    assert answer.status_code == 302
    assert logged_in == [from_ini]


def test_a_login_trixd_refuses_shows_the_prompt_again_with_the_reason(client, source, monkeypatch):
    source['source'] = trixd_client.LOGIN

    def refuse(username, password, where):
        raise trixd_client.Refused('Invalid credentials')
    monkeypatch.setattr(trixd_client, 'login', refuse)
    answer = client.post('/login', data={'username': 'carol', 'password': 'wrong'})
    assert answer.status_code == 401
    page = answer.get_data(as_text=True)
    assert 'Invalid credentials' in page and 'value="carol"' in page


def test_a_login_at_a_typed_address_that_fails_names_that_address_as_tried(client, source, monkeypatch):
    source['source'] = trixd_client.LOGIN

    def unanswered(username, password, where):
        raise trixd_client.Unanswered('trixd did not answer at https://elsewhere:1/api/v1: connection refused')
    monkeypatch.setattr(trixd_client, 'login', unanswered)
    answer = client.post('/login', data={'username': 'carol', 'password': 'wrong', 'endpoint': 'elsewhere:1'})
    assert answer.status_code == 503
    page = answer.get_data(as_text=True)
    assert 'Tried: trixd address https://elsewhere:1 (as typed at the prompt), peercred socket' in page
    assert 'name="endpoint"' in page and 'value="carol"' in page


def test_a_refused_sign_in_is_a_401_with_the_reason_never_a_500(client, monkeypatch):
    def refuse(self, method, path, body=None):
        raise trixd_client.Refused('trixd refused the OnDemand account: Invalid credentials')
    monkeypatch.setattr(TrixdRequestHandler, 'call', refuse)
    for route in ('/users', '/groups', '/usergroups'):
        answer = client.get(route)
        assert answer.status_code == 401, route
        assert answer.get_json() == {'message': 'trixd refused the OnDemand account: Invalid credentials' + TRIED}


def test_a_refused_peercred_sign_in_shows_the_reason_and_no_prompt(client, monkeypatch):
    def refuse(self, fresh=False):
        raise trixd_client.Refused('trixd refused your peercred sign-in')
    monkeypatch.setattr(trixd_client.Trixd, 'token', refuse)
    answer = client.get('/', headers=HTML)
    assert answer.status_code == 401
    page = answer.get_data(as_text=True)
    assert 'trixd refused your peercred sign-in' in page
    assert 'name="password"' not in page and 'Try again' not in page
    assert 'peercred socket /run/trixd/peercred.sock' in page


def test_a_trixd_that_is_busy_is_shown_as_try_again_and_not_as_a_refusal(client, monkeypatch):
    busy = trixd_client.Busy('trixd is busy signing others in; try again (peercred socket '
                             '/run/trixd/peercred.sock); your account was not refused')

    def token(self, fresh=False):
        raise busy
    monkeypatch.setattr(trixd_client.Trixd, 'token', token)
    answer = client.get('/', headers=HTML)
    assert answer.status_code == 503
    page = answer.get_data(as_text=True)
    assert 'trixd is busy signing others in; try again' in page and 'your account was not refused' in page
    assert '>Try again</a>' in page and 'name="password"' not in page

    def call(self, method, path, body=None):
        raise busy
    monkeypatch.setattr(TrixdRequestHandler, 'call', call)
    answer = client.get('/users')
    assert answer.status_code == 503
    assert answer.get_json() == {'message': str(busy) + TRIED}


def test_a_trixd_that_does_not_answer_is_a_503_and_no_prompt(client, monkeypatch):
    def call(self, method, path, body=None):
        raise trixd_client.Unanswered('trixd did not answer on /run/trixd/peercred.sock: timed out')
    monkeypatch.setattr(TrixdRequestHandler, 'call', call)
    answer = client.get('/users')
    assert answer.status_code == 503
    # the address and the socket, whichever of the two failed
    assert answer.get_json() == {'message': 'trixd did not answer on /run/trixd/peercred.sock: timed out' + TRIED}


def test_an_expired_own_login_shows_the_prompt(client, source, monkeypatch):
    source['source'] = trixd_client.PERSON

    def expired(self, fresh=False):
        raise trixd_client.NotLoggedIn('Your trixd login has expired; log in again')
    monkeypatch.setattr(trixd_client.Trixd, 'token', expired)
    answer = client.get('/', headers=HTML)
    assert answer.status_code == 401
    page = answer.get_data(as_text=True)
    assert 'Your trixd login has expired; log in again' in page and 'name="password"' in page
