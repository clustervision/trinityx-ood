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

NOWHERE = {'endpoint': 'localhost:7071', 'protocol': 'http', 'verify': False,
           'socket': '/run/trixd/peercred.sock', 'file': None}
TRIED = ('. Tried: trixd address http://localhost:7071 (the default, as no trixd ini is readable), '
         'peercred socket /run/trixd/peercred.sock')
READS = ('/get_rules', '/get_global', '/get_nodes/node001')
WRITES = ('/save_config', '/save_nodes', '/set_global')
RULE = {'alert': 'NodeDown', 'expr': 'up == 0', 'labels': {'severity': 'critical'}}
SETTINGS = 'http://localhost:7071/api/v1/prometheus/settings'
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
    and recorded in stand_in.calls as (method, address, body), its time limit in stand_in.timeouts
    and its query in stand_in.queries."""
    def stand_in(answers):
        def sender(method):
            def send(self, url, **sent):
                stand_in.calls.append((method, url, sent.get('json')))
                stand_in.timeouts.append(sent.get('timeout'))
                stand_in.queries.append(sent.get('params'))
                answer = answers(url) if callable(answers) else answers
                if isinstance(answer, Exception):
                    raise answer
                return answer
            return send
        for method in ('get', 'post', 'patch'):
            monkeypatch.setattr(requests.Session, method, sender(method))
    stand_in.calls = []
    stand_in.timeouts = []
    stand_in.queries = []
    return stand_in


def past_the_read(trixd, answer, held=None):
    """answer for every call but the read of the held settings that a settings save starts with."""
    def answers(url):
        if trixd.calls[-1][:2] == ('get', SETTINGS):
            return Answer(200, {'settings': {'hw': held or {}}})
        return answer
    return answers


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
        trixd(past_the_read(trixd, Answer(403, refusal, kind)))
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
    trixd(past_the_read(trixd, lost))
    for route in WRITES:
        answer = client.post(route, json=BODIES[route])
        assert (answer.status_code, answer.get_json()) == (503, said), route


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


@pytest.mark.parametrize('held, shown', [
    ({}, {'nhc': True, 'disabled': False}),
    ({'hw': {'nhc': False, 'disabled': True}}, {'nhc': False, 'disabled': True}),
], ids=('none held', 'as held'))
def test_the_settings_reach_the_page_as_trixd_writes_them_into_new_rules(client, trixd, held, shown):
    trixd(Answer(200, {'settings': held}))
    answer = client.get('/get_global')
    assert trixd.calls[-1][1] == 'http://localhost:7071/api/v1/prometheus/settings'
    assert answer.get_json() == {'hw': shown}


@pytest.mark.parametrize('held, sent, saved', [
    ({'nhc': True, 'disabled': False}, {'disabled': True}, {'nhc': True, 'disabled': True}),
    ({'nhc': False, 'disabled': True}, {'nhc': True}, {'nhc': True, 'disabled': True}),
    ({}, {'disabled': True}, {'nhc': True, 'disabled': True}),
], ids=repr)
def test_a_settings_save_of_one_switch_keeps_the_other_as_trixd_holds_it(client, trixd, held, sent, saved):
    trixd(past_the_read(trixd, Answer(200, {'nodes': []}), held))
    client.post('/set_global', json={'hw': sent}).get_data()
    assert [body for method, url, body in trixd.calls if (method, url) == ('patch', SETTINGS)] == [{'settings': {'hw': saved}}]


@pytest.mark.parametrize('read, status, said', [
    (Answer(502, {'message': 'no settings today'}), 502, 'no settings today'),
    (NotJson(200), 502, 'trixd answered the settings with something other than JSON, so nothing was saved'),
], ids=('refused', 'not json'))
def test_a_settings_save_sends_nothing_when_the_held_settings_cannot_be_read(client, trixd, read, status, said):
    trixd(read)
    answer = client.post('/set_global', json={'hw': {'disabled': True}})
    assert [call[:2] for call in trixd.calls if call[0] != 'get'] == []
    assert (answer.status_code, answer.get_json()) == (status, {'response': said})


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
    assert trixd.calls == [('get', SETTINGS, None),
                           ('patch', 'http://localhost:7071/api/v1/prometheus/settings', {'settings': {'hw': hw}}),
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
    assert [call[:2] for call in trixd.calls] == [('get', SETTINGS), ('patch', SETTINGS),
                                                  ('get', 'http://localhost:7071/api/v1/prometheus/hw-rules-held')]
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


def test_nobody_signed_in_gets_trixds_prompt(client, trixd, source):
    source['source'] = trixd_client.LOGIN
    trixd(Answer(200, {'groups': []}))
    for route in READS:
        answer = client.get(route)
        assert answer.status_code == 401, route
        assert answer.get_json()['response'].startswith('You are not logged in to trixd'), route
    page = client.get('/', headers={'Accept': 'text/html'})
    assert 'trixd login' in page.get_data(as_text=True) and 'name="password"' in page.get_data(as_text=True)
    assert trixd.calls == []


def test_a_trixd_nothing_answers_for_is_trixd_clients_reason_on_every_route_and_the_page(tmp_path, monkeypatch):
    """No Luna to fall back to: the page shows why, as the Slurm and Users apps do."""
    closed = socket.socket()
    closed.bind(('127.0.0.1', 0))
    port = closed.getsockname()[1]
    closed.close()
    monkeypatch.setattr(trixd_client, 'place', lambda: {**NOWHERE, 'endpoint': f'127.0.0.1:{port}'})
    monkeypatch.setattr(trixd_client, 'choose', lambda where, peercred=True: trixd_client.CONFIG)
    monkeypatch.setenv('HOME', str(tmp_path))
    ini = tmp_path / 'trixd.ini'
    ini.write_text(f'[API]\nUSERNAME = ood\nPASSWORD = secret\nENDPOINT = 127.0.0.1:{port}\nPROTOCOL = http\n')
    monkeypatch.setattr(trixd_client, 'TRIXD_CONFIG_INI', str(ini))
    app.app.config['TESTING'] = True
    client = app.app.test_client()
    said = f'trixd did not answer at http://127.0.0.1:{port}/api/v1'
    for route in (*READS, *AM_READS):
        answer = client.get(route)
        assert answer.status_code == 503, route
        assert answer.get_json()['response'].startswith(said), route
    for route in (*WRITES, *AM_WRITES):
        answer = client.post(route, json=BODIES.get(route, SILENCE))
        assert answer.status_code == 503, route
        assert answer.get_json()['response'].startswith(said), route
    page = client.get('/', headers={'Accept': 'text/html'})
    assert page.status_code == 503
    assert said in page.get_data(as_text=True) and 'Luna' not in page.get_data(as_text=True)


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


def test_a_silence_planned_ahead_reaches_trixd_with_its_start(client, trixd):
    planned = {**SILENCE, 'starts_at': '2999-01-01T10:00:00.000Z'}
    trixd(Answer(200, {'silence_id': '4b1c', 'created_by': 'harry', 'starts_at': planned['starts_at']}))
    answer = client.post('/save_silence', json=planned)
    assert answer.status_code == 200
    assert trixd.calls == [('post', f'{ALERTMANAGER}/actions/silence', planned)]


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
    assert client.post('/proxy_post?url=http://127.0.0.1:1/', json={}).status_code == 404
    page = client.get('/')
    assert page.status_code == 200
    assert 'a planted password' not in page.get_data(as_text=True)
    assert 'ALERT_URL' not in page.get_data(as_text=True)


def test_the_alerts_read_every_minute_are_logged_only_when_trixd_refuses_them(client, trixd, caplog):
    caplog.set_level('INFO')
    trixd(Answer(200, {'source': 'alertmanager', 'alerts': [{'name': 'a firing alert'}]}))
    client.get('/get_alerts')
    assert 'HTTP Code 200' in caplog.text and 'a firing alert' not in caplog.text
    trixd(Answer(403, {'message': 'this needs reader; you hold none'}))
    client.get('/get_alerts')
    assert 'this needs reader; you hold none' in caplog.text


def test_the_page_and_its_routes_reach_prometheus_through_trixd_only(client, trixd, monkeypatch):
    """No route fetches an address it is given, and the page is told no address of Prometheus."""
    fetched = []
    monkeypatch.setattr(requests, 'get', lambda url, **_: fetched.append(url) or Answer(200, {}))
    trixd(Answer(200, {}))
    answer = client.get('/proxy', query_string={'url': 'http://localhost:9090/api/v1/labels'})
    assert (answer.status_code, fetched) == (404, [])
    page = client.get('/')
    assert page.status_code == 200
    assert fetched == [], 'the page was built by asking port 9090 which scheme it speaks'
    assert 'PROMQL_URL' not in page.get_data(as_text=True) and ':9090' not in page.get_data(as_text=True)


def test_the_rules_and_the_hosts_of_the_overview_are_read_through_trixd(client, trixd):
    """In Prometheus' own words, which the page reads; nothing asks Prometheus itself."""
    alert = {'name': 'NodeDown', 'state': 'firing', 'labels': {'hostname': 'node001'}, 'starts_at': 'then', 'value': '1'}
    rule = {'name': 'NodeDown', 'type': 'alerting', 'state': 'firing', 'labels': {'nhc': 'true'}, 'last_evaluation': 'now',
            'evaluation_time': 0.1, 'keep_firing_for': 60}
    prometheus = 'http://localhost:7071/api/v1/prometheus'
    held = {f'{prometheus}/reported/rules': {'groups': [{'name': 'trinityx', 'rules': [{**rule, 'alerts': [alert]}]}]},
            f'{prometheus}/reported/hostnames': {'count': 2, 'hostnames': ['node001', 'storage01']}}
    trixd(lambda url: Answer(200, held[url]))
    answer = client.get('/get_reported')
    assert answer.status_code == 200
    shown, = answer.get_json()['groups'][0]['rules']
    assert (shown['state'], shown['lastEvaluation'], shown['keepFiringFor']) == ('firing', 'now', 60)
    assert [(one['state'], one['activeAt'], one['labels']) for one in shown['alerts']] == [('firing', 'then', {'hostname': 'node001'})]
    assert client.get('/get_hostnames').get_json()['hostnames'] == ['node001', 'storage01']
    assert [url for _, url, _ in trixd.calls if 'prometheus' in url] == list(held)


@pytest.mark.parametrize('route', ['/get_reported', '/get_hostnames'])
def test_prometheus_away_is_trixds_reason_and_never_an_empty_overview(client, trixd, route):
    trixd(Answer(502, {'message': 'Prometheus is not answering'}))
    answer = client.get(route)
    assert (answer.status_code, answer.get_json()) == (502, {'response': 'Prometheus is not answering'})


def test_rules_answered_without_their_alerts_are_refused_and_not_shown_as_nothing_firing(client, trixd):
    rule = {'name': 'NodeDown', 'state': 'firing', 'last_evaluation': 'now', 'evaluation_time': 0.1, 'keep_firing_for': 60}
    trixd(Answer(200, {'groups': [{'name': 'trinityx', 'rules': [rule]}]}))
    answer = client.get('/get_reported')
    assert (answer.status_code, answer.get_json()) == (502, {'response': "trixd answered the rules without 'alerts'"})


@pytest.mark.parametrize('asked, sent', [('node001.cluster', 'node001.cluster'), ('no%3Fde%2301', 'no%3Fde%2301')])
def test_the_hardware_of_one_node_is_read_through_trixd(client, trixd, asked, sent):
    """In Prometheus' own words, which the page reads; the name stays one part of trixd's path."""
    parts = [{'id': 'cpu:0', 'class': 'processor', 'hostname': 'node001.cluster'}, {'id': 'bank:0', 'slot': 'DIMM_A1'}]
    trixd(Answer(200, {'count': 2, 'components': parts}))
    answer = client.get(f'/get_inventory/{asked}')
    assert answer.status_code == 200
    assert answer.get_json() == {'data': {'result': [{'metric': part} for part in parts]}}
    assert [(method, url) for method, url, _ in trixd.calls] == [
        ('get', f'http://localhost:7071/api/v1/prometheus/reported/hardware/{sent}')]


@pytest.mark.parametrize('status, said', [(502, 'Prometheus is not answering'), (403, 'this needs reader; you hold none')])
def test_what_trixd_refuses_on_the_hardware_reaches_the_page_with_its_status(client, trixd, status, said):
    trixd(Answer(status, {'message': said}))
    answer = client.get('/get_inventory/node001.cluster')
    assert (answer.status_code, answer.get_json()) == (status, {'response': said})


def test_hardware_answered_without_its_parts_is_refused_and_not_shown_as_a_node_without_any(client, trixd):
    trixd(Answer(200, {'count': 2}))
    answer = client.get('/get_inventory/node001.cluster')
    assert (answer.status_code, answer.get_json()) == (502, {'response': "trixd answered the hardware without 'components'"})


PROMETHEUS = 'http://localhost:7071/api/v1/prometheus'


@pytest.mark.parametrize('asked, sent, query, held', [
    ('/promql/labels', 'reported/labels', None, {'count': 2, 'truncated': False, 'names': ['exporter', 'hostname']}),
    ('/promql/label/luna_group/values', 'reported/labels/luna_group', None, {'count': 2, 'truncated': False, 'values': ['compute', 'gpu']}),
    ('/promql/label/__name__/values?exporter=node&start=1&end=2', 'reported/labels/__name__', {'exporter': 'node'},
     {'count': 1, 'truncated': False, 'values': ['node_load1']}),
    ('/promql/label/no%3Fde%23/values', 'reported/labels/no%3Fde%23', None, {'count': 0, 'truncated': False, 'values': []})])
def test_the_names_the_editor_and_the_wizard_complete_from_are_read_through_trixd(client, trixd, asked, sent, query, held):
    """In the path and the words of Prometheus, which the editor's client asks and reads; only the exporter is passed on."""
    trixd(Answer(200, held))
    answer = client.get(asked)
    assert answer.status_code == 200
    assert answer.get_json() == {'status': 'success', 'data': held.get('names', held.get('values'))}
    assert [(method, url) for method, url, _ in trixd.calls] == [('get', f'{PROMETHEUS}/{sent}')]
    assert trixd.queries == [query]


def test_an_expression_is_tried_through_trixd_and_charted_in_prometheus_words(client, trixd):
    """Only the expression is sent on; the count of every series comes back beside the ones charted."""
    series = [{'labels': {'luna_group': 'compute'}, 'points': [[1798465163, '9.2'], [1798465178, '9.4']]}]
    trixd(Answer(200, {'count': 51, 'series': series}))
    answer = client.post('/query_prometheus', json={'promql': 'avg(node_load1) by (luna_group) > 8', 'start': 0, 'query': 'up'})
    assert answer.status_code == 200
    assert answer.get_json() == {'count': 51, 'data': {'result': [
        {'metric': {'luna_group': 'compute'}, 'values': [[1798465163, '9.2'], [1798465178, '9.4']]}]}}
    assert trixd.calls == [('post', f'{PROMETHEUS}/query', {'promql': 'avg(node_load1) by (luna_group) > 8'})]


@pytest.mark.parametrize('status, said', [(400, 'Prometheus does not take this expression: 1:24: parse error'),
                                          (403, 'this needs manager; you hold reader'), (502, 'Prometheus is not answering')])
def test_what_trixd_refuses_on_the_names_and_the_query_reaches_the_page_with_its_status(client, trixd, status, said):
    trixd(Answer(status, {'message': said}))
    for answer in (client.get('/promql/labels'), client.get('/promql/label/exporter/values'),
                   client.post('/query_prometheus', json={'promql': 'up >'})):
        assert (answer.status_code, answer.get_json()) == (status, {'response': said})


@pytest.mark.parametrize('route, held, said', [
    ('/promql/labels', {'count': 2}, "trixd answered the label names without 'names'"),
    ('/promql/label/exporter/values', {'count': 2}, "trixd answered the values of exporter without 'values'"),
    ('/query_prometheus', {'count': 2}, "trixd answered the query without 'series'")])
def test_names_or_a_query_answered_without_their_content_are_refused_and_not_shown_as_nothing(client, trixd, route, held, said):
    trixd(Answer(200, held))
    answer = client.post(route, json={'promql': 'up'}) if route == '/query_prometheus' else client.get(route)
    assert (answer.status_code, answer.get_json()) == (502, {'response': said})


def test_a_query_that_is_not_a_document_is_refused_and_never_sent(client, trixd):
    answer = client.post('/query_prometheus', data='[]', content_type='application/json')
    assert answer.status_code == 400
    assert trixd.calls == []
