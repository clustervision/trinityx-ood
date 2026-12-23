"""
test_luna_credentials.py — TRIX-2393

Which Luna account a Luna tile signs in with, against a Luna on a port of the test's own:
the order of the accounts, the renewal of a person's own login, the one sign-in and resend
when Luna answers 401, and the tile's own luna access login. Every tile is asked through
its own routes and its own rest.py, so a tile wired differently fails here.
"""

import json
import os
import socket
import threading
import time
from http.server import BaseHTTPRequestHandler, HTTPServer

import jwt
import pytest

from conftest import LUNA_TILES, load

pytest.importorskip('flask_cors')

HTML = {'Accept': 'text/html'}
JSON = {'Accept': 'application/json'}
KEY = 'a key only the Luna of this test signs with'
SEQUENCE = [('GET', '/config/node'), ('POST', '/token'), ('GET', '/config/node')]


def signed(name: str, seconds: int) -> str:
    return jwt.encode({'id': 1, 'user': name, 'exp': int(time.time()) + seconds}, KEY, 'HS256')


class Luna(BaseHTTPRequestHandler):
    """Luna as far as a sign-in goes: it takes the password right, renews, and lists its calls."""
    calls = []
    accept = set()
    renewals = True
    forbid = False

    def _say(self, status, body):
        body = json.dumps(body).encode()
        self.send_response(status)
        self.send_header('Content-Type', 'application/json')
        self.send_header('Content-Length', str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_POST(self):
        sent = json.loads(self.rfile.read(int(self.headers.get('Content-Length') or 0)) or b'{}')
        Luna.calls.append(('POST', self.path, sent))
        if 'token' in sent and not Luna.renewals:
            return self._say(401, {'message': 'This login is too old to be renewed, log in with your password'})
        if 'token' in sent or sent.get('password') == 'right':
            new = signed(sent.get('username', 'renewed'), 3600)
            Luna.accept.add(new)
            return self._say(201, {'token': new})
        return self._say(401, {'message': f"Invalid credentials for user {sent.get('username')}"})

    def do_GET(self):
        token = self.headers.get('x-access-tokens')
        Luna.calls.append(('GET', self.path, token))
        if token not in Luna.accept:
            return self._say(401, {'message': 'Token is invalid'})
        if Luna.forbid:
            return self._say(403, {'message': 'Reading nodes is not permitted'})
        return self._say(200, {'config': {'node': {}}})

    def log_message(self, *args):
        pass


class Refusing(set):
    """Luna takes no token at all, whatever it handed out."""

    def add(self, token):
        pass


@pytest.fixture(scope='module')
def luna():
    httpd = HTTPServer(('127.0.0.1', 0), Luna)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    yield f'127.0.0.1:{httpd.server_port}'
    httpd.shutdown()
    httpd.server_close()


def client_of(name: str, tmp_path, monkeypatch, luna: str, modules: tuple):
    """A tile's Flask client with a home and an OnDemand luna.ini of the test's own."""
    home = tmp_path / 'home'
    home.mkdir()
    monkeypatch.setenv('HOME', str(home))
    loaded = load(name, *modules)
    app, credentials = loaded[0], loaded[-1]
    ondemand = tmp_path / 'ondemand-luna.ini'
    for module in loaded[:-1]:
        monkeypatch.setattr(module, 'INI_FILE', str(ondemand), raising=False)
    monkeypatch.setattr(credentials, 'CLI_INI_FILE', str(tmp_path / 'no-cli.ini'))
    app.app.config['TESTING'] = True
    client = app.app.test_client()
    client.rest = loaded[1] if len(loaded) == 3 else None
    client.credentials, client.home, client.ondemand, client.luna = credentials, home, ondemand, luna
    Luna.calls, Luna.accept, Luna.renewals, Luna.forbid = [], set(), True, False
    return client


@pytest.fixture(params=[name for name in LUNA_TILES if name != 'nodeboot'])
def tile(request, tmp_path, monkeypatch, luna):
    return client_of(request.param, tmp_path, monkeypatch, luna, ('app', 'rest', 'credentials'))


@pytest.fixture
def nodeboot(tmp_path, monkeypatch, luna):
    """nodeboot has a Luna client of its own, in its app.py."""
    return client_of('nodeboot', tmp_path, monkeypatch, luna, ('app', 'credentials'))


def ondemand_ini(tile, password: str = 'right', endpoint: str = None) -> None:
    tile.ondemand.write_text(f'[API]\nUSERNAME = ood\nPASSWORD = {password}\nPROTOCOL = http\n'
                             f'ENDPOINT = {endpoint or tile.luna}\nVERIFY_CERTIFICATE = no\n', encoding='utf-8')


def person_ini(tile, token: str = None) -> None:
    folder = tile.home / '.luna'
    folder.mkdir(exist_ok=True)
    (folder / 'luna.ini').write_text('[API]\nUSERNAME = alice\nPROTOCOL = http\n'
                                     f'ENDPOINT = {tile.luna}\nVERIFY_CERTIFICATE = no\n', encoding='utf-8')
    if token:
        (folder / 'token').write_text(token, encoding='utf-8')


def cache(tile, token: str) -> None:
    tile.credentials.hold(token)


def ask(tile) -> None:
    """One call to Luna through the tile's own rest.py; what Luna was asked is in Luna.calls."""
    rest = tile.rest.Rest()
    if hasattr(rest, 'get_raw'):
        rest.get_raw('config/node')
    else:
        rest.get_data('node')


def mode(path) -> str:
    return oct(path.stat().st_mode & 0o777)


# ── the order of the accounts ───────────────────────────────────────────

def test_with_nothing_readable_the_page_is_the_login_form(tile):
    answer = tile.get('/', headers=HTML)
    assert answer.status_code == 401 and 'name="password"' in answer.get_data(as_text=True)
    assert Luna.calls == []


def test_the_ondemand_account_alone_is_used_and_named_on_the_page(tile):
    ondemand_ini(tile)
    answer = tile.get('/', headers=HTML)
    assert answer.status_code == 200
    page = answer.get_data(as_text=True)
    assert 'the OnDemand Luna account' in page
    # never laid over the page's tables: on the footer's row only where the three texts fit
    assert 'position:fixed' not in page
    narrow, wide = page.partition('<style>.tx-account')[2].partition('@media (min-width:1200px)')[::2]
    assert 'margin-top:-' in wide and 'margin' not in narrow
    assert Luna.calls[0] == ('POST', '/token', {'username': 'ood', 'password': 'right'})
    # its token stays in the tile's memory: no file is written for the OnDemand account
    assert os.listdir(tile.home) == []


@pytest.mark.parametrize('name', [name for name in LUNA_TILES if name != 'nodeboot'])
def test_a_home_folder_that_is_not_there_is_said_on_the_page(name, tmp_path, monkeypatch):
    monkeypatch.setenv('HOME', str(tmp_path / 'no-home'))
    app, = load(name, 'app')
    app.app.config['TESTING'] = True
    page = app.app.test_client().get('/', headers=HTML).get_data(as_text=True)
    assert 'does not exist or lacks read/write permissions' in page


def test_the_persons_own_login_comes_before_the_ondemand_account(tile):
    ondemand_ini(tile)
    person_ini(tile, signed('alice', 3600))
    answer = tile.get('/', headers=HTML)
    assert answer.status_code == 200
    assert 'your own Luna login' in answer.get_data(as_text=True)
    assert [call for call in Luna.calls if call[0] == 'POST'] == []


def test_an_own_login_without_a_token_does_not_fall_through_to_the_ondemand_account(tile):
    ondemand_ini(tile)
    person_ini(tile)
    answer = tile.get('/', headers=HTML)
    assert answer.status_code == 401 and 'name="password"' in answer.get_data(as_text=True)
    assert Luna.calls == []


# ── a person's own login is renewed, not asked for again ────────────────

def test_an_expired_own_token_is_renewed_with_the_token_held(tile):
    old = signed('alice', -60)
    person_ini(tile, old)
    assert tile.get('/', headers=HTML).status_code == 200
    assert Luna.calls[0] == ('POST', '/token', {'token': old})
    kept = tile.home / '.luna' / 'token'
    assert kept.read_text() in Luna.accept and mode(kept) == '0o600'


def test_an_own_login_too_old_to_renew_shows_lunas_reason_and_the_form(tile):
    person_ini(tile, signed('alice', -60))
    Luna.renewals = False
    answer = tile.get('/', headers=HTML)
    page = answer.get_data(as_text=True)
    assert answer.status_code == 401
    assert 'too old to be renewed' in page and 'name="password"' in page
    assert len(Luna.calls) == 1


# ── Luna answers 401 on a call: one sign-in, one resend ─────────────────

def test_a_401_on_a_call_signs_the_ondemand_account_in_once_and_resends(tile):
    ondemand_ini(tile)
    stale = signed('ood', 1800)
    cache(tile, stale)
    ask(tile)
    assert [call[:2] for call in Luna.calls] == SEQUENCE
    assert Luna.calls[0][2] == stale and Luna.calls[2][2] != stale


def test_a_401_on_a_call_renews_an_own_login_once_and_resends(tile):
    stale = signed('alice', 1800)
    person_ini(tile, stale)
    ask(tile)
    assert [call[:2] for call in Luna.calls] == SEQUENCE
    assert Luna.calls[1][2] == {'token': stale}


def test_a_token_luna_refuses_again_is_not_sent_a_third_time(tile):
    ondemand_ini(tile)
    cache(tile, signed('ood', 3600))
    Luna.accept = Refusing()
    ask(tile)
    assert [call[:2] for call in Luna.calls] == SEQUENCE


def test_a_401_whose_sign_in_luna_refuses_is_lunas_message(tile):
    ondemand_ini(tile, password='wrong')
    cache(tile, signed('ood', 3600))
    with pytest.raises(tile.credentials.Refused) as refusal:
        ask(tile)
    assert 'Invalid credentials for user ood' in str(refusal.value)


# ── the tile's own luna access login ────────────────────────────────────

def test_a_login_writes_the_persons_own_files_without_the_password(tile):
    ondemand_ini(tile, password='wrong')
    answer = tile.post('/login', data={'username': 'alice', 'password': 'right'}, headers=HTML)
    assert answer.status_code == 302
    folder = tile.home / '.luna'
    ini = (folder / 'luna.ini').read_text()
    assert 'alice' in ini and tile.luna in ini
    assert 'right' not in ini and 'password' not in ini.lower()
    assert (mode(folder), mode(folder / 'luna.ini'), mode(folder / 'token')) == ('0o700', '0o600', '0o600')
    assert (folder / 'token').read_text() in Luna.accept
    page = tile.get('/', headers=HTML)
    assert page.status_code == 200 and 'your own Luna login' in page.get_data(as_text=True)


def test_a_login_luna_refuses_leaves_the_files_as_they_were(tile):
    ondemand_ini(tile)
    person_ini(tile, signed('alice', -60))
    before = (tile.home / '.luna' / 'luna.ini').read_text()
    answer = tile.post('/login', data={'username': 'mallory', 'password': 'nope'}, headers=HTML)
    page = answer.get_data(as_text=True)
    assert answer.status_code == 401
    assert 'Invalid credentials for user mallory' in page and 'name="password"' in page
    assert (tile.home / '.luna' / 'luna.ini').read_text() == before


def test_a_login_that_cannot_be_kept_shows_the_reason_never_a_500(tile):
    ondemand_ini(tile, password='wrong')
    # a file where the person's own Luna folder should be made
    (tile.home / '.luna').write_text('', encoding='utf-8')
    tile.application.config['PROPAGATE_EXCEPTIONS'] = False
    answer = tile.post('/login', data={'username': 'alice', 'password': 'right'}, headers=HTML)
    assert answer.status_code == 401
    assert 'cannot be written' in answer.get_data(as_text=True)


def test_a_typed_address_that_does_not_answer_is_a_reason_and_writes_nothing(tile):
    # no luna.ini names Luna, so the typed host:port is asked over https, as the luna
    # command line asks it; the Luna of this test speaks http
    answer = tile.post('/login', data={'username': 'alice', 'password': 'right', 'endpoint': tile.luna},
                       headers=HTML)
    page = answer.get_data(as_text=True)
    assert answer.status_code == 502
    assert 'Luna did not answer at https://' in page and 'name="password"' in page
    assert not (tile.home / '.luna' / 'luna.ini').exists()


# ── nodeboot ────────────────────────────────────────────────────────────

def closed_port() -> str:
    """An address on this machine where nothing listens."""
    listener = socket.socket()
    listener.bind(('127.0.0.1', 0))
    closed = f'127.0.0.1:{listener.getsockname()[1]}'
    listener.close()
    return closed


def test_a_renewal_luna_does_not_answer_is_a_502_and_not_a_refusal(tile):
    tile.luna = closed_port()
    person_ini(tile, signed('alice', -60))
    answer = tile.get('/', headers=JSON)
    assert 'Luna did not answer at http://' in answer.get_json()['message']
    assert answer.status_code == 502


def test_nodeboot_shows_the_reason_when_luna_does_not_answer(nodeboot):
    closed = closed_port()
    ondemand_ini(nodeboot, endpoint=closed)
    # an error the tile does not catch shows as the HTTP 500 a person would get
    nodeboot.application.config['PROPAGATE_EXCEPTIONS'] = False
    for wanted in (HTML, JSON):
        answer = nodeboot.get('/', headers=wanted)
        assert answer.status_code == 502
        assert f'Luna did not answer at http://{closed}/token' in answer.get_data(as_text=True)


def test_nodeboot_renews_an_expired_own_token_before_it_is_sent(nodeboot):
    old = signed('alice', -60)
    person_ini(nodeboot, old)
    assert nodeboot.get('/', headers=HTML).status_code == 200
    assert Luna.calls == [('POST', '/token', {'token': old})]
    assert (nodeboot.home / '.luna' / 'token').read_text() in Luna.accept


def test_nodeboot_shows_the_form_for_an_own_login_too_old_to_renew(nodeboot):
    person_ini(nodeboot, signed('alice', -60))
    Luna.renewals = False
    answer = nodeboot.get('/', headers=HTML)
    page = answer.get_data(as_text=True)
    assert answer.status_code == 401
    assert 'too old to be renewed' in page and 'name="password"' in page
    assert len(Luna.calls) == 1


def test_nodeboot_sends_a_token_that_has_not_run_out_as_it_is(nodeboot):
    ondemand_ini(nodeboot)
    held = signed('ood', 1800)
    Luna.accept.add(held)
    cache(nodeboot, held)
    assert nodeboot.get('/', headers=HTML).status_code == 200
    assert Luna.calls == []


def test_nodeboot_signs_in_once_and_resends_when_luna_answers_401(nodeboot):
    ondemand_ini(nodeboot)
    cache(nodeboot, signed('ood', 1800))
    assert nodeboot.get('/api/status', headers=JSON).status_code == 200
    assert [call[:2] for call in Luna.calls][:3] == SEQUENCE


def test_nodeboot_does_not_sign_in_again_when_luna_answers_403(nodeboot):
    ondemand_ini(nodeboot)
    held = signed('ood', 1800)
    Luna.accept.add(held)
    Luna.forbid = True
    cache(nodeboot, held)
    answer = nodeboot.get('/api/status', headers=JSON)
    assert answer.status_code == 200 and '403' in answer.get_json()['error']
    assert [call for call in Luna.calls if call[0] == 'POST'] == []
