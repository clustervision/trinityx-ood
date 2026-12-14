"""
test_alertx.py — TRIX-2393

What the alertx page is told when trixd, or Luna behind it, does not give what was asked:
the reason under the key the page reads, with the daemon's status, never an HTTP 500.
"""

import json
import types

import pytest

pytest.importorskip('flask_cors')

import requests

from conftest import load

app, trixd_client = load('alertx', 'app', 'trixd_client')
# the Luna path's modules; None on a build without the Luna path, so that these tests fail
# there on their assertions rather than in their setup
luna_rest = getattr(app, 'luna_rest', None)
credentials = getattr(app, 'credentials', None)

NOWHERE = {'endpoint': 'localhost:7071', 'protocol': 'http', 'verify': False,
           'socket': '/run/trixd/peercred.sock', 'file': None}
TRIED = ('. Tried: trixd address http://localhost:7071 (the default, as no trixd ini is readable), '
         'peercred socket /run/trixd/peercred.sock')
READS = ('/get_rules', '/get_global', '/get_nodes/node001')
WRITES = ('/save_config', '/save_nodes', '/set_global')


class Answer:
    """What trixd answers a call with."""

    def __init__(self, status: int, body: dict, kind: str = 'application/json'):
        self.status_code, self.body = status, body
        self.text = json.dumps(body)
        self.content = self.text.encode()
        self.headers = {'Content-Type': kind}

    def json(self) -> dict:
        return self.body


class NotJson(Answer):
    """An answer whose body is not JSON."""

    def __init__(self, status: int):
        super().__init__(status, {}, 'text/plain')
        self.text, self.content = 'not json', b'not json'

    def json(self) -> dict:
        raise requests.exceptions.JSONDecodeError('Expecting value', 'not json', 0)


@pytest.fixture
def source(monkeypatch):
    """The account the page signs in to trixd with; peercred unless a test says otherwise."""
    chosen = {'source': trixd_client.PEERCRED}
    monkeypatch.setattr(trixd_client, 'place', lambda: dict(NOWHERE))
    monkeypatch.setattr(trixd_client, 'choose', lambda where: chosen['source'])
    monkeypatch.setattr(trixd_client.Trixd, 'token', lambda self, fresh=False: 'a token')
    return chosen


@pytest.fixture
def client(source):
    app.app.config['TESTING'] = True
    return app.app.test_client()


@pytest.fixture
def trixd(monkeypatch):
    """trixd behind the page: each call is answered by what the test gives for its address,
    and recorded in stand_in.calls as (method, address, body), its time limit in stand_in.timeouts."""
    def stand_in(answers):
        def sender(method):
            def send(self, url, **sent):
                stand_in.calls.append((method, url, sent.get('json')))
                stand_in.timeouts.append(sent.get('timeout'))
                answer = answers(url) if callable(answers) else answers
                if isinstance(answer, Exception):
                    raise answer
                return answer
            return send
        for method in ('get', 'post', 'patch'):
            monkeypatch.setattr(requests.Session, method, sender(method))
    stand_in.calls = []
    stand_in.timeouts = []
    return stand_in


def events(answer) -> list:
    """The events of a stream, as (name, data)."""
    blocks = [block.split('\n', 1) for block in answer.get_data(as_text=True).strip().split('\n\n')]
    return [(name.removeprefix('event: '), json.loads(data.removeprefix('data: '))) for name, data in blocks]


def test_what_luna_refuses_reaches_the_page_under_its_key_with_lunas_status(client, trixd):
    trixd(Answer(403, {'message': 'this needs reader; you hold none'}))
    for route in ('/get_rules', '/get_global'):
        answer = client.get(route)
        assert answer.status_code == 403, route
        assert answer.get_json() == {'response': 'this needs reader; you hold none'}, route


def test_a_message_in_place_of_the_data_is_a_failed_call_whatever_its_status(client, trixd):
    trixd(Answer(200, {'message': 'No rules are configured'}))
    answer = client.get('/get_rules')
    assert answer.status_code == 400
    assert answer.get_json() == {'response': 'No rules are configured'}


def test_a_write_luna_refuses_is_its_status_and_reason_whatever_content_type_it_comes_with(client, trixd):
    refusal = {'message': 'import is not permitted: that is for rootus and admin users'}
    for kind in ('text/html; charset=utf-8', 'application/json'):
        trixd(Answer(403, refusal, kind))
        for route in WRITES:
            answer = client.post(route, json={})
            assert (answer.status_code, answer.get_json()) == (403, {'response': refusal['message']}), (route, kind)


def test_a_write_luna_takes_is_still_a_200(client, trixd):
    trixd(Answer(201, {}, 'text/html; charset=utf-8'))
    assert client.post('/save_config', json={}).status_code == 200
    trixd(Answer(200, {}))
    assert client.post('/save_nodes', json={}).status_code == 200


def test_no_rules_held_reach_the_page_as_one_empty_group(client, trixd):
    trixd(Answer(200, {'groups': []}))
    answer = client.get('/get_rules')
    assert answer.status_code == 200
    assert answer.get_json() == {'groups': [{'name': 'trinityx', 'rules': []}]}


@pytest.mark.parametrize('lost', [requests.exceptions.ConnectionError('connection refused'),
                                  requests.exceptions.ReadTimeout('timed out')], ids=['refused', 'timeout'])
def test_a_trixd_that_does_not_answer_is_a_503_naming_the_address_and_the_socket(client, trixd, lost):
    trixd(lost)
    said = {'response': f'trixd did not answer: {lost}' + TRIED}
    for route in READS:
        answer = client.get(route)
        assert (answer.status_code, answer.get_json()) == (503, said), route
    for route in WRITES:
        answer = client.post(route, json={})
        assert (answer.status_code, answer.get_json()) == (503, said), route


@pytest.fixture
def luna(source, tmp_path, monkeypatch):
    """No trixd here: no trixd ini and no peercred socket, no Luna login of the person's own,
    and the luna.ini the installer renders for OnDemand."""
    source['source'] = trixd_client.LOGIN
    monkeypatch.setenv('HOME', str(tmp_path))
    ini = tmp_path / 'luna.ini'
    ini.write_text('[API]\nUSERNAME = luna\nPASSWORD = secret\nENDPOINT = localhost:7050\n'
                   'PROTOCOL = http\nVERIFY_CERTIFICATE = false\n')
    for module in [module for module in (app, luna_rest) if module is not None]:
        monkeypatch.setattr(module, 'INI_FILE', str(ini), raising=False)
    if credentials is not None:
        monkeypatch.setattr(credentials, '_ondemand_token', '')
    return ini


def test_with_no_trixd_here_every_route_reaches_luna_as_before_trixd(client, trixd, luna):
    def answers(url):
        if url.endswith('/token'):
            return Answer(201, {'token': 'a luna token'})
        if url.endswith('/import/prometheus_rules'):
            return Answer(201, {}, 'text/plain')
        return Answer(200, {'hw': {'nhc': False, 'disabled': False}, 'groups': []})
    trixd(answers)
    for route in READS:
        assert client.get(route).status_code == 200, route
    for route in WRITES:
        assert client.post(route, json={}).status_code == 200, route
    asked = sorted({address.split('?')[0] for _, address, _ in trixd.calls})
    assert asked == ['http://localhost:7050/export/prometheus_hw_rules',
                     'http://localhost:7050/export/prometheus_rules',
                     'http://localhost:7050/export/prometheus_rules_settings',
                     'http://localhost:7050/import/prometheus_hw_rules',
                     'http://localhost:7050/import/prometheus_rules',
                     'http://localhost:7050/import/prometheus_rules_settings',
                     'http://localhost:7050/token']


def test_with_no_trixd_here_the_page_asks_for_no_trixd_login(client, trixd, luna, monkeypatch):
    trixd(Answer(201, {'token': 'a luna token'}))
    monkeypatch.setattr(app.Helper, 'app_url', lambda self, request: {
        'PROMQL_URL': 'p', 'APP_URL': 'a', 'ALERT_URL': 'l'})
    monkeypatch.setattr(app, 'render_template', lambda *args, **kwargs: '<html><body></body></html>')
    answer = client.get('/')
    assert answer.status_code == 200
    assert 'trixd' not in answer.get_data(as_text=True)


def test_with_no_trixd_and_no_luna_account_the_page_gets_lunas_login(client, luna):
    """As the Luna tiles do: the page's calls get the reason under their key, the page the form."""
    luna.unlink()
    for route in READS:
        answer = client.get(route)
        assert (answer.status_code, answer.get_json()) == (401, {'response': 'You are not logged in to Luna'}), route
    page = client.get('/', headers={'Accept': 'text/html'})
    assert page.status_code == 401
    assert 'Luna login' in page.get_data(as_text=True) and 'name="password"' in page.get_data(as_text=True)


def test_a_refused_sign_in_on_a_call_is_a_401_under_the_pages_key(client, monkeypatch):
    def refuse(self, fresh=False):
        raise trixd_client.Refused('trixd refused your peercred sign-in')
    monkeypatch.setattr(trixd_client.Trixd, 'token', refuse)
    for route in READS:
        answer = client.get(route)
        assert answer.status_code == 401, route
        assert answer.get_json() == {'response': 'trixd refused your peercred sign-in' + TRIED}, route


def test_the_node_stream_says_what_luna_refused(client, trixd):
    trixd(Answer(403, {'message': 'this needs reader; you hold none'}))
    answer = client.get('/get_nodes/')
    assert events(answer) == [('error', {'status': False, 'message': 'this needs reader; you hold none'})]


def test_the_node_stream_says_why_when_trixd_stops_answering_between_two_batches(client, trixd):
    nodes = {'config': {'node': {f'node{number:03}': {'hostname': f'node{number:03}'} for number in range(1, 13)}}}
    asked = []

    def answers(url):
        asked.append(url)
        if url.endswith('/config/node'):
            return Answer(200, nodes)
        if len(asked) == 2:
            return Answer(200, {'node001': {}})
        return requests.exceptions.ConnectionError('connection refused')
    trixd(answers)
    seen = events(client.get('/get_nodes/'))
    assert [name for name, _ in seen] == ['meta', 'batch', 'error']
    assert seen[-1][1] == {'status': False, 'message': 'trixd did not answer: connection refused' + TRIED}


def test_an_account_the_peercred_socket_refuses_gets_the_password_prompt(tmp_path, monkeypatch):
    """With no trixd ini readable, the order ends at the prompt, not at the socket's refusal."""
    said = types.SimpleNamespace(status=401, read=lambda: b'{"message": "this account may not sign in to trixd"}')
    socket = types.SimpleNamespace(request=lambda method, url: None, getresponse=lambda: said,
                                   close=lambda: None)
    monkeypatch.setattr(trixd_client, '_SocketConnection', lambda path: socket)
    monkeypatch.setattr(trixd_client, '_listening', lambda path: True)
    monkeypatch.setenv('HOME', str(tmp_path))
    monkeypatch.setattr(trixd_client, 'TRIXD_CONFIG_INI', str(tmp_path / 'no-ondemand.ini'))
    app.app.config['TESTING'] = True
    answer = app.app.test_client().get('/', headers={'Accept': 'text/html'})
    page = answer.get_data(as_text=True)
    assert answer.status_code == 401
    assert 'this account may not sign in to trixd' in page and 'name="password"' in page


# TRIX-2345: the rules are read and written through trixd's prometheus routes, never through
# Luna's export and import plugins, whose files trixd's renders rewrite.

RULE = {'alert': 'NodeDown', 'expr': 'up == 0', 'labels': {'severity': 'critical'}}


def test_no_route_of_the_page_reaches_lunas_export_or_import(client, trixd):
    trixd(Answer(200, {}, 'text/plain'))
    for route in READS:
        client.get(route)
    for route, body in zip(WRITES, ({'groups': []}, [{'hostname': 'node001', 'force': True}],
                                    {'hw': {'nhc': True}})):
        client.post(route, json=body)
    addresses = [address for _, address, _ in trixd.calls]
    assert addresses and not [a for a in addresses if '/export/' in a or '/import/' in a], addresses


def test_the_rules_are_read_as_one_group_with_the_category_their_file_gives(client, trixd):
    trixd(Answer(200, {'groups': [
        {'name': 'trinityx', 'rules': [RULE]},
        {'name': 'service_trinityx', 'rules': [RULE, {**RULE, 'labels': {'category': 'generic'}}]}]}))
    answer = client.get('/get_rules')
    assert trixd.calls[0][:2] == ('get', 'http://localhost:7071/api/v1/prometheus/rules')
    assert [rule['labels'].get('category') for rule in answer.get_json()['groups'][0]['rules']] == \
        ['generic', 'service', 'generic']
    assert len(answer.get_json()['groups']) == 1


def test_a_save_sends_each_rule_to_the_group_of_its_category(client, trixd):
    trixd(Answer(200, {'groups': []}, 'text/plain'))
    service = {**RULE, 'labels': {'category': 'service'}}
    answer = client.post('/save_config', json={'groups': [{'name': 'trinityx', 'rules': [RULE, service]}]})
    assert trixd.calls[-1] == ('patch', 'http://localhost:7071/api/v1/prometheus/rules', {'groups': [
        {'name': 'trinityx', 'rules': [RULE]}, {'name': 'service_trinityx', 'rules': [service]}]})
    assert answer.status_code == 200


def test_the_node_list_asks_whether_each_node_has_rules_without_the_files(client, trixd):
    def answers(url):
        if url.endswith('/config/node'):
            return Answer(200, {'config': {'node': {'node001': {'hostname': 'node001'},
                                                    'node002': {'hostname': 'node002'}}}})
        return Answer(200, {'nodes': [{'node': 'node001', 'exists': True, 'rules': 8},
                                      {'node': 'node002', 'exists': False}]})
    trixd(answers)
    batch = [data for name, data in events(client.get('/get_nodes/')) if name == 'batch'][0]
    assert trixd.calls[-1][1] == 'http://localhost:7071/api/v1/prometheus/hw-rules?nodes=node001,node002&detail=no'
    assert batch['data'] == [{'hostname': 'node001', 'status': True}, {'hostname': 'node002', 'status': False}]


def test_one_nodes_rules_reach_the_page_under_data(client, trixd):
    document = {'groups': [{'name': 'hw', 'rules': [RULE]}]}
    trixd(Answer(200, {'nodes': [{'node': 'node001', 'exists': True, 'rules': 1, 'document': document}]}))
    answer = client.get('/get_nodes/node001')
    assert trixd.calls[-1][1] == 'http://localhost:7071/api/v1/prometheus/hw-rules?nodes=node001'
    assert answer.get_json() == [{'hostname': 'node001', 'status': True, 'data': document}]


def test_a_node_reset_is_one_patch_and_each_node_answers_as_luna_did(client, trixd):
    trixd(Answer(200, {'nodes': [{'node': 'node001', 'ok': True, 'changed': True},
                                 {'node': 'node002', 'ok': False, 'message': 'not a node Luna knows'}]}))
    answer = client.post('/save_nodes', json=[{'hostname': 'node001', 'force': True},
                                             {'hostname': 'node002', 'force': True}])
    assert trixd.calls[-1] == ('patch', 'http://localhost:7071/api/v1/prometheus/hw-rules', {'nodes': [
        {'node': 'node001', 'force': True}, {'node': 'node002', 'force': True}]})
    assert answer.get_json() == {'response': [{'hostname': 'node001', 'status': True},
                                              {'hostname': 'node002', 'status': False,
                                               'message': 'not a node Luna knows'}]}


def test_settings_nobody_has_set_are_both_false(client, trixd):
    trixd(Answer(200, {'settings': {}}))
    answer = client.get('/get_global')
    assert trixd.calls[-1][1] == 'http://localhost:7071/api/v1/prometheus/settings'
    assert answer.get_json() == {'hw': {'nhc': False, 'disabled': False}}


def test_a_settings_save_relabels_every_rule_file_held_as_luna_did(client, trixd):
    def answers(url):
        if url.endswith('/hw-rules-held'):
            return Answer(200, {'nodes': [{'node': 'node001', 'digest': 'a'}]})
        if url.endswith('/hw-rules'):
            return Answer(200, {'nodes': [{'node': 'node001', 'ok': True}]})
        return Answer(200, {'settings': {'hw': {'nhc': True, 'disabled': False}}})
    trixd(answers)
    answer = client.post('/set_global', json={'hw': {'nhc': True}})
    hw = {'nhc': True, 'disabled': False}
    assert trixd.calls == [('patch', 'http://localhost:7071/api/v1/prometheus/settings', {'settings': {'hw': hw}}),
                           ('get', 'http://localhost:7071/api/v1/prometheus/hw-rules-held', None),
                           ('patch', 'http://localhost:7071/api/v1/prometheus/hw-rules',
                            {'nodes': [{'node': 'node001', **hw}]})]
    assert answer.get_json() == {'response': [{'hostname': 'node001', 'status': True}]}


def test_trixd_refusing_a_rules_call_with_502_is_not_retried(source, monkeypatch):
    """The shared retry rule holds for https only, so trixd is reached over https here."""
    rest, = load('alertx', 'rest')
    monkeypatch.setattr(rest.trixd_client, 'place', lambda: {**NOWHERE, 'protocol': 'https'})
    session = rest.Rest().session
    rules = session.get_adapter('https://localhost:7071/api/v1/prometheus/rules').max_retries
    forward = session.get_adapter('https://localhost:7071/api/v1/luna/config/node').max_retries
    assert 502 not in (rules.status_forcelist or ())
    assert 502 in (forward.status_forcelist or ())


def test_a_save_leaves_out_a_category_with_no_rules(client, trixd):
    trixd(Answer(200, {}, 'text/plain'))
    service = {**RULE, 'labels': {'category': 'service'}}
    client.post('/save_config', json={'groups': [{'name': 'trinityx', 'rules': [service]}]})
    assert trixd.calls[-1][2] == {'groups': [{'name': 'service_trinityx', 'rules': [service]}]}


def test_a_node_without_rules_reaches_the_page_with_why(client, trixd):
    trixd(Answer(200, {'nodes': [{'node': 'node001', 'exists': False}]}))
    answer = client.get('/get_nodes/node001')
    assert answer.get_json() == [{'hostname': 'node001', 'status': False,
                                  'message': 'No hardware rules are held for node001.'}]


def test_what_trixd_refuses_on_a_nodes_rules_reaches_the_page_with_its_status(client, trixd):
    trixd(Answer(403, {'message': 'this needs reader; you hold none'}))
    answer = client.get('/get_nodes/node001')
    assert (answer.status_code, answer.get_json()) == (403, {'response': 'this needs reader; you hold none'})


def test_a_settings_save_stops_where_trixd_refuses_the_list_of_held_files(client, trixd):
    def answers(url):
        if url.endswith('/hw-rules-held'):
            return Answer(403, {'message': 'this needs reader; you hold none'})
        return Answer(200, {'settings': {'hw': {'nhc': True, 'disabled': False}}})
    trixd(answers)
    answer = client.post('/set_global', json={'hw': {'nhc': True}})
    assert (answer.status_code, answer.get_json()) == (403, {'response': 'this needs reader; you hold none'})
    assert not [call for call in trixd.calls if call[1].endswith('/hw-rules')]


def test_a_settings_save_with_no_rule_file_held_relabels_nothing(client, trixd):
    def answers(url):
        if url.endswith('/hw-rules-held'):
            return Answer(200, {'nodes': []})
        return Answer(200, {'settings': {'hw': {'nhc': True, 'disabled': False}}})
    trixd(answers)
    answer = client.post('/set_global', json={'hw': {'nhc': True}})
    assert (answer.status_code, answer.get_json()) == (200, {'response': []})
    assert [call[1] for call in trixd.calls] == ['http://localhost:7071/api/v1/prometheus/settings',
                                                 'http://localhost:7071/api/v1/prometheus/hw-rules-held']


def test_a_node_save_answered_without_json_is_no_node_answer(client, trixd):
    trixd(NotJson(200))
    answer = client.post('/save_nodes', json=[{'hostname': 'node001', 'force': True}])
    assert (answer.status_code, answer.get_json()) == (200, {'response': []})


def test_relabelling_many_rule_files_gets_longer_than_one_call(client, trixd):
    held = [{'node': f'node{number:04}', 'digest': 'a'} for number in range(2000)]

    def answers(url):
        if url.endswith('/hw-rules-held'):
            return Answer(200, {'nodes': held})
        if url.endswith('/hw-rules'):
            return Answer(200, {'nodes': []})
        return Answer(200, {'settings': {'hw': {'nhc': True, 'disabled': False}}})
    trixd(answers)
    client.post('/set_global', json={'hw': {'nhc': True}})
    limits = dict((call[1], timeout) for call, timeout in zip(trixd.calls, trixd.timeouts))
    relabel = limits.get('http://localhost:7071/api/v1/prometheus/hw-rules')
    settings = limits.get('http://localhost:7071/api/v1/prometheus/settings')
    assert isinstance(relabel, tuple) and relabel[1] > settings
