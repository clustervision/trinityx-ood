"""
test_alertx.py — TRIX-2393

What the alertx page is told when trixd, or Luna behind it, does not give what was asked:
the reason under the key the page reads, with the daemon's status, never an HTTP 500.
"""

import http.server
import json
import socket
import threading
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
RULE = {'alert': 'NodeDown', 'expr': 'up == 0', 'labels': {'severity': 'critical'}}
# a body each write takes: a save without rules is refused before it reaches trixd or Luna
BODIES = {'/save_config': {'groups': [{'name': 'trinityx', 'rules': [RULE]}]},
          '/save_nodes': [{'hostname': 'node001', 'force': True}],
          '/set_global': {'hw': {'nhc': True}}}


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
    """The account the page signs in to trixd with, and whether trixd can be reached;
    peercred and within reach unless a test says otherwise."""
    chosen = {'source': trixd_client.PEERCRED, 'reached': True}
    # raising=False: a build that does not ask for reach fails on the assertions instead
    monkeypatch.setattr(app, 'trixd_answers', lambda: chosen['reached'], raising=False)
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
            answer = client.post(route, json=BODIES[route])
            assert (answer.status_code, answer.get_json()) == (403, {'response': refusal['message']}), (route, kind)


def test_a_write_luna_takes_is_still_a_200(client, trixd):
    trixd(Answer(201, {}, 'text/html; charset=utf-8'))
    assert client.post('/save_config', json=BODIES['/save_config']).status_code == 200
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
        answer = client.post(route, json=BODIES[route])
        assert (answer.status_code, answer.get_json()) == (503, said), route


@pytest.fixture
def luna(source, tmp_path, monkeypatch):
    """No trixd within reach, and nobody to sign in to it as: no Luna login of the person's
    own, and the luna.ini the installer renders for OnDemand."""
    source['source'] = trixd_client.LOGIN
    source['reached'] = False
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
        assert client.post(route, json=BODIES[route]).status_code == 200, route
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
        'PROMQL_URL': 'p', 'APP_URL': 'a'})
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
    monkeypatch.setattr(app, 'trixd_answers', lambda: True, raising=False)
    app.app.config['TESTING'] = True
    answer = app.app.test_client().get('/', headers={'Accept': 'text/html'})
    page = answer.get_data(as_text=True)
    assert answer.status_code == 401
    assert 'this account may not sign in to trixd' in page and 'name="password"' in page


# TRIX-2345: the rules are read and written through trixd's prometheus routes, never through
# Luna's export and import plugins, whose files trixd's renders rewrite.


def test_no_route_of_the_page_reaches_lunas_export_or_import(client, trixd):
    trixd(Answer(200, {}, 'text/plain'))
    for route in READS:
        client.get(route)
    for route in WRITES:
        client.post(route, json=BODIES[route]).get_data()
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
    seen = events(client.post('/set_global', json={'hw': {'nhc': True}}))
    hw = {'nhc': True, 'disabled': False}
    assert trixd.calls == [('patch', 'http://localhost:7071/api/v1/prometheus/settings', {'settings': {'hw': hw}}),
                           ('get', 'http://localhost:7071/api/v1/prometheus/hw-rules-held', None),
                           ('patch', 'http://localhost:7071/api/v1/prometheus/hw-rules',
                            {'nodes': [{'node': 'node001', **hw}]})]
    assert [data['data'] for name, data in seen if name == 'batch'] == [[{'hostname': 'node001', 'status': True}]]
    assert seen[-1] == ('done', {'status': True, 'processed': 1, 'total': 1})


@pytest.mark.parametrize('protocol', ('http', 'https'))
@pytest.mark.parametrize('path', ('prometheus/rules', 'luna/config/node', 'alertmanager/alerts'))
def test_every_trixd_call_has_one_retry_rule_whatever_the_protocol(source, monkeypatch, protocol, path):
    """A read answered 503 or 504 is asked twice more; a write and a 502 are never asked again."""
    rest, = load('alertx', 'rest')
    monkeypatch.setattr(rest.trixd_client, 'place', lambda: {**NOWHERE, 'protocol': protocol})
    rule = rest.Rest().session.get_adapter(f'{protocol}://localhost:7071/api/v1/{path}').max_retries
    assert not rule.is_retry('GET', 502)
    assert not rule.is_retry('POST', 503) and not rule.is_retry('PATCH', 503)
    assert (rule.is_retry('GET', 503), rule.is_retry('GET', 504)) == (True, True)
    assert rule.total == 2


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
    answer.get_data()
    assert [call[1] for call in trixd.calls] == ['http://localhost:7071/api/v1/prometheus/settings',
                                                 'http://localhost:7071/api/v1/prometheus/hw-rules-held']
    assert [name for name, _ in events(answer)] == ['meta', 'done']


def test_a_node_save_answered_without_json_is_a_failed_save(client, trixd):
    trixd(NotJson(200))
    answer = client.post('/save_nodes', json=[{'hostname': 'node001', 'force': True}])
    assert answer.status_code == 502
    assert 'may not be saved' in answer.get_json()['response']


def held_nodes(count: int):
    """trixd holding rule files for count nodes; relabel(url) answers each relabel call."""
    names = [f'node{number:04}' for number in range(count)]

    def answers(relabel):
        def answer(url):
            if url.endswith('/hw-rules-held'):
                return Answer(200, {'nodes': [{'node': name, 'digest': 'a'} for name in names]})
            if url.endswith('/hw-rules'):
                return relabel()
            return Answer(200, {'settings': {'hw': {'nhc': True, 'disabled': False}}})
        return answer
    return answers


def relabels(trixd) -> list:
    """The relabel calls sent, as (number of nodes, time limit)."""
    return [(len(body['nodes']), limit) for (method, url, body), limit in zip(trixd.calls, trixd.timeouts)
            if method == 'patch' and url.endswith('/hw-rules')]


def test_a_settings_save_relabels_in_batches_each_with_its_own_time_limit(client, trixd):
    trixd(held_nodes(250)(lambda: Answer(200, {'nodes': []})))
    answer = client.post('/set_global', json={'hw': {'nhc': True}})
    answer.get_data()
    sent = relabels(trixd)
    assert [size for size, _ in sent] == [100, 100, 50]
    assert [limit for _, limit in sent] == [(10, 20.0), (10, 20.0), (10, 15.0)]
    seen = events(answer)
    assert [name for name, _ in seen] == ['meta', 'batch', 'batch', 'batch', 'done']
    assert [(data['batch'], data['batches'], data['processed'], data['total'])
            for name, data in seen if name == 'batch'] == [(1, 3, 100, 250), (2, 3, 200, 250), (3, 3, 250, 250)]


def test_a_batch_trixd_does_not_take_is_named_and_ends_the_relabelling(client, trixd):
    asked = []

    def relabel():
        asked.append(1)
        return (Answer(200, {'nodes': []}) if len(asked) == 1
                else requests.exceptions.ReadTimeout('timed out'))
    trixd(held_nodes(250)(relabel))
    answer = client.post('/set_global', json={'hw': {'nhc': True}})
    answer.get_data()
    assert [size for size, _ in relabels(trixd)] == [100, 100]
    name, last = events(answer)[-1]
    assert name == 'error'
    assert last['message'].startswith('Batch 2 of 3 (node0100 to node0199) failed: trixd did not answer: timed out')
    assert last['message'].endswith('100 of 250 nodes were relabelled before it; save the setting again to relabel them all.')


# trixd is the path whenever it can be reached; Luna only when it cannot, whoever is signed in.

def test_with_trixd_within_reach_nobody_signed_in_gets_trixds_prompt_not_luna(client, trixd, luna, source):
    source['reached'] = True
    trixd(Answer(200, {'groups': []}))
    for route in READS:
        answer = client.get(route)
        assert answer.status_code == 401, route
        assert answer.get_json()['response'].startswith('You are not logged in to trixd'), route
    page = client.get('/', headers={'Accept': 'text/html'})
    assert 'trixd login' in page.get_data(as_text=True) and 'name="password"' in page.get_data(as_text=True)
    assert trixd.calls == []


def test_with_trixd_out_of_reach_reads_and_saves_go_to_luna_whoever_is_signed_in(client, trixd, luna, source):
    source['source'] = trixd_client.PEERCRED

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
        assert client.post(route, json=BODIES[route]).status_code == 200, route
    hosts = {address.split('/')[2] for _, address, _ in trixd.calls}
    assert hosts == {'localhost:7050'}


def test_reach_is_asked_once_for_a_request_however_many_calls_it_makes(client, trixd, monkeypatch):
    asked = []
    monkeypatch.setattr(app, 'trixd_answers', lambda: asked.append(1) or True, raising=False)
    nodes = {'config': {'node': {f'node{number:03}': {'hostname': f'node{number:03}'} for number in range(1, 26)}}}
    trixd(lambda url: Answer(200, nodes if url.endswith('/config/node') else {'nodes': []}))
    seen = events(client.get('/get_nodes/'))
    assert [name for name, _ in seen].count('batch') == 3
    assert len(asked) == 1


def test_reach_is_a_connection_to_trixds_address(monkeypatch):
    listener = socket.socket()
    listener.bind(('127.0.0.1', 0))
    listener.listen(1)
    port = listener.getsockname()[1]
    monkeypatch.setattr(trixd_client, 'place', lambda: {**NOWHERE, 'endpoint': f'127.0.0.1:{port}'})
    reach = getattr(app, 'trixd_answers', lambda: None)
    try:
        assert reach() is True
    finally:
        listener.close()
    assert reach() is False


# A save without rules empties both rule files in trixd, so it is never sent by accident.

@pytest.mark.parametrize('body', ['null', '[]', '{}', '{"groups": null}', '{"rules": []}'])
def test_a_save_that_is_not_a_document_with_groups_is_refused_and_never_sent(client, trixd, body):
    trixd(Answer(200, {}))
    answer = client.post('/save_config', data=body, content_type='application/json')
    assert answer.status_code == 400
    assert answer.get_json()['response'].startswith('Nothing was saved')
    assert trixd.calls == []


def test_a_save_without_rules_is_sent_only_when_confirmed(client, trixd):
    trixd(Answer(200, {}))
    empty = {'groups': [{'name': 'trinityx', 'rules': []}]}
    answer = client.post('/save_config', json=empty)
    assert answer.status_code == 409
    assert trixd.calls == []
    answer = client.post('/save_config?empty=confirmed', json=empty)
    assert answer.status_code == 200
    assert trixd.calls == [('patch', 'http://localhost:7071/api/v1/prometheus/rules', {'groups': []})]


# trixd's own 503 is shown after a short second try of a read, never of a save.

class Busy(http.server.BaseHTTPRequestHandler):
    """A trixd that answers 503 with its reason: every save, and the first three tries of a
    read, so that a build that goes on asking gets its answer at the fourth and ends."""
    seen = []

    def answer(self):
        self.seen.append(self.command)
        busy = self.command != 'GET' or len(self.seen) <= 3
        body = b'{"message": "Luna does not answer"}' if busy else b'{"groups": []}'
        self.send_response(503 if busy else 200)
        self.send_header('Content-Type', 'application/json')
        self.send_header('Content-Length', str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    do_GET = do_PATCH = do_POST = answer

    def log_message(self, *args):
        pass


@pytest.fixture
def busy(source, monkeypatch):
    Busy.seen = []
    server = http.server.ThreadingHTTPServer(('127.0.0.1', 0), Busy)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    monkeypatch.setattr(trixd_client, 'place', lambda: {**NOWHERE, 'endpoint': f'127.0.0.1:{server.server_port}'})
    yield Busy
    server.shutdown()
    server.server_close()


def test_a_read_trixd_answers_503_is_asked_three_times_and_then_shown(client, busy):
    answer = client.get('/get_rules')
    assert busy.seen == ['GET'] * 3
    assert (answer.status_code, answer.get_json()) == (503, {'response': 'Luna does not answer'})


def test_a_save_trixd_answers_503_is_sent_once_and_shown(client, busy):
    answer = client.post('/save_config', json=BODIES['/save_config'])
    assert busy.seen == ['PATCH']
    assert (answer.status_code, answer.get_json()) == (503, {'response': 'Luna does not answer'})


def test_a_read_of_the_forward_to_luna_answered_503_is_asked_three_times_and_then_shown(client, busy):
    answer = client.get('/get_nodes/')
    assert events(answer) == [('error', {'status': False, 'message': 'Luna does not answer'})]
    assert busy.seen == ['GET'] * 3


# TRIX-2433: alerts and silences through trixd's alertmanager plugin
ALERTMANAGER = 'http://localhost:7071/api/v1/alertmanager'
AM_READS = {'/get_alerts': 'alerts', '/get_silences': 'silences', '/get_alertmanager': 'status'}
AM_WRITES = {'/save_silence': 'actions/silence', '/expire_silence': 'actions/expire'}
SILENCE = {'matchers': [{'label': 'alertname', 'value': 'NodeDown'}, {'label': 'hostname', 'value': 'node001'}],
           'comment': 'disk swap', 'duration': '90m'}


@pytest.mark.parametrize('route', AM_READS)
def test_alerts_silences_and_status_are_read_from_trixd_as_it_answers_them(client, trixd, route):
    held = {'source': 'alertmanager', 'count': 2, 'alerts': [
        {'name': 'NodeDown', 'state': 'active', 'silenced_by': []},
        {'name': 'DiskFull', 'state': 'suppressed', 'silenced_by': ['4b1c']}]}
    trixd(Answer(200, held))
    answer = client.get(route)
    assert answer.status_code == 200
    assert answer.get_json() == held
    assert [(method, address) for method, address, _ in trixd.calls] == [('get', f'{ALERTMANAGER}/{AM_READS[route]}')]


def test_a_silence_is_made_in_the_callers_name_whatever_the_page_says(client, trixd):
    trixd(Answer(200, {'silence_id': '4b1c', 'created_by': 'harry'}))
    answer = client.post('/save_silence', json={**SILENCE, 'createdBy': 'admin', 'created_by': 'admin'})
    assert answer.status_code == 200
    assert answer.get_json() == {'silence_id': '4b1c', 'created_by': 'harry'}
    assert trixd.calls == [('post', f'{ALERTMANAGER}/actions/silence', SILENCE)]


def test_a_silence_is_ended_early_through_trixd(client, trixd):
    trixd(Answer(200, {'silence_id': '4b1c', 'expired_by': 'harry'}))
    answer = client.post('/expire_silence', json={'silence_id': '4b1c'})
    assert answer.status_code == 200
    assert trixd.calls == [('post', f'{ALERTMANAGER}/actions/expire', {'silence_id': '4b1c'})]


@pytest.mark.parametrize('route', AM_WRITES)
def test_what_trixd_refuses_on_a_silence_reaches_the_page_with_its_status(client, trixd, route):
    trixd(Answer(403, {'message': 'this needs operator; you hold reader'}))
    answer = client.post(route, json={**SILENCE, 'silence_id': '4b1c'})
    assert (answer.status_code, answer.get_json()) == (403, {'response': 'this needs operator; you hold reader'})


def test_alertmanager_away_is_trixds_502_and_reason(client, trixd):
    trixd(Answer(502, {'message': 'Alertmanager is not answering'}))
    answer = client.get('/get_silences')
    assert (answer.status_code, answer.get_json()) == (502, {'response': 'Alertmanager is not answering'})


@pytest.mark.parametrize('route', AM_WRITES)
def test_a_silence_request_that_is_not_a_document_is_refused_and_never_sent(client, trixd, route):
    answer = client.post(route, data='[]', content_type='application/json')
    assert answer.status_code == 400
    assert trixd.calls == []


@pytest.mark.parametrize('route', [*AM_READS, *AM_WRITES])
def test_with_no_trixd_here_alerts_and_silences_say_they_need_it_and_call_nothing(client, trixd, luna, route):
    trixd(Answer(201, {'token': 'a luna token'}))
    answer = client.post(route, json=SILENCE) if route in AM_WRITES else client.get(route)
    assert answer.status_code == 503
    assert 'need trixd' in answer.get_json()['response']
    assert [address for _, address, _ in trixd.calls if not address.endswith('/token')] == []


def test_a_silence_trixd_answers_503_is_sent_once_and_shown(client, busy):
    answer = client.post('/save_silence', json=SILENCE)
    assert busy.seen == ['POST']
    assert (answer.status_code, answer.get_json()) == (503, {'response': 'Luna does not answer'})


def test_a_read_of_the_alerts_answered_503_is_asked_three_times(client, busy):
    answer = client.get('/get_alerts')
    assert busy.seen == ['GET'] * 3
    assert answer.status_code == 503


def test_no_way_to_alertmanager_is_left_in_the_page_or_the_routes(client, trixd, monkeypatch, tmp_path):
    (tmp_path / 'admin.txt').write_text('a planted password')
    # setitem on the module's globals: the old build reads the folder from there, the new one never
    monkeypatch.setitem(app.Helper.app_url.__globals__, 'ALERT_MANAGER_DIR', str(tmp_path))
    monkeypatch.setattr(app.Helper, 'detect_protocol', lambda self, host, port, timeout=2: 'http')
    assert client.post('/proxy_post?url=http://127.0.0.1:1/', json={}).status_code == 404
    page = client.get('/')
    assert page.status_code == 200
    assert 'a planted password' not in page.get_data(as_text=True)
    assert 'ALERT_URL' not in page.get_data(as_text=True)
