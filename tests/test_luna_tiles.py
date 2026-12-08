"""
test_luna_tiles.py — TRIX-2393

What a person sees when a Luna tile has nobody to sign in as, or when Luna refuses the
account: through each tile's own routes, the login form or Luna's message, with 401 and
never an HTTP 500. A refused sign-in is asked of Luna once.
"""

import json
import threading
import time
from http.server import BaseHTTPRequestHandler, HTTPServer

import jwt
import pytest

from conftest import LUNA_TILES, load

pytest.importorskip('flask_cors')

HTML = {'Accept': 'text/html'}
JSON = {'Accept': 'application/json'}


class Luna(BaseHTTPRequestHandler):
    """Luna on a port of the test's own: it refuses every sign-in and counts them."""
    sign_ins = 0

    def do_POST(self):
        Luna.sign_ins += 1
        self.rfile.read(int(self.headers.get('Content-Length') or 0))
        body = json.dumps({'message': 'Invalid credentials for user ood'}).encode()
        self.send_response(401)
        self.send_header('Content-Type', 'application/json')
        self.send_header('Content-Length', str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *args):
        pass


@pytest.fixture(scope='module')
def luna():
    httpd = HTTPServer(('127.0.0.1', 0), Luna)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    yield f'127.0.0.1:{httpd.server_port}'
    httpd.shutdown()
    httpd.server_close()


@pytest.fixture(params=LUNA_TILES)
def tile(request, tmp_path, monkeypatch, luna):
    """A tile's Flask client, its credentials module and its OnDemand luna.ini."""
    app, credentials = load(request.param, 'app', 'credentials')
    ini = tmp_path / 'luna.ini'
    ini.write_text('[API]\nUSERNAME = ood\nPASSWORD = wrong\nPROTOCOL = http\n'
                   f'ENDPOINT = {luna}\nVERIFY_CERTIFICATE = no\n', encoding='utf-8')
    source = {'source': credentials.CONFIG}
    monkeypatch.setattr(credentials, 'choose', lambda ini_file, token_file:
                        (source['source'], str(ini), str(tmp_path / 'token')))
    app.app.config['TESTING'] = True
    client = app.app.test_client()
    client.source, client.credentials, client.name = source, credentials, request.param
    return client


def test_with_nobody_to_sign_in_as_the_page_is_the_login_form(tile):
    tile.source['source'] = tile.credentials.LOGIN
    answer = tile.get('/', headers=HTML)
    assert answer.status_code == 401
    page = answer.get_data(as_text=True)
    assert 'name="password"' in page and tile.credentials.NOT_LOGGED_IN in page


def test_with_nobody_to_sign_in_as_a_call_gets_the_reason(tile):
    tile.source['source'] = tile.credentials.LOGIN
    answer = tile.get('/', headers=JSON)
    assert answer.status_code == 401
    assert answer.get_json() == {'message': tile.credentials.NOT_LOGGED_IN}


def test_the_login_form_itself_passes_the_gate(tile):
    tile.source['source'] = tile.credentials.LOGIN
    assert tile.get('/login', headers=HTML).status_code == 200


def test_a_refused_ondemand_account_shows_lunas_message_and_no_form(tile):
    answer = tile.get('/', headers=HTML)
    assert answer.status_code == 401
    page = answer.get_data(as_text=True)
    assert 'Invalid credentials for user ood' in page
    assert 'name="password"' not in page


def test_a_refused_ondemand_account_is_a_401_for_a_call_never_a_500(tile):
    answer = tile.get('/', headers=JSON)
    assert answer.status_code == 401
    assert 'Invalid credentials for user ood' in answer.get_json()['message']


@pytest.mark.parametrize('source', ['CONFIG', 'PERSON'])
def test_an_expired_token_that_luna_will_not_replace_is_asked_for_once(tile, tmp_path, source):
    tile.source['source'] = getattr(tile.credentials, source)
    expired = jwt.encode({'id': 1, 'exp': int(time.time()) - 60},
                         'a key Luna never signs with, only for this test', 'HS256')
    (tmp_path / 'token').write_text(expired, encoding='utf-8')
    Luna.sign_ins = 0
    answer = tile.get('/', headers=JSON)
    assert answer.status_code == 401
    assert Luna.sign_ins == 1
    assert answer.get_json()['message'].count('Invalid credentials for user ood') == 1
