"""
test_trixd.py — TRIX-2541

The page reaches the fabric, Slurm and Luna through trixd only. A refusal from trixd is
shown, never routed around, and where trixd does not answer the page says so.
"""

import json

import pytest
import requests

import trixd_client

NOWHERE = {'endpoint': 'localhost:7071', 'protocol': 'http', 'verify': False,
           'socket': '/run/trixd/peercred.sock', 'file': None}
BASE = 'http://localhost:7071/api/v1'

SWITCH, HCA = '0000000000000001', '0000000000000002'
# one switch and one host, as trixd's fabric plugin answers them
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
# that fabric as the page draws it
GRAPH = {
    'nodes': [{'uid': SWITCH, 'name': 'switch01', 'n_ports': '36', 'type': 'S'},
              {'uid': HCA, 'name': 'node001 HCA-1', 'n_ports': '1', 'type': 'H'}],
    'links': [{'source_uid': HCA, 'source_port_id': '1', 'target_uid': SWITCH, 'target_port_id': '1', 'type': 'HS',
               'errors': [['warning', f'switch01 {HCA}', 'symbol_error_total', '14'],
                          ['danger', f'switch01 {HCA}', 'delta_1h_symbol_error_total', '3']]}],
}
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


@pytest.fixture
def source(monkeypatch):
    """trixd within reach and the person signed in through peercred, unless a test says otherwise."""
    chosen = {'source': trixd_client.PEERCRED}
    monkeypatch.setattr(trixd_client, 'place', lambda: dict(NOWHERE))
    monkeypatch.setattr(trixd_client, 'choose', lambda where, peercred=True: chosen['source'])
    monkeypatch.setattr(trixd_client.Trixd, 'token', lambda self, fresh=False: 'a token')
    return chosen


@pytest.fixture
def here(client, source):
    """The page, with the person signed in to trixd."""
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
        return Answer(200, {'fabric/topology': topology, 'fabric/ports?counted=true': ports,
                            'slurm/nodes/state': states}.get(path, {'names': ['node001']}))
    return answers


# ── topology and counters ────────────────────────────────────────────────

def test_the_graph_is_trixds_fabric_as_the_page_draws_it(here, trixd, settings):
    trixd(fabric())
    answer = here.get('/graph')
    # only the ports with a counter: the page draws nothing else of them
    assert [(method, path) for method, path, _ in trixd.calls] == [('GET', 'fabric/topology'),
                                                                   ('GET', 'fabric/ports?counted=true')]
    payload = answered(answer)
    assert {'nodes': payload['nodes'], 'links': payload['links']} == GRAPH
    assert 'notice' not in payload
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
def test_a_fabric_refusal_is_shown_with_trixds_words(here, trixd, status):
    said = 'ibnetdiscover exited 255; the reason is in the journal'
    trixd(lambda method, path: Answer(status, {'message': said}))
    answer = here.get('/graph')
    assert (answer.status_code, answer.get_json()) == (status, {'message': said})


def test_a_trixd_without_the_fabric_plugin_gives_an_empty_fabric_and_says_so(here, trixd, caplog):
    trixd(lambda method, path: Answer(404, {'detail': 'Not Found'}))
    with caplog.at_level('WARNING'):
        payload = answered(here.get('/graph'))
    assert (payload['nodes'], payload['links']) == ([], [])
    assert payload['notice'] == {'level': 'warning', 'message': (
        'trixd on this controller has no fabric plugin, so the InfiniBand fabric cannot be shown.')}
    assert [path for _, path, _ in trixd.calls] == ['fabric/topology']
    assert [record.levelname for record in caplog.records] == ['WARNING']


def test_where_trixd_does_not_answer_the_page_says_so_and_does_nothing_itself(here, trixd):
    trixd(lambda method, path: requests.exceptions.ConnectionError('Connection refused'))
    for route in ('/graph', '/slurm_info'):
        answer = here.get(route)
        assert answer.status_code == 503, route
        assert 'trixd did not answer: Connection refused' in answer.get_json()['message'], route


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
def test_a_drain_trixd_refuses_is_shown_with_its_words(here, trixd, status):
    said = 'drain is not permitted: that needs operator; you hold <none>'
    trixd(lambda method, path: fabric()(method, path) if method == 'GET' else Answer(status, {'message': said}))
    payload = answered(here.post('/slurm_action/drain', json=['node001']))
    # the page renders the answer as HTML
    assert payload['status'] is False and 'you hold &lt;none&gt;' in payload['data'], payload


STATES_REFUSED = 'reading node states needs reader; you hold <none>'


def states_refused(method, path):
    if path == 'slurm/nodes/state':
        return Answer(403, {'message': STATES_REFUSED})
    return fabric()(method, path)


def test_node_states_trixd_refuses_reach_the_page_as_text(here, trixd):
    trixd(states_refused)
    payload = answered(here.get('/slurm_info'))
    assert payload == {'status': False, 'response': 'reading node states needs reader; you hold &lt;none&gt;'}


@pytest.mark.parametrize('action', ['drain', 'resume'])
def test_one_node_whose_states_trixd_refuses_shows_trixds_reason(here, trixd, action):
    trixd(states_refused)
    payload = answered(here.post(f'/slurm_action/{action}', json=['node001']))
    assert payload == {'status': False, 'data': 'reading node states needs reader; you hold &lt;none&gt;'}
    assert [method for method, _, _ in trixd.calls] == ['GET']


# a switch's hosts: Slurm nodes, controllers Slurm does not know, a node drained by someone else
SWITCH_HOSTS = ['node001', 'controller1', 'node002', 'node003', 'node004', 'controller2']
DRAINED_ELSEWHERE = STATES + [{'name': 'node004', 'state': ['IDLE', 'DRAIN'], 'reason': 'disk replaced'}]


@pytest.mark.parametrize('action', ['drain', 'resume'])
def test_all_nodes_of_a_switch_sends_only_slurm_nodes_and_names_the_rest(here, trixd, action):
    trixd(fabric(states=DRAINED_ELSEWHERE))
    payload = answered(here.post(f'/slurm_action/{action}', json=SWITCH_HOSTS))
    posts = [(path, body['names']) for method, path, body in trixd.calls if method == 'POST']
    assert posts == [(f'slurm/nodes/actions/{action}', ['node001', 'node002', 'node003'])]
    assert payload['status'] is True
    assert payload['data'].startswith('Node node[001-003] has been ')
    assert 'not Slurm nodes: controller1, controller2.' in payload['data']
    assert 'drained for another reason: node004.' in payload['data']


def test_all_nodes_of_a_switch_without_a_slurm_node_sends_nothing(here, trixd):
    trixd(fabric(states=DRAINED_ELSEWHERE))
    payload = answered(here.post('/slurm_action/drain', json=['controller1', 'node004']))
    assert payload == {'status': False, 'data': 'No node to DRAIN. Not sent, as they are not Slurm nodes: '
                                                'controller1. Not sent, as they are drained for another reason: node004.'}
    assert [method for method, _, _ in trixd.calls] == ['GET']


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


# ── sign-in ──────────────────────────────────────────────────────────────

def test_nobody_signed_in_gets_trixds_prompt(here, source, trixd):
    trixd(fabric())
    source['source'] = trixd_client.LOGIN
    answer = here.get('/graph')
    assert answer.status_code == 401 and 'You are not logged in to trixd' in answer.get_json()['message']
    page = here.get('/', headers={'Accept': 'text/html'})
    assert page.status_code == 401 and 'name="password"' in page.get_data(as_text=True)
    assert trixd.calls == []
