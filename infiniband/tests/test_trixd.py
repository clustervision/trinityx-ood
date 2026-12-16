"""
test_trixd.py — TRIX-2541

The page reaches the fabric, Slurm and Luna through trixd whenever trixd can be reached, and
works as it did before trixd only where it cannot. A refusal from trixd is shown, never
routed around; only a trixd without the fabric plugin sends the topology back to the local
scan.
"""

import json
import socket

import pytest
import requests

import app
import trixd_client

from .test_fabric_errors import SWITCH_AND_HOST

# the reach probe as shipped, before a fixture stands in for it; None on a build without one
REACH = getattr(app, 'trixd_answers', None)
NOWHERE = {'endpoint': 'localhost:7071', 'protocol': 'http', 'verify': False,
           'socket': '/run/trixd/peercred.sock', 'file': None}
BASE = 'http://localhost:7071/api/v1'

SWITCH, HCA = '0000000000000001', '0000000000000002'
# the fabric of test_fabric_errors.SWITCH_AND_HOST, as trixd's fabric plugin answers it
TOPOLOGY = {
    'why': [], 'scanned_at': '2026-12-16T14:02:11Z', 'age': 12, 'refreshing': False, 'unmapped': 0,
    'devices': [{'guid': SWITCH, 'type': 'switch', 'description': 'switch01', 'node': '', 'ports': 36},
                {'guid': HCA, 'type': 'hca', 'description': 'node001 HCA-1', 'node': 'node001', 'ports': 1}],
    'links': [{'a': {'guid': HCA, 'port': 1}, 'b': {'guid': SWITCH, 'port': 1}, 'width': '4x', 'speed': 'HDR'}],
}
PORTS = {
    'why': [], 'counters_from': 'prometheus', 'degraded': '',
    'ports': [{'guid': HCA, 'port': 1, 'node': 'node001', 'state': 'up', 'width': '4x', 'speed': 'HDR',
               'peer': {'guid': SWITCH, 'port': 1},
               'counters': [{'metric': 'symbol_error_total', 'value': 14, 'severity': 'warning'},
                            {'metric': 'delta_1h_symbol_error_total', 'value': 3, 'severity': 'danger'}]},
              {'guid': SWITCH, 'port': 1, 'node': '', 'state': 'up', 'width': '4x', 'speed': 'HDR',
               'peer': {'guid': HCA, 'port': 1}, 'counters': []}],
}
# the same counters as the app reads them from Prometheus itself
PROMETHEUS = {HCA: {'1': {'symbol_error_total': '14', 'delta_1h_symbol_error_total': '3'}}}
NO_INFINIBAND = 'No InfiniBand hardware was found on this controller.'
STATES = [{'name': 'node001', 'state': ['IDLE'], 'reason': ''},
          {'name': 'node002', 'state': ['IDLE', 'DRAIN'], 'reason': '[admin] IB Analyzer drained node'},
          {'name': 'node003', 'state': ['DOWN', 'NOT_RESPONDING'], 'reason': 'Not responding'}]


class Answer:
    """What trixd answers a call with."""

    def __init__(self, status: int, body):
        self.status_code, self.body = status, body
        self.text = json.dumps(body)
        self.content = self.text.encode()

    def json(self):
        return self.body


def refuse(*args, **kwargs):
    raise AssertionError("today's mechanism ran although trixd answers")


class Untouched:
    """Today's mechanism, which no call may reach while trixd answers."""

    def __init__(self, *args, **kwargs):
        pass

    def __getattr__(self, name):
        raise AssertionError(f'{name} ran although trixd answers')


@pytest.fixture
def source(monkeypatch):
    """trixd within reach and the person signed in through peercred, unless a test says otherwise."""
    chosen = {'source': trixd_client.PEERCRED}
    monkeypatch.setattr(trixd_client, 'place', lambda: dict(NOWHERE))
    monkeypatch.setattr(trixd_client, 'choose', lambda where, peercred=True: chosen['source'])
    monkeypatch.setattr(trixd_client.Trixd, 'token', lambda self, fresh=False: 'a token')
    return chosen


@pytest.fixture
def here(client, app_module, source, monkeypatch):
    """The page with trixd within reach, and nothing of today's mechanism to fall back on."""
    monkeypatch.setattr(app_module, 'trixd_answers', lambda: True, raising=False)
    monkeypatch.setattr(app_module, 'Helper', Untouched)
    monkeypatch.setattr(app_module, 'Rest', Untouched)
    monkeypatch.setattr(app_module, 'fabric_unavailable', refuse)
    monkeypatch.setattr(app_module.subprocess, 'run', refuse)
    monkeypatch.setattr(app_module.requests, 'get', refuse)
    return client


@pytest.fixture
def trixd(monkeypatch):
    """trixd behind the page: each call is answered by what the test gives for its path, and
    recorded in stand_in.calls as (method, path, body), its time limit in stand_in.timeouts."""
    def stand_in(answers):
        def request(self, method, url, **sent):
            path = url.removeprefix(f'{BASE}/')
            stand_in.calls.append((method, path, sent.get('json')))
            stand_in.timeouts.append(sent.get('timeout'))
            answer = answers(method, path)
            if isinstance(answer, Exception):
                raise answer
            return answer
        monkeypatch.setattr(requests.Session, 'request', request)
    stand_in.calls = []
    stand_in.timeouts = []
    return stand_in


def answered(response):
    """The page's JSON, once the route answered at all; an HTTP 500 fails here on its status."""
    assert response.status_code == 200, response.get_data(as_text=True)
    return response.get_json()


def fabric(topology=TOPOLOGY, ports=PORTS, states=STATES):
    def answers(method, path):
        return Answer(200, {'fabric/topology': topology, 'fabric/ports': ports,
                            'slurm/nodes/state': states}.get(path, {'names': ['node001']}))
    return answers


# ── topology and counters ────────────────────────────────────────────────

def test_with_trixd_here_the_graph_is_trixds_fabric_drawn_as_the_local_scan_draws_it(here, app_module, trixd, settings):
    trixd(fabric())
    payload = answered(here.get('/graph'))
    expected = json.loads(json.dumps(app_module._parse_graph(SWITCH_AND_HOST, PROMETHEUS)))
    assert {'nodes': payload['nodes'], 'links': payload['links']} == expected
    assert 'notice' not in payload
    assert [(method, path) for method, path, _ in trixd.calls] == [('GET', 'fabric/topology'), ('GET', 'fabric/ports')]
    # the first scan after trixd starts is waited for: trixd's 60 s and 40 for the node names
    assert set(trixd.timeouts) == {settings['TRIXD_FABRIC_TIMEOUT']}
    assert settings['TRIXD_FABRIC_TIMEOUT'] >= 100


def test_trixds_reason_for_an_empty_fabric_reaches_the_page_in_words(here, trixd):
    trixd(fabric({**TOPOLOGY, 'why': [NO_INFINIBAND], 'devices': [], 'links': []},
                 {**PORTS, 'why': [NO_INFINIBAND], 'ports': []}))
    payload = answered(here.get('/graph'))
    assert (payload['nodes'], payload['links']) == ([], [])
    assert payload['notice'] == {'level': 'info', 'message': NO_INFINIBAND}


def test_a_device_trixd_names_starts_with_its_luna_name_and_trixds_caveats_are_shown_as_text(here, trixd):
    luna_away = 'The node names could not be read from Luna, so no device carries one: <urlopen error timed out>'
    devices = [{**TOPOLOGY['devices'][0]},
               {**TOPOLOGY['devices'][1], 'description': 'node001.cluster mlx5_0'},
               {'guid': '0000000000000003', 'type': 'hca', 'description': 'node002 mlx5_0', 'node': '', 'ports': 1}]
    trixd(fabric({**TOPOLOGY, 'why': [luna_away], 'devices': devices},
                 {**PORTS, 'degraded': 'Prometheus did not answer, so no port counters are read'}))
    payload = answered(here.get('/graph'))
    assert [node['name'] for node in payload['nodes']] == ['switch01', 'node001 mlx5_0', 'node002 mlx5_0']
    assert payload['notice']['level'] == 'warning'
    message = payload['notice']['message']
    assert 'could not be read from Luna' in message and 'Prometheus did not answer' in message
    # the page renders a notice as HTML
    assert '&lt;urlopen error timed out&gt;' in message and '<urlopen' not in message


@pytest.mark.parametrize('status', [401, 403, 500, 502, 503])
def test_a_fabric_refusal_is_shown_with_trixds_words_and_nothing_falls_back(here, trixd, status):
    said = 'ibnetdiscover exited 255; the reason is in the journal'
    trixd(lambda method, path: Answer(status, {'message': said}))
    answer = here.get('/graph')
    assert (answer.status_code, answer.get_json()) == (status, {'message': said})


def test_a_trixd_without_the_fabric_plugin_sends_the_topology_alone_to_the_local_scan(here, app_module, trixd, monkeypatch):
    monkeypatch.setattr(app_module, 'fabric_unavailable', lambda: {'level': 'info', 'message': 'scanned here'})
    trixd(lambda method, path: Answer(404, {'message': 'Not Found'}) if path.startswith('fabric/')
          else fabric()(method, path))
    payload = answered(here.get('/graph'))
    assert payload['notice']['message'] == 'scanned here'
    assert [path for _, path, _ in trixd.calls] == ['fabric/topology']
    assert answered(here.post('/slurm_action/drain', json=['node001']))['status'] is True
    assert ('POST', 'slurm/nodes/actions/drain') in [(method, path) for method, path, _ in trixd.calls]


# ── Slurm ────────────────────────────────────────────────────────────────

def test_node_states_come_from_trixd_as_the_page_reads_them(here, trixd):
    trixd(fabric())
    payload = answered(here.get('/slurm_info'))
    assert payload == {'status': True, 'response': [
        {'name': 'node001', 'state': 'idle'},
        {'name': 'node002', 'state': 'drain', 'reason': 'IB Analyzer drained node'},
        {'name': 'node003', 'state': 'down'}]}
    assert [(method, path) for method, path, _ in trixd.calls] == [('GET', 'slurm/nodes/state')]


def test_a_drain_and_a_resume_post_the_documented_bodies_to_trixd(here, trixd):
    trixd(fabric())
    drained = answered(here.post('/slurm_action/drain', json=['node001']))
    resumed = answered(here.post('/slurm_action/resume', json=['node002']))
    assert (drained['status'], resumed['status']) == (True, True)
    posts = [(path, body) for method, path, body in trixd.calls if method == 'POST']
    assert posts == [('slurm/nodes/actions/drain', {'names': ['node001'], 'reason': 'IB Analyzer drained node'}),
                     ('slurm/nodes/actions/resume', {'names': ['node002']})]


def test_several_nodes_are_sent_to_trixd_as_the_list_the_page_sent(here, trixd):
    trixd(fabric())
    assert answered(here.post('/slurm_action/drain', json=['node001', 'node002']))['status'] is True
    assert ('POST', 'slurm/nodes/actions/drain', {'names': ['node001', 'node002'],
                                                   'reason': 'IB Analyzer drained node'}) in trixd.calls


@pytest.mark.parametrize('status', [400, 401, 403, 409, 502, 503])
def test_a_drain_trixd_refuses_is_shown_with_its_words_and_never_run_with_sudo(here, trixd, status):
    said = 'drain is not permitted: that needs operator; you hold reader'
    trixd(lambda method, path: fabric()(method, path) if method == 'GET' else Answer(status, {'message': said}))
    payload = answered(here.post('/slurm_action/drain', json=['node001']))
    assert payload['status'] is False and said in payload['data']


# ── power ────────────────────────────────────────────────────────────────

def test_power_goes_through_trixds_forward_to_luna(here, trixd):
    trixd(lambda method, path: Answer(200, {'control': {'power': 'on'}}))
    payload = answered(here.get('/perform/power/status/node001'))
    assert payload['status'] == 'success' and 'on' in payload['message']
    assert [(method, path) for method, path, _ in trixd.calls] == [('GET', 'luna/control/action/power/node001/_status')]


def test_power_trixd_refuses_is_shown_with_its_words(here, trixd):
    trixd(lambda method, path: Answer(403, {'message': 'Luna refuses admin x on node001'}))
    payload = answered(here.get('/perform/power/off/node001'))
    assert payload['status'] == 'warning' and 'Luna refuses admin x on node001' in payload['message']


def test_drain_resume_power_and_node_states_wait_their_own_limit_not_the_fabrics(here, trixd, settings):
    # the precondition: with equal limits this test could not tell the two apart
    assert settings['TRIXD_ACTION_TIMEOUT'] != settings['TRIXD_FABRIC_TIMEOUT']
    trixd(fabric())
    answered(here.get('/slurm_info'))
    answered(here.post('/slurm_action/drain', json=['node001']))
    answered(here.post('/slurm_action/resume', json=['node002']))
    answered(here.get('/perform/power/status/node001'))
    assert len(trixd.timeouts) == 6
    assert set(trixd.timeouts) == {settings['TRIXD_ACTION_TIMEOUT']}


# A drain, a resume or a power action whose sign-in trixd refuses, or that trixd does not
# answer: the page shows only an answer it can read, so the reason comes in that shape.
REFUSALS = {
    'refused': (trixd_client.Refused('trixd refuses the account admin'), 'trixd refuses the account admin'),
    'nobody': (trixd_client.NotLoggedIn('You are not logged in to trixd'), 'You are not logged in to trixd'),
    'unanswered': (requests.exceptions.ConnectionError(
        "Failed to establish a new connection: <urllib3.connection.HTTPConnection object>"),
        'trixd did not answer: Failed to establish a new connection: &lt;urllib3.connection.HTTPConnection object&gt;'),
}


@pytest.fixture(params=sorted(REFUSALS))
def refusal(request, source, trixd, monkeypatch):
    """trixd refusing the sign-in, nobody to sign in as, or trixd not answering the call;
    answers the reason in the words the page must show."""
    raised, words = REFUSALS[request.param]
    if request.param == 'unanswered':
        trixd(lambda method, path: raised)
        return words
    if request.param == 'nobody':
        source['source'] = trixd_client.LOGIN

    def token(self, fresh=False):
        raise raised
    monkeypatch.setattr(trixd_client.Trixd, 'token', token)
    trixd(lambda method, path: pytest.fail(f'trixd was called without a token: {method} {path}'))
    return words


@pytest.mark.parametrize('action', ['drain', 'resume'])
def test_a_refused_or_unanswered_drain_or_resume_is_shown_as_a_failure(here, refusal, action):
    payload = answered(here.post(f'/slurm_action/{action}', json=['node001']))
    assert payload['status'] is False
    assert refusal in payload['data'] and 'Tried: trixd address' in payload['data']


def test_a_refused_or_unanswered_power_action_is_shown_as_a_failure(here, refusal):
    payload = answered(here.get('/perform/power/off/node001'))
    assert payload['status'] == 'danger'
    assert refusal in payload['message'] and 'Tried: trixd address' in payload['message']


# ── sign-in, reach and the fallback ──────────────────────────────────────

def test_with_trixd_here_and_nobody_signed_in_the_page_gets_trixds_prompt(here, source, trixd):
    trixd(fabric())
    source['source'] = trixd_client.LOGIN
    answer = here.get('/graph')
    assert answer.status_code == 401 and 'You are not logged in to trixd' in answer.get_json()['message']
    page = here.get('/', headers={'Accept': 'text/html'})
    assert page.status_code == 401 and 'name="password"' in page.get_data(as_text=True)
    assert trixd.calls == []


def test_reach_is_asked_once_for_a_request_however_many_calls_it_makes(here, app_module, trixd, monkeypatch):
    asked = []
    monkeypatch.setattr(app_module, 'trixd_answers', lambda: asked.append(1) or True, raising=False)
    trixd(fabric())
    here.post('/slurm_action/drain', json=['node001'])
    assert len(trixd.calls) == 2
    assert len(asked) == 1


def closed_port() -> int:
    """A loopback port nothing listens on, as with trixd stopped or not installed."""
    listener = socket.socket()
    listener.bind(('127.0.0.1', 0))
    port = listener.getsockname()[1]
    listener.close()
    return port


def test_reach_is_a_connection_to_trixds_address(app_module, source, monkeypatch):
    listener = socket.socket()
    listener.bind(('127.0.0.1', 0))
    listener.listen(1)
    port = listener.getsockname()[1]
    monkeypatch.setattr(trixd_client, 'place', lambda: {**NOWHERE, 'endpoint': f'127.0.0.1:{port}'})
    reach = REACH or (lambda: None)
    try:
        assert reach() is True
    finally:
        listener.close()
    assert reach() is False


def test_with_trixd_out_of_reach_every_route_works_as_before_trixd(client, app_module, source, trixd, monkeypatch):
    """Nobody signed in to trixd either: no trixd login is asked for."""
    source['source'] = trixd_client.LOGIN
    monkeypatch.setattr(app_module, 'trixd_answers', REACH, raising=False)
    monkeypatch.setattr(trixd_client, 'place', lambda: {**NOWHERE, 'endpoint': f'127.0.0.1:{closed_port()}'})
    trixd(lambda method, path: pytest.fail(f'trixd was called: {method} {path}'))
    ran = []

    class Today:
        def slurm_info(self):
            ran.append('scontrol show node')
            return {'status': True, 'response': [{'name': 'node001', 'state': 'idle'}]}

        def slurm_drain(self, node_list):
            ran.append(f'sudo scontrol drain {node_list}')
            return {'status': True, 'response': 'Operation done'}

    class Luna:
        def get_raw(self, uri):
            ran.append(f'luna {uri}')
            return Answer(200, {'control': {'power': 'on'}})

    monkeypatch.setattr(app_module, 'Helper', Today)
    monkeypatch.setattr(app_module, 'Rest', Luna)
    monkeypatch.setattr(app_module, 'fabric_unavailable', lambda: None)
    monkeypatch.setattr(app_module, 'get_graph_data', lambda: ran.append('ibnetdiscover') or '')
    monkeypatch.setattr(app_module, 'get_prometheus_data', lambda: ran.append('prometheus') or {})

    assert client.get('/graph').status_code == 200
    assert answered(client.get('/slurm_info'))['status'] is True
    assert answered(client.post('/slurm_action/drain', json=['node001']))['status'] is True
    assert answered(client.get('/perform/power/status/node001'))['status'] == 'success'
    assert ran == ['ibnetdiscover', 'prometheus', 'scontrol show node', 'scontrol show node',
                   'sudo scontrol drain node001', 'luna control/action/power/node001/_status']
    page = client.get('/', headers={'Accept': 'text/html'})
    assert page.status_code == 200 and 'trixd' not in page.get_data(as_text=True)
