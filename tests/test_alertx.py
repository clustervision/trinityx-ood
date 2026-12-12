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
    """trixd behind the page: each call is answered by what the test gives for its address."""
    def stand_in(answers):
        def send(self, url, **sent):
            answer = answers(url) if callable(answers) else answers
            if isinstance(answer, Exception):
                raise answer
            return answer
        monkeypatch.setattr(requests.Session, 'get', send)
        monkeypatch.setattr(requests.Session, 'post', send)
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


def test_what_trixd_gives_reaches_the_page_as_it_is(client, trixd):
    trixd(Answer(200, {'groups': []}))
    answer = client.get('/get_rules')
    assert answer.status_code == 200
    assert answer.get_json() == {'groups': []}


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


def test_with_nobody_to_sign_in_as_the_pages_calls_get_the_reason_under_its_key(client, source):
    source['source'] = trixd_client.LOGIN
    answer = client.get('/get_rules')
    assert answer.status_code == 401
    assert answer.get_json() == {'response': 'You are not logged in to trixd: no peercred socket at '
                                             '/run/trixd/peercred.sock and no trixd ini is readable' + TRIED}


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
