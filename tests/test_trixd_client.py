"""
test_trixd_client.py — TRIX-2393

Whose account a trixd tile signs in to trixd with, and how a refused token is handled. The
trixd tiles carry the same copy of trixd_client.py, so one copy is tested here;
test_copies.py fails when the copies differ.
"""

import json
import os
import pwd
import stat
import threading
import time
import types
from http.server import BaseHTTPRequestHandler, HTTPServer

import jwt
import pytest

pytest.importorskip('flask')

import requests

from conftest import TRIXD_TILES, load

trixd_client, = load(TRIXD_TILES[0], 'trixd_client')


# the account trixd's peercred socket signs this process in as
ME = pwd.getpwuid(os.getuid()).pw_name


def a_token(seconds: int, name: str = 'carol') -> str:
    """A token as trixd signs it for the name, its expiry the given seconds from now."""
    return jwt.encode({'sub': name, 'exp': int(time.time()) + seconds}, 'a key only trixd holds',
                      algorithm='HS256')


@pytest.fixture
def files(tmp_path, monkeypatch):
    """The person's trixd folder and the OnDemand ini, in a folder of the test's own."""
    person = tmp_path / 'home' / '.trixd'
    # the person's files are named from their home, wherever the tile keeps them
    monkeypatch.setenv('HOME', str(tmp_path / 'home'))
    monkeypatch.setattr(trixd_client, 'TRIXD_CONFIG_INI', str(tmp_path / 'ondemand' / 'trixd.ini'))
    monkeypatch.setattr(trixd_client, '_listening', lambda path: False)
    return {'person': person / 'trixd.ini', 'config': tmp_path / 'ondemand' / 'trixd.ini', 'dir': person,
            'token': str(person / 'token')}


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


def test_the_peercred_socket_is_trixds_own_and_no_ini_moves_it(files, monkeypatch):
    write_ini(files['config'], 'elsewhere:7071', socket='/run/elsewhere.sock')
    listened = []
    monkeypatch.setattr(trixd_client, '_listening', lambda path: listened.append(path) or True)
    assert trixd_client.choose(trixd_client.place()) == trixd_client.PEERCRED
    assert listened == ['/run/trixd/peercred.sock']


@pytest.mark.parametrize('readable, source', [((), 'peercred'), (('config',), 'peercred'),
                                              (('person',), 'person'), (('person', 'config'), 'person')])
def test_the_persons_own_login_comes_before_peercred_and_peercred_before_the_rest(files, monkeypatch, readable, source):
    for which in readable:
        write_ini(files[which], 'controller:7070')
    monkeypatch.setattr(trixd_client, '_listening', lambda path: True)
    assert trixd_client.choose(trixd_client.place()) == source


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


# ── an account the peercred socket refuses ──────────────────────────────

@pytest.fixture
def refusing_socket(files, monkeypatch):
    """trixd's socket listens and answers this account 401; what is asked of it is listed."""
    asked = []
    said = types.SimpleNamespace(status=401, read=lambda: b'{"message": "this account may not sign in to trixd"}')

    def connect(path):
        asked.append(path)
        return types.SimpleNamespace(request=lambda method, url: None, getresponse=lambda: said,
                                     close=lambda: None)
    monkeypatch.setattr(trixd_client, '_listening', lambda path: True)
    monkeypatch.setattr(trixd_client, '_SocketConnection', connect)
    return asked


def token_of(tile, fresh=False):
    """The token, or the refusal in words; a refused socket was the end of it before."""
    try:
        return tile.token(fresh)
    except trixd_client.Refused as refusal:
        return f'refused: {refusal}'


def test_an_expired_login_of_the_persons_own_asks_the_socket_and_then_the_prompt(files, refusing_socket, monkeypatch):
    write_ini(files['person'], 'localhost:7071', username=ME)
    write_ini(files['config'], 'localhost:7071', username='trixd', password='a long passphrase')
    signed = []
    monkeypatch.setattr(trixd_client, 'sign_in', lambda *sent: signed.append(sent) or a_token(600, 'trixd'))
    tile = trixd_client.Trixd()
    assert token_of(tile) == 'refused: Your trixd login has expired; log in again'
    # the person chose their own login: the OnDemand account is not tried for them
    assert (tile.source, refusing_socket, signed) == (trixd_client.PERSON, ['/run/trixd/peercred.sock'], [])


@pytest.mark.parametrize('fresh', [False, True])
def test_a_login_of_the_persons_own_that_ran_out_is_renewed_from_the_socket(files, monkeypatch, fresh):
    write_ini(files['person'], 'localhost:7071', username=ME)
    with open(files['token'], 'w', encoding='utf-8') as handle:
        # trixd refuses this one with 401 when fresh, as a token of the other controller
        handle.write(a_token(600 if fresh else -60, ME))
    from_the_socket = a_token(900, ME)
    monkeypatch.setattr(trixd_client, '_listening', lambda path: True)
    monkeypatch.setattr(trixd_client, '_peercred', lambda path: from_the_socket)
    tile = trixd_client.Trixd()
    assert token_of(tile, fresh) == from_the_socket
    assert tile.source == trixd_client.PERSON
    with open(files['token'], encoding='utf-8') as handle:
        assert handle.read() == from_the_socket


def test_the_sockets_token_for_another_account_than_the_persons_login_is_not_taken(files, monkeypatch):
    write_ini(files['person'], 'localhost:7071', username='not-' + ME)
    asked = []
    monkeypatch.setattr(trixd_client, '_listening', lambda path: True)
    monkeypatch.setattr(trixd_client, '_peercred', lambda path: asked.append(path) or a_token(900, ME))
    assert token_of(trixd_client.Trixd()) == 'refused: Your trixd login has expired; log in again'
    assert asked == ['/run/trixd/peercred.sock'] and not os.path.exists(files['token'])


def test_an_account_the_socket_refuses_goes_on_to_the_ondemand_account(files, refusing_socket, monkeypatch):
    write_ini(files['config'], 'localhost:7071', username='trixd', password='a long passphrase')
    token = a_token(600, 'trixd')
    monkeypatch.setattr(trixd_client, 'sign_in', lambda base, verify, username, password: token)
    tile = trixd_client.Trixd()
    assert token_of(tile) == token
    assert tile.source == trixd_client.CONFIG
    assert os.path.exists(files['token'])


def test_an_account_the_socket_refuses_ends_at_the_password_prompt(files, refusing_socket):
    assert token_of(trixd_client.Trixd()) == (
        'refused: You are not logged in to trixd: this account may not sign in to trixd '
        '(peercred socket /run/trixd/peercred.sock) and no trixd ini is readable')


def test_a_login_at_the_prompt_is_used_without_asking_the_refusing_socket_again(files, refusing_socket, monkeypatch):
    token = a_token(600, 'not-' + ME)
    monkeypatch.setattr(trixd_client, 'sign_in', lambda base, verify, username, password: token)
    trixd_client.login('not-' + ME, 'a long passphrase', trixd_client._typed(''))
    tile = trixd_client.Trixd()
    assert token_of(tile) == token
    assert (tile.source, refusing_socket) == (trixd_client.PERSON, [])


def test_a_busy_socket_is_not_a_refusal_and_the_next_source_is_not_tried(files, monkeypatch):
    write_ini(files['config'], 'localhost:7071', username='trixd', password='a long passphrase')

    def busy(path):
        raise trixd_client.Busy('trixd is busy signing others in; try again')
    monkeypatch.setattr(trixd_client, '_listening', lambda path: True)
    monkeypatch.setattr(trixd_client, '_peercred', busy)
    monkeypatch.setattr(trixd_client, 'sign_in', lambda *sent: pytest.fail('the OnDemand account was tried'))
    with pytest.raises(trixd_client.Busy):
        trixd_client.Trixd().token()


# ── tokens ──────────────────────────────────────────────────────────────

def test_a_cached_token_is_used_until_its_expiry(files):
    os.makedirs(files['dir'])
    cache = files['token']
    write_ini(files['person'], 'localhost:7071', username='carol')
    token = a_token(600)
    with open(cache, 'w', encoding='utf-8') as handle:
        handle.write(token)
    assert trixd_client.Trixd().token() == token
    with open(cache, 'w', encoding='utf-8') as handle:
        handle.write(a_token(-60))
    with pytest.raises(trixd_client.Refused, match='Your trixd login has expired; log in again'):
        trixd_client.Trixd().token()


def test_a_name_trixd_spells_in_another_case_is_the_same_account(files, monkeypatch):
    write_ini(files['person'], 'localhost:7071', username='Carol')
    os.makedirs(files['dir'], exist_ok=True)
    token = a_token(600, 'carol')
    with open(files['token'], 'w', encoding='utf-8') as handle:
        handle.write(token)
    assert token_of(trixd_client.Trixd()) == token
    # and so for the socket's token after the person's own login ran out
    os.remove(files['token'])
    monkeypatch.setattr(trixd_client, '_listening', lambda path: True)
    monkeypatch.setattr(trixd_client, '_peercred', lambda path: token)
    assert token_of(trixd_client.Trixd()) == token


def test_without_any_account_the_reason_names_what_was_looked_for(files):
    with pytest.raises(trixd_client.Refused) as raised:
        trixd_client.Trixd().token()
    assert str(raised.value) == ('You are not logged in to trixd: no peercred socket at '
                                 '/run/trixd/peercred.sock and no trixd ini is readable')


def test_a_cached_login_trixd_no_longer_takes_is_dropped(files):
    os.makedirs(files['dir'])
    write_ini(files['person'], 'localhost:7071')
    cache = files['token']
    with open(cache, 'w', encoding='utf-8') as handle:
        handle.write(a_token(600))
    with pytest.raises(trixd_client.Refused, match='trixd no longer takes your login; log in again'):
        trixd_client.Trixd().token(fresh=True)
    assert not os.path.exists(cache)
    with pytest.raises(trixd_client.Refused, match='Your trixd login has expired; log in again'):
        trixd_client.Trixd().token()


def test_after_a_dropped_token_the_order_starts_again(files, monkeypatch):
    os.makedirs(files['dir'])
    write_ini(files['config'], 'localhost:7071', username='trixd', password='a long passphrase')
    cache = files['token']
    with open(cache, 'w', encoding='utf-8') as handle:
        handle.write(a_token(600, 'trixd'))
    tile = trixd_client.Trixd()
    assert tile.source == trixd_client.CONFIG
    from_the_socket = a_token(900, ME)
    monkeypatch.setattr(trixd_client, '_listening', lambda path: True)
    monkeypatch.setattr(trixd_client, '_peercred', lambda path: from_the_socket)
    assert tile.token(fresh=True) == from_the_socket
    assert tile.source == trixd_client.PEERCRED
    # one token file: the socket's has taken the dropped one's place
    assert os.path.exists(cache) and open(cache, encoding='utf-8').read() == from_the_socket


def test_a_cached_peercred_token_trixd_no_longer_takes_is_replaced_from_the_socket(files, monkeypatch):
    os.makedirs(files['dir'])
    cache = files['token']
    cached, from_the_socket = a_token(600, ME), a_token(900, ME)
    with open(cache, 'w', encoding='utf-8') as handle:
        handle.write(cached)
    monkeypatch.setattr(trixd_client, '_listening', lambda path: True)
    monkeypatch.setattr(trixd_client, '_peercred', lambda path: from_the_socket)
    tile = trixd_client.Trixd()
    assert tile.token() == cached
    assert tile.token(fresh=True) == from_the_socket
    with open(cache, encoding='utf-8') as handle:
        assert handle.read() == from_the_socket


def test_one_token_file_whichever_source_signed_in(files, monkeypatch):
    write_ini(files['config'], 'controller:7070', username='trixd', password='a long passphrase')
    token = a_token(600, 'trixd')
    monkeypatch.setattr(trixd_client, 'sign_in', lambda base, verify, username, password: token)
    tile = trixd_client.Trixd()
    assert (tile.source, tile.token()) == (trixd_client.CONFIG, token)
    # as the luna command line keeps a login: one ini, one token, nothing else
    assert os.listdir(files['dir'].parent) == ['.trixd'] and os.listdir(files['dir']) == ['token']


def test_a_cached_token_of_the_account_chosen_is_used_whichever_source_wrote_it(files, monkeypatch):
    write_ini(files['config'], 'controller:7070', username='trixd', password='a long passphrase')
    os.makedirs(files['dir'])
    cached, signed = a_token(600, 'trixd'), []
    with open(files['token'], 'w', encoding='utf-8') as handle:
        handle.write(cached)
    monkeypatch.setattr(trixd_client, 'sign_in', lambda base, verify, username, password:
                        signed.append(username) or a_token(900, 'trixd'))
    assert (trixd_client.Trixd().token(), signed) == (cached, [])


def test_a_cached_token_of_another_account_is_replaced_by_a_new_sign_in(files, monkeypatch):
    os.makedirs(files['dir'])
    with open(files['token'], 'w', encoding='utf-8') as handle:
        handle.write(a_token(600, 'not-' + ME))
    from_the_socket = a_token(900, ME)
    monkeypatch.setattr(trixd_client, '_listening', lambda path: True)
    monkeypatch.setattr(trixd_client, '_peercred', lambda path: from_the_socket)
    assert trixd_client.Trixd().token() == from_the_socket
    with open(files['token'], encoding='utf-8') as handle:
        assert handle.read() == from_the_socket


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
        assert stat.S_IMODE(os.stat(files['token']).st_mode) == 0o600


def test_a_refused_login_leaves_the_files_as_they_were(files, monkeypatch):
    write_ini(files['person'], 'elsewhere:7071', username='carol')
    before = files['person'].read_text(encoding='utf-8')

    def refuse(base, verify, username, password):
        raise trixd_client.Refused('Invalid credentials')
    monkeypatch.setattr(trixd_client, 'sign_in', refuse)
    with pytest.raises(trixd_client.Refused, match='Invalid credentials'):
        trixd_client.login('carol', 'wrong', trixd_client._typed(''))
    assert files['person'].read_text(encoding='utf-8') == before
    assert not os.path.exists(files['token'])


def test_an_address_typed_at_the_prompt(files):
    assert trixd_client._typed('')['endpoint'] == 'localhost:7071'
    assert trixd_client._typed('')['protocol'] == 'http'
    assert 'origin' not in trixd_client._typed('')
    assert trixd_client.tried(trixd_client._typed('ctl:7070')).startswith(
        'trixd address https://ctl:7070 (as typed at the prompt), ')
    assert (trixd_client._typed('ctl:7071')['protocol'], trixd_client._typed('ctl:7071')['endpoint']) == ('https', 'ctl:7071')
    # host:port only, as luna access login asks: a URL is not taken apart
    assert trixd_client._typed('http://ctl:7071')['protocol'] == 'https'


# ── a login another site sends ──────────────────────────────────────────

PORTAL = 'https://portal.cluster:8080'


@pytest.fixture
def prompt(files, monkeypatch):
    """A tile with the password prompt only, and every sign-in it sends to trixd."""
    import flask
    tile = flask.Flask(__name__)
    tile.add_url_rule('/login', 'trixd_login', lambda: trixd_client.login_page(flask.request, 'Slurm'),
                      methods=['GET', 'POST'])
    client = tile.test_client()
    client.signed = []
    monkeypatch.setattr(trixd_client, 'sign_in', lambda base, verify, username, password:
                        client.signed.append((base, username)) or a_token(600, username))
    return client


def post_login(prompt, headers: dict, base: str = PORTAL, name: str = 'mallory'):
    return prompt.post('/login', base_url=base, headers=headers,
                       data={'username': name, 'password': 'a long passphrase', 'endpoint': 'elsewhere:7071'})


ELSEWHERE = [
    {'Origin': 'https://elsewhere.example'},
    {'Origin': 'null'},
    # another service on the portal's own host is another site
    {'Origin': 'https://portal.cluster:3000'},
    {'Origin': 'https://portal.cluster'},
    {'Sec-Fetch-Site': 'cross-site'},
    {'Sec-Fetch-Site': 'same-site'},
    {'Sec-Fetch-Site': 'none'},
    {'Sec-Fetch-Site': 'cross-site', 'Origin': PORTAL},
    {'Origin': 'https://elsewhere.example', 'X-Forwarded-Host': 'portal.cluster:8080'},
    {'Origin': 'https://elsewhere.example', 'X-Forwarded-Host': 'elsewhere.example, portal.cluster:8080'},
]


@pytest.mark.parametrize('headers', ELSEWHERE, ids=[' '.join(sent.values()) for sent in ELSEWHERE])
def test_a_login_another_site_sends_is_refused_before_anything_is_sent_or_written(files, prompt, headers):
    answer = post_login(prompt, headers)
    assert answer.status_code == 403
    assert prompt.signed == []
    assert not os.path.exists(files['person']) and not os.path.exists(files['token'])
    page = answer.get_data(as_text=True)
    assert 'This login was not sent from this page, so it was refused. Log in here.' in page
    assert 'name="password"' in page


def test_a_login_another_site_sends_does_not_change_whose_login_the_person_holds(files, prompt):
    write_ini(files['person'], 'controller:7071', username='carol')
    before = files['person'].read_text(encoding='utf-8')
    answer = post_login(prompt, {'Origin': 'https://elsewhere.example'})
    assert answer.status_code == 403
    assert prompt.signed == []
    assert files['person'].read_text(encoding='utf-8') == before
    assert not os.path.exists(files['token'])


FROM_THE_PAGE = [
    (PORTAL, {'Origin': PORTAL}),
    (PORTAL, {'Origin': 'HTTPS://Portal.Cluster:8080'}),
    (PORTAL, {'Sec-Fetch-Site': 'same-origin', 'Origin': PORTAL}),
    # a page that sends no referrer has its own posts named null
    (PORTAL, {'Sec-Fetch-Site': 'same-origin', 'Origin': 'null'}),
    ('https://portal.cluster', {'Origin': 'https://portal.cluster'}),
    ('https://[fd00::1]:8080', {'Origin': 'https://[fd00::1]:8080'}),
    # the portal's Apache asking the tile as localhost
    ('http://localhost', {'Origin': PORTAL, 'X-Forwarded-Host': 'portal.cluster:8080'}),
    # not a browser of today: a script, or a browser that names no site
    (PORTAL, {}),
]


@pytest.mark.parametrize('base, headers', FROM_THE_PAGE,
                         ids=[f"{base} {' '.join(sent.values())}" for base, sent in FROM_THE_PAGE])
def test_a_login_from_the_page_itself_is_taken_with_the_address_typed(files, prompt, base, headers):
    answer = post_login(prompt, headers, base, name='carol')
    assert answer.status_code == 302
    assert prompt.signed == [('https://elsewhere:7071/api/v1', 'carol')]
    ini = files['person'].read_text(encoding='utf-8')
    assert 'username = carol' in ini and 'endpoint = elsewhere:7071' in ini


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


def test_only_a_401_from_the_socket_goes_on_to_the_next_source(files, socket_says, monkeypatch):
    write_ini(files['config'], 'localhost:7071', username='trixd', password='a long passphrase')
    monkeypatch.setattr(trixd_client, '_listening', lambda path: True)
    monkeypatch.setattr(trixd_client, 'sign_in', lambda *sent: pytest.fail('the OnDemand account was tried'))
    socket_says(500, {'message': 'trixd failed'})
    with pytest.raises(trixd_client.Refused, match='trixd failed'):
        trixd_client.Trixd().token()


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
    write_ini(files['config'], 'controller:7070', protocol='https')
    assert trixd_client.tried(trixd_client.place()) == (
        f"trixd address https://controller:7070 (from {files['config']}), peercred socket /run/trixd/peercred.sock")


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


def test_the_name_is_looked_up_for_the_socket_only(monkeypatch):
    def no_entry(uid):
        raise KeyError(f'getpwuid(): uid not found: {uid}')
    assert trixd_client.describe(trixd_client.PEERCRED) == f'signed in as {ME}'
    monkeypatch.setattr(trixd_client.pwd, 'getpwuid', no_entry)
    for source in (trixd_client.PERSON, trixd_client.CONFIG, trixd_client.LOGIN):
        assert trixd_client.describe(source)


# ── trixd not answering ─────────────────────────────────────────────────

def test_a_page_with_trixd_not_answering_says_that_the_tile_needs_trixd(files):
    import flask
    with flask.Flask(__name__).test_request_context(headers={'Accept': 'text/html'}):
        page, status = trixd_client.refused(flask.request, 'Slurm',
                                            trixd_client.Unanswered('trixd did not answer: Connection refused'))
    assert status == 503
    assert '<p class="reason">This app needs trixd, and trixd did not answer.' in page
    assert '<p class="hint">trixd did not answer: Connection refused</p>' in page
    assert 'Try again' in page
