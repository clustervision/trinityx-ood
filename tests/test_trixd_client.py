"""
test_trixd_client.py — TRIX-2393

Whose account a trixd tile signs in to trixd with, and how a refused token is handled. The
trixd tiles carry the same copy of trixd_client.py, so one copy is tested here;
test_copies.py fails when the copies differ.
"""

import base64
import json
import os
import stat
import threading
import time
import types
from http.server import BaseHTTPRequestHandler, HTTPServer

import pytest

pytest.importorskip('flask')

import requests

from conftest import TRIXD_TILES, load

trixd_client, = load(TRIXD_TILES[0], 'trixd_client')


def a_token(seconds: int) -> str:
    """A token shaped as trixd's, its expiry the given seconds from now."""
    claims = base64.urlsafe_b64encode(json.dumps({'exp': time.time() + seconds}).encode()).decode().rstrip('=')
    return f'header.{claims}.signature'


@pytest.fixture
def files(tmp_path, monkeypatch):
    """The person's trixd folder and the OnDemand ini, in a folder of the test's own."""
    person = tmp_path / 'home' / '.trixd'
    monkeypatch.setattr(trixd_client, 'TRIXD_DIR', str(person))
    monkeypatch.setattr(trixd_client, 'TRIXD_PERSON_INI', str(person / 'trixd.ini'))
    monkeypatch.setattr(trixd_client, 'TRIXD_CONFIG_INI', str(tmp_path / 'ondemand' / 'trixd.ini'))
    monkeypatch.setattr(trixd_client, '_listening', lambda path: False)
    return {'person': person / 'trixd.ini', 'config': tmp_path / 'ondemand' / 'trixd.ini', 'dir': person}


def write_ini(path, endpoint, **more):
    path.parent.mkdir(parents=True, exist_ok=True)
    lines = ['[API]', f'ENDPOINT = {endpoint}'] + [f'{key.upper()} = {value}' for key, value in more.items()]
    path.write_text('\n'.join(lines) + '\n', encoding='utf-8')


# ── which account ───────────────────────────────────────────────────────

def test_with_nothing_readable_it_is_a_login_at_trixds_default_address(files):
    where = trixd_client.place()
    assert (where['protocol'], where['endpoint'], where['file']) == ('http', 'localhost:7071', None)
    assert trixd_client.choose(where) == trixd_client.LOGIN


def test_the_ondemand_ini_is_used_when_the_person_has_none(files):
    write_ini(files['config'], 'controller:7071', protocol='https', verify_certificate='yes')
    where = trixd_client.place()
    assert (where['protocol'], where['endpoint'], where['verify']) == ('https', 'controller:7071', True)
    assert trixd_client.choose(where) == trixd_client.CONFIG


def test_the_persons_own_login_comes_before_the_ondemand_ini(files):
    write_ini(files['config'], 'controller:7071')
    write_ini(files['person'], 'elsewhere:7071', protocol='http')
    where = trixd_client.place()
    assert (where['endpoint'], where['file']) == ('elsewhere:7071', str(files['person']))
    assert trixd_client.choose(where) == trixd_client.PERSON


def test_the_peercred_socket_comes_first(files, monkeypatch):
    write_ini(files['person'], 'elsewhere:7071', socket='/run/elsewhere.sock')
    listened = []
    monkeypatch.setattr(trixd_client, '_listening', lambda path: listened.append(path) or True)
    assert trixd_client.choose(trixd_client.place()) == trixd_client.PEERCRED
    assert listened == ['/run/elsewhere.sock']


@pytest.mark.parametrize('readable', [(), ('config',), ('person',), ('person', 'config')])
def test_peercred_comes_before_every_ini_and_before_the_prompt(files, monkeypatch, readable):
    for which in readable:
        write_ini(files[which], 'controller:7070')
    monkeypatch.setattr(trixd_client, '_listening', lambda path: True)
    assert trixd_client.choose(trixd_client.place()) == trixd_client.PEERCRED


def test_peercred_needs_no_ini_and_no_password(files, monkeypatch):
    # a person who can read no trixd ini: the token comes from the socket on this controller
    asked = []
    monkeypatch.setattr(trixd_client, '_listening', lambda path: True)
    monkeypatch.setattr(trixd_client, '_peercred', lambda path: asked.append(path) or a_token(600))
    monkeypatch.setattr(trixd_client, 'sign_in', lambda *sent: pytest.fail('a password sign-in was tried'))
    tile = trixd_client.Trixd()
    assert tile.source == trixd_client.PEERCRED
    assert tile.token().count('.') == 2
    assert asked == ['/run/trixd/peercred.sock']
    assert tile.base == 'http://localhost:7071/api/v1'


def test_an_ini_without_an_address_is_not_one(files):
    files['person'].parent.mkdir(parents=True)
    files['person'].write_text('[API]\nUSERNAME = carol\n', encoding='utf-8')
    assert trixd_client.choose(trixd_client.place()) == trixd_client.LOGIN


def test_each_account_has_its_own_token_cache(files):
    caches = {trixd_client.token_file(source) for source in
              (trixd_client.PEERCRED, trixd_client.PERSON, trixd_client.CONFIG)}
    assert len(caches) == 3


# ── tokens ──────────────────────────────────────────────────────────────

def test_a_cached_token_is_used_until_its_expiry(files):
    os.makedirs(files['dir'])
    cache = trixd_client.token_file(trixd_client.PERSON)
    write_ini(files['person'], 'localhost:7071')
    token = a_token(600)
    with open(cache, 'w', encoding='utf-8') as handle:
        handle.write(token)
    assert trixd_client.Trixd().token() == token
    with open(cache, 'w', encoding='utf-8') as handle:
        handle.write(a_token(-60))
    with pytest.raises(trixd_client.Refused, match='Your trixd login has expired; log in again'):
        trixd_client.Trixd().token()


def test_without_any_account_the_reason_names_what_was_looked_for(files):
    with pytest.raises(trixd_client.Refused) as raised:
        trixd_client.Trixd().token()
    assert str(raised.value) == ('You are not logged in to trixd: no peercred socket at '
                                 '/run/trixd/peercred.sock and no trixd ini is readable')


def test_a_cached_login_trixd_no_longer_takes_is_dropped(files):
    os.makedirs(files['dir'])
    write_ini(files['person'], 'localhost:7071')
    cache = trixd_client.token_file(trixd_client.PERSON)
    with open(cache, 'w', encoding='utf-8') as handle:
        handle.write(a_token(600))
    with pytest.raises(trixd_client.Refused, match='trixd no longer takes your login; log in again'):
        trixd_client.Trixd().token(fresh=True)
    assert not os.path.exists(cache)
    with pytest.raises(trixd_client.Refused, match='Your trixd login has expired; log in again'):
        trixd_client.Trixd().token()


def test_after_a_dropped_token_the_order_starts_again_at_peercred(files, monkeypatch):
    os.makedirs(files['dir'])
    write_ini(files['person'], 'localhost:7071')
    cache = trixd_client.token_file(trixd_client.PERSON)
    with open(cache, 'w', encoding='utf-8') as handle:
        handle.write(a_token(600))
    tile = trixd_client.Trixd()
    assert tile.source == trixd_client.PERSON
    from_the_socket = a_token(900)
    monkeypatch.setattr(trixd_client, '_listening', lambda path: True)
    monkeypatch.setattr(trixd_client, '_peercred', lambda path: from_the_socket)
    assert tile.token(fresh=True) == from_the_socket
    assert tile.source == trixd_client.PEERCRED
    assert not os.path.exists(cache)


def test_a_cached_peercred_token_trixd_no_longer_takes_is_replaced_from_the_socket(files, monkeypatch):
    os.makedirs(files['dir'])
    cache = trixd_client.token_file(trixd_client.PEERCRED)
    assert os.path.basename(cache) == 'token.peercred'
    cached, from_the_socket = a_token(600), a_token(900)
    with open(cache, 'w', encoding='utf-8') as handle:
        handle.write(cached)
    monkeypatch.setattr(trixd_client, '_listening', lambda path: True)
    monkeypatch.setattr(trixd_client, '_peercred', lambda path: from_the_socket)
    tile = trixd_client.Trixd()
    assert tile.token() == cached
    assert tile.token(fresh=True) == from_the_socket
    with open(cache, encoding='utf-8') as handle:
        assert handle.read() == from_the_socket


def test_the_ondemand_accounts_token_never_goes_into_the_persons_own_cache(files, monkeypatch):
    write_ini(files['config'], 'controller:7070', username='trixd', password='a long passphrase')
    token = a_token(600)
    monkeypatch.setattr(trixd_client, 'sign_in', lambda base, verify, username, password: token)
    tile = trixd_client.Trixd()
    assert (tile.source, tile.token()) == (trixd_client.CONFIG, token)
    assert os.path.exists(trixd_client.token_file(trixd_client.CONFIG))
    assert not os.path.exists(trixd_client.token_file(trixd_client.PERSON))


def test_a_login_keeps_the_address_and_the_name_and_never_the_password(files, monkeypatch):
    signed = []
    monkeypatch.setattr(trixd_client, 'sign_in', lambda base, verify, username, password:
                        signed.append((base, username)) or a_token(600))
    trixd_client.login('carol', 'a long passphrase', trixd_client._typed('controller:7071'))
    assert signed == [('https://controller:7071/api/v1', 'carol')]
    ini = files['person'].read_text(encoding='utf-8')
    assert 'a long passphrase' not in ini
    assert 'username = carol' in ini and 'endpoint = controller:7071' in ini
    if os.name == 'posix':
        assert stat.S_IMODE(os.stat(files['person']).st_mode) == 0o600
        assert stat.S_IMODE(os.stat(trixd_client.token_file(trixd_client.PERSON)).st_mode) == 0o600


def test_a_refused_login_leaves_the_files_as_they_were(files, monkeypatch):
    write_ini(files['person'], 'elsewhere:7071', username='carol')
    before = files['person'].read_text(encoding='utf-8')

    def refuse(base, verify, username, password):
        raise trixd_client.Refused('Invalid credentials')
    monkeypatch.setattr(trixd_client, 'sign_in', refuse)
    with pytest.raises(trixd_client.Refused, match='Invalid credentials'):
        trixd_client.login('carol', 'wrong', trixd_client._typed(''))
    assert files['person'].read_text(encoding='utf-8') == before
    assert not os.path.exists(trixd_client.token_file(trixd_client.PERSON))


def test_an_address_typed_at_the_prompt(files):
    assert trixd_client._typed('')['endpoint'] == 'localhost:7071'
    assert trixd_client._typed('')['protocol'] == 'http'
    assert 'origin' not in trixd_client._typed('')
    assert trixd_client.tried(trixd_client._typed('ctl:7070')).startswith(
        'trixd address https://ctl:7070 (as typed at the prompt), ')
    assert (trixd_client._typed('ctl:7071')['protocol'], trixd_client._typed('ctl:7071')['endpoint']) == ('https', 'ctl:7071')
    assert (trixd_client._typed('http://ctl:7071/')['protocol'], trixd_client._typed('http://ctl:7071/')['endpoint']) == ('http', 'ctl:7071')


# ── trixd busy, or not answering ────────────────────────────────────────

@pytest.fixture
def socket_says(monkeypatch):
    """The peercred socket, answering what the test says."""
    def say(status, body):
        answer = types.SimpleNamespace(status=status, read=lambda: json.dumps(body).encode())
        connection = types.SimpleNamespace(request=lambda method, url: None,
                                           getresponse=lambda: answer, close=lambda: None)
        monkeypatch.setattr(trixd_client, '_SocketConnection', lambda path: connection)
    return say


def test_a_token_from_the_socket(socket_says):
    socket_says(201, {'token': 'a token'})
    assert trixd_client._peercred('/run/trixd/peercred.sock') == 'a token'


def test_an_account_the_socket_refuses_is_a_refusal_with_trixds_message(socket_says):
    socket_says(401, {'message': 'this account may not sign in to trixd'})
    with pytest.raises(trixd_client.Refused, match='this account may not sign in to trixd') as raised:
        trixd_client._peercred('/run/trixd/peercred.sock')
    assert not isinstance(raised.value, trixd_client.Unanswered)


@pytest.mark.parametrize('said', ['trixd is busy signing others in; try again',
                                  'trixd cannot sign anybody in through this socket now'])
def test_a_socket_that_cannot_sign_anybody_in_now_is_busy_and_not_a_refusal(socket_says, said):
    socket_says(503, {'message': said})
    with pytest.raises(trixd_client.Busy) as raised:
        trixd_client._peercred('/run/trixd/peercred.sock')
    assert str(raised.value) == f'{said} (peercred socket /run/trixd/peercred.sock); your account was not refused'


def test_a_call_trixd_does_not_answer_names_the_address_and_the_socket_tried(files, monkeypatch):
    monkeypatch.setattr(trixd_client, '_listening', lambda path: True)
    monkeypatch.setattr(trixd_client, '_peercred', lambda path: a_token(600))
    tile = trixd_client.Trixd()

    def unreachable(*sent, **more):
        raise requests.exceptions.ConnectionError('connection refused')
    monkeypatch.setattr(tile.session, 'request', unreachable)
    with pytest.raises(trixd_client.Unanswered) as raised:
        tile.call('GET', 'identity/users')
    assert trixd_client.reason(raised.value) == (
        'trixd did not answer: connection refused. Tried: trixd address http://localhost:7071 '
        '(the default, as no trixd ini is readable), peercred socket /run/trixd/peercred.sock')
    assert not isinstance(raised.value, trixd_client.Busy)


def test_a_failure_at_the_socket_or_the_sign_in_names_both_the_address_and_the_socket(files):
    for refusal in (trixd_client.Unanswered('trixd did not answer on /run/trixd/peercred.sock: timed out'),
                    trixd_client.Refused('trixd answered 500 at http://localhost:7071/api/v1')):
        assert trixd_client.reason(refusal).endswith(
            '. Tried: trixd address http://localhost:7071 (the default, as no trixd ini is readable), '
            'peercred socket /run/trixd/peercred.sock')


def test_an_account_trixd_refuses_is_a_401_and_a_trixd_that_cannot_say_is_a_503():
    assert trixd_client.Refused('refused').status == 401
    assert trixd_client.Unanswered('no answer').status == 503
    assert trixd_client.Busy('busy').status == 503


def test_a_login_that_cannot_be_kept_is_a_refusal_with_the_reason(files, monkeypatch):
    monkeypatch.setattr(trixd_client, 'sign_in', lambda base, verify, username, password: a_token(600))
    files['dir'].parent.mkdir(parents=True)
    # a file where the person's trixd folder should be made
    files['dir'].write_text('', encoding='utf-8')
    with pytest.raises(trixd_client.Refused, match='cannot be written'):
        trixd_client.login('carol', 'a long passphrase', trixd_client._typed(''))


def test_an_address_from_an_ini_is_named_with_its_file(files):
    write_ini(files['config'], 'controller:7070', protocol='https', socket='/run/moved.sock')
    assert trixd_client.tried(trixd_client.place()) == (
        f"trixd address https://controller:7070 (from {files['config']}), peercred socket /run/moved.sock")


# ── a token trixd no longer takes ───────────────────────────────────────

class Trixd(BaseHTTPRequestHandler):
    """trixd on a port of the test's own: it takes only the token 'fresh'."""

    seen = []
    realm = None

    def do_GET(self):
        token = self.headers.get('x-access-tokens')
        Trixd.seen.append(token)
        if token == 'fresh' and not Trixd.realm:
            self.answer(200, {'users': []})
            return
        self.send_response(401)
        if Trixd.realm:
            self.send_header('WWW-Authenticate', f'Bearer {Trixd.realm}')
        self.send_header('Content-Type', 'application/json')
        self.end_headers()
        self.wfile.write(b'{"message": "Token is invalid"}')

    def answer(self, status, body):
        self.send_response(status)
        self.send_header('Content-Type', 'application/json')
        self.end_headers()
        self.wfile.write(json.dumps(body).encode())

    def log_message(self, *args):
        pass


@pytest.fixture
def server(files, monkeypatch):
    Trixd.seen, Trixd.realm = [], None
    httpd = HTTPServer(('127.0.0.1', 0), Trixd)
    thread = threading.Thread(target=httpd.serve_forever, daemon=True)
    thread.start()
    write_ini(files['config'], f'127.0.0.1:{httpd.server_port}', protocol='http')
    monkeypatch.setattr(trixd_client.Trixd, 'token', lambda self, fresh=False: 'fresh' if fresh else 'stale')
    yield Trixd
    httpd.shutdown()
    httpd.server_close()


def test_a_stale_token_is_replaced_and_the_call_resent_once(server):
    answer = trixd_client.Trixd().call('GET', 'identity/users')
    assert answer.status_code == 200
    assert server.seen == ['stale', 'fresh']


def test_a_token_refused_again_is_not_resent_a_second_time(server, monkeypatch):
    monkeypatch.setattr(trixd_client.Trixd, 'token', lambda self, fresh=False: 'stale')
    answer = trixd_client.Trixd().call('GET', 'identity/users')
    assert answer.status_code == 401
    assert server.seen == ['stale', 'stale']


def test_luna_asking_for_the_persons_own_sign_in_is_not_resent(server):
    server.realm = 'realm="luna"'
    answer = trixd_client.Trixd().call('GET', 'luna/config/node')
    assert answer.status_code == 401
    assert server.seen == ['stale']
