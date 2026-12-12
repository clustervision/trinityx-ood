"""
test_app.py — TRIX-2391, TRIX-2397

The users app's own routes with trixd and Luna behind it stood in for: what reaches the
browser, what the forms offer, what a submitted form turns into and in which order, and
what a person sees when trixd will not take their sign-in or answers a call with an error.
"""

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


def test_the_form_offers_the_roles_with_the_users_own_selected(client):
    page = client.get('/modal/users/update/carol').get_data(as_text=True)
    assert 'id="role-select"' in page
    for role in ('none', 'reader', 'operator', 'manager'):
        assert f'<option value="{role}"' in page
    assert '<option value="reader" selected>' in page
    assert 'Password is configured; enter a new one to change it' in page
    assert 'trixd applies' not in page


def test_the_form_says_which_role_trixd_applies_when_a_group_gives_more(client, trixd):
    trixd.by_group['carol'] = 'manager'
    page = client.get('/modal/users/update/carol').get_data(as_text=True)
    assert '<option value="reader" selected>' in page
    assert 'trixd applies manager, the rest by group.' in page


def test_the_form_says_no_role_is_applied_to_a_disabled_user(client, trixd):
    trixd.disabled.add('carol')
    page = client.get('/modal/users/update/carol').get_data(as_text=True)
    assert '<option value="reader" selected>' in page
    assert 'the rest by group' not in page
    assert "trixd applies no role to a disabled user. This sets the user's own role." in page


def test_a_role_change_lists_trixds_users_once(client, trixd, monkeypatch):
    asked, call = [], trixd.call
    monkeypatch.setattr(trixd, 'call', lambda method, path, body=None:
                        asked.append((method, path)) or call(method, path, body))
    answer = client.post('/action/users/carol/_update', json={'uid': 'carol', 'role': 'operator'})
    assert answer.status_code == 200 and trixd.roles['carol'] == 'operator'
    assert asked.count(('GET', 'identity/users')) == 1


def test_a_stored_role_the_form_does_not_offer_is_kept_on_a_save(client, trixd):
    trixd.roles['carol'] = 'node'
    page = client.get('/modal/users/update/carol').get_data(as_text=True)
    assert '<option value="node" selected>' in page and '<option value="none" selected>' not in page
    answer = client.post('/action/users/carol/_update', json={'uid': 'carol', 'loginShell': '/bin/zsh', 'role': 'node'})
    assert answer.status_code == 200
    assert trixd.writes == [('PATCH', 'directory/users/carol', {'shell': '/bin/zsh'})]
    assert trixd.roles['carol'] == 'node'


def test_a_new_user_starts_with_no_role(client):
    page = client.get('/modal/users/create').get_data(as_text=True)
    assert '<option value="none" selected>' in page


def test_the_group_form_has_no_role(client):
    assert 'role-select' not in client.get('/modal/groups/update/hpc').get_data(as_text=True)


def test_a_submitted_form_changes_only_what_differs(client, trixd):
    answer = client.post('/action/users/carol/_update', json={
        'uid': 'carol', 'cn': 'carol', 'uidNumber': '1052', 'loginShell': '/bin/zsh',
        'userPassword': '', 'memberOf': ['carol'], 'role': 'operator'})
    assert answer.status_code == 200
    assert trixd.writes == [
        ('PATCH', 'directory/users/carol', {'shell': '/bin/zsh'}),
        ('PUT', 'identity/users/carol', {'role': 'operator'})]


def test_groups_left_as_they_are_are_not_sent_and_changed_ones_are(client, trixd):
    trixd.users['carol']['memberOf'] = ['carol', 'hpc']
    client.post('/action/users/carol/_update', json={'uid': 'carol', 'memberOf': ['hpc', 'carol']})
    assert trixd.writes == []
    client.post('/action/users/carol/_update', json={'uid': 'carol', 'memberOf': []})
    assert trixd.writes == [('PATCH', 'directory/users/carol', {'groups': []})]


def test_a_refused_change_of_the_role_alone_does_not_say_the_user_was_changed(client, trixd):
    trixd.refuse_roles = 'this needs manager; you hold operator'
    answer = client.post('/action/users/carol/_update', json={
        'uid': 'carol', 'cn': 'carol', 'loginShell': '/bin/bash', 'memberOf': ['carol'], 'role': 'manager'})
    assert answer.status_code == 403
    assert 'was changed' not in answer.get_json()['message']
    assert trixd.writes == [('PUT', 'identity/users/carol', {'role': 'manager'})]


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

def test_the_page_has_the_luna_tabs_and_says_which_trixd_account_it_uses(client):
    page = client.get('/', headers=HTML).get_data(as_text=True)
    assert 'id="usergroups-tab"' in page and 'id="access-tab"' in page
    assert "trixd: your own account, through trixd&#39;s peercred socket" in page


def test_a_new_person_goes_into_the_directory_and_then_into_luna(client, luna, order):
    answer = client.post('/action/users/_create', json={'uid': 'dave', 'loginShell': '/bin/bash'})
    assert answer.status_code == 200
    assert order == [('POST', 'directory/users'), ('POST', 'luna/config/user/dave')]
    assert luna.users['dave'] == {'source': 'pam'}


def test_when_luna_refuses_a_new_person_the_message_says_they_were_created(client, luna):
    luna.refuse = 'user is not permitted: that is for rootus and admin users'
    answer = client.post('/action/users/_create', json={'uid': 'dave'})
    assert answer.status_code == 403
    message = answer.get_json()['message']
    assert message.startswith('User dave was created, but dave is not a Luna user yet')
    assert 'that is for rootus and admin users' in message
    assert 'dave' in luna.trixd.users


def test_signed_in_as_a_luna_user_of_its_own_a_new_person_is_created_and_luna_makes_them_later(client, luna):
    luna.source = 'local'
    answer = client.post('/action/users/_create', json={'uid': 'dave'})
    assert answer.status_code == 200
    said = answer.get_json()
    assert said['warning'] is True
    assert said['message'].startswith('User dave was created. dave is not a Luna user yet: Luna resolves you '
                                      'through local, not the directory')
    assert 'dave' in luna.trixd.users and luna.writes == []


def test_a_luna_step_trixd_gives_no_answer_to_is_a_503_that_says_the_person_was_created(client, luna, monkeypatch):
    def lost(method, path, body):
        raise trixd_client.Unanswered('trixd did not answer: connection refused')
    monkeypatch.setattr(luna, 'answer', lost)
    answer = client.post('/action/users/_create', json={'uid': 'dave'})
    assert answer.status_code == 503
    assert answer.get_json()['message'] == ('User dave was created, but dave is not a Luna user yet: '
                                            'trixd did not answer: connection refused' + TRIED)
    assert 'dave' in luna.trixd.users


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


def test_the_usergroups_tab_lists_members_with_their_roles(client):
    assert client.get('/usergroups').get_json() == [
        {'name': 'physics', 'comment': None, 'hardware': False, 'members': {'carol': 'reader'}}]


def test_the_usergroup_form_shows_members_and_offers_everyone_else(client, luna):
    luna.trixd.users['dave'] = {'uid': 'dave'}
    page = client.get('/luna/modal/usergroups/update/physics').get_data(as_text=True)
    assert '<tr data-user="carol">' in page
    assert '<option value="reader" selected>' in page
    assert '<option value="dave">dave</option>' in page
    assert '<option value="carol">carol</option>' not in page


def test_a_submitted_usergroup_form_creates_it(client, luna):
    answer = client.post('/luna/action/usergroups/_create', json={
        'name': 'chemistry', 'comment': '', 'hardware': False, 'members': {'carol': 'admin'}})
    assert answer.status_code == 200
    assert luna.usergroups['chemistry']['members'] == {'carol': 'admin'}
    assert luna.writes[0] == ('POST', 'luna/config/usergroup/chemistry',
                              {'config': {'usergroup': {'chemistry': {'comment': None, 'hardware': False}}}})


def test_the_access_tab_reads_one_kind_and_one_page_at_a_time(client, luna):
    luna.objects['node'].update({name: {'owners': 'rootus', 'usergroups': '', 'access': 'rwxrwx---'}
                                 for name in ('node002', 'node003')})
    assert client.get('/access/node?page=2&size=2').get_json() == {'last_page': 2, 'data': [
        {'kind': 'node', 'name': 'node003', 'owners': 'rootus', 'usergroups': '', 'access': 'rwxrwx---'}]}
    named = client.get('/access/node?page=1&size=20&filter[0][field]=name&filter[0][type]=like&filter[0][value]=e002')
    assert [row['name'] for row in named.get_json()['data']] == ['node002']
    assert [row['name'] for row in client.get('/access/cluster').get_json()['data']] == ['mycluster']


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


def test_the_luna_tabs_turn_such_a_name_down_too(client, luna):
    for route in ('/luna/modal/holds/users/carol%3Fx', '/luna/modal/access/node/%2e%2e'):
        assert client.get(route).status_code == 400, route
    for route, sent in (('/luna/action/usergroups/_create', {'name': 'a/b', 'members': {}}),
                        ('/luna/action/usergroups/_delete', {}),
                        ('/luna/action/usergroups/physics/_update', {'members': {'carol/_delete': 'reader'}}),
                        ('/luna/action/access/node/node001/_update', {'owners': ['carol/_delete']})):
        answer = client.post(route, json=sent)
        assert answer.status_code == 400, route
    assert luna.writes == [] and 'carol' in luna.users


def test_what_the_luna_tabs_turn_down_themselves_is_a_bad_request_too(client):
    for route, said in (('/access/osimage', 'Invalid kind osimage'),
                        ('/luna/modal/usergroups/rename/physics', 'Invalid mode rename'),
                        ('/luna/modal/holds/nodes/node001', 'Invalid target nodes')):
        answer = client.get(route)
        assert answer.status_code == 400, route
        assert said in answer.get_json()['message'], route
    taken = client.post('/luna/action/usergroups/_create', json={'name': 'physics', 'members': {}})
    assert taken.status_code == 400
    assert 'Usergroup physics already exists' in taken.get_json()['message']


def test_the_access_form_ticks_what_the_object_allows(client):
    page = client.get('/luna/modal/access/cluster/mycluster').get_data(as_text=True)
    ticked = [line for line in page.splitlines() if 'checked' in line]
    assert len(ticked) == 4  # rw- r-- r--
    assert '<option value="carol" >carol</option>' in page


def test_an_owner_who_is_no_luna_admin_gets_the_form_with_what_is_set_and_their_own(client, luna):
    luna.admin, luna.member_of = False, {'chemistry': 'admin'}
    page = client.get('/luna/modal/access/node/node001').get_data(as_text=True)
    assert 'Luna does not show you all its users and usergroups' in page
    assert '<option value="admin" >admin</option>' in page
    assert '<option value="physics" selected>physics</option>' in page
    assert '<option value="chemistry" >chemistry</option>' in page
    assert len([line for line in page.splitlines() if 'checked' in line]) == 6  # rwx rwx ---


def test_an_edit_of_a_usergroup_that_is_gone_is_a_404_and_does_not_create_it(client, luna):
    answer = client.post('/luna/action/usergroups/ghosts/_update', json={'comment': 'back', 'members': {}})
    assert answer.status_code == 404
    assert 'ghosts' not in luna.usergroups and luna.writes == []


def test_without_a_route_to_luna_the_tabs_say_so_and_show_no_empty_list(client, luna):
    luna.no_route = True
    for route in ('/usergroups', '/access/node', '/luna/modal/holds/users/carol'):
        answer = client.get(route)
        assert answer.status_code == 404, route
        assert 'trixd answered 404 on its route to Luna, so Luna was not asked' in answer.get_json()['message'], route


def test_a_submitted_access_form_sends_only_what_differs(client, luna):
    answer = client.post('/luna/action/access/node/node001/_update', json={
        'owners': [], 'usergroups': ['physics'], 'access': 'rwxr-x---'})
    assert answer.status_code == 200
    assert luna.writes == [('POST', 'luna/config/node/node001/_chmod',
                            {'config': {'node': {'node001': {'access': 'rwxr-x---'}}}})]


def test_what_a_person_unknown_to_luna_holds_is_said_plainly(client):
    page = client.get('/luna/modal/holds/users/dave').get_data(as_text=True)
    assert 'Luna has no user dave yet' in page


# ── an error trixd or Luna answers a call with ──────────────────────────

def test_what_trixd_refuses_reaches_the_browser_under_its_own_status_never_a_500(client, monkeypatch):
    monkeypatch.setattr(TrixdRequestHandler, 'call', lambda self, method, path, body=None:
                        Answer(403, {'message': 'this needs reader; you hold none'}))
    for route in ('/users', '/groups', '/usergroups', '/access/node', '/modal/users/update/carol'):
        answer = client.get(route)
        assert answer.status_code == 403, route
        assert 'this needs reader; you hold none' in answer.get_json()['message'], route


def test_a_role_trixd_refuses_after_the_create_answers_its_status(client, trixd):
    trixd.refuse_roles = 'this needs manager; you hold operator'
    answer = client.post('/action/users/_create', json={'uid': 'dave', 'role': 'reader'})
    assert answer.status_code == 403
    assert answer.get_json()['message'].startswith('User dave was created, but the role reader was not given')
    assert 'dave' in trixd.users


def test_a_role_that_was_not_given_does_not_keep_the_new_person_out_of_luna(client, trixd, luna):
    trixd.refuse_roles = 'this needs manager; you hold operator'
    answer = client.post('/action/users/_create', json={'uid': 'dave', 'role': 'reader'})
    assert answer.status_code == 403
    assert luna.users['dave'] == {'source': 'pam'}
    luna.refuse = 'user is not permitted: that is for rootus and admin users'
    answer = client.post('/action/users/_create', json={'uid': 'erin', 'role': 'reader'})
    said = answer.get_json()['message']
    assert 'the role reader was not given' in said and 'erin is not a Luna user yet' in said


def test_a_usergroup_save_luna_stops_halfway_answers_its_status(client, luna):
    luna.users['erin'] = {'source': 'pam'}
    luna.refuse_path = '/members/_remove'
    answer = client.post('/luna/action/usergroups/physics/_update', json={'members': {'erin': 'reader'}})
    assert answer.status_code == 403
    assert 'Done before that: giving erin the role reader in usergroup physics' in answer.get_json()['message']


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
    for route in ('/users', '/groups', '/usergroups', '/access/node'):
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
