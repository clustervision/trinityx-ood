"""
test_token_check.py — TRIX-2395

Every copy of rest.py checks its cached Luna token without Luna's signing key: it reads no
key, keeps a token until its expiry, and signs in again for one that is expired, has no
expiry or cannot be read. A 401 from Luna on a call is one login and one resend.
"""

import ast
import logging
import os
import time

import jwt
import pytest

from conftest import REST_COPIES, ROOT, load

INI = ('[API]\n'
       'USERNAME = admin\n'
       'PASSWORD = secret\n'
       'SECRET_KEY = a key the tile has no use for\n'
       'PROTOCOL = https\n'
       'ENDPOINT = 10.0.0.1:7050\n'
       'VERIFY_CERTIFICATE = no\n')


@pytest.fixture(params=REST_COPIES)
def rest(request, tmp_path, monkeypatch):
    """A tile's Rest that has read no luna.ini, whose sign-in answers 'new-token'."""
    rest_module, = load(request.param, 'rest')
    ini_file = str(tmp_path / 'luna.ini')
    monkeypatch.setattr(rest_module, 'INI_FILE', ini_file)
    credentials = getattr(rest_module, 'credentials', None)
    if credentials:
        monkeypatch.setattr(credentials, 'choose', lambda ini: (credentials.CONFIG, ini_file, None))
    handler = rest_module.Rest.__new__(rest_module.Rest)
    handler.logger = logging.getLogger('luna2-web-test')
    handler.token = lambda: 'new-token'
    handler.errors = []
    handler.source, handler.ini_file, handler.token_file = 'config', ini_file, None
    handler.secret_key = 'not the key Luna signs with'
    handler.holder = credentials or rest_module
    return handler


def _cache(rest, content):
    """The OnDemand account's token is held in the tile's memory, never in a file."""
    rest.holder._ondemand_token = content
    return content


def _signed(claims):
    """A token as Luna signs it, with a key the tile never sees."""
    return jwt.encode(claims, 'a key known to Luna only, never to a tile', algorithm='HS256')


def test_unexpired_token_is_kept_without_the_key(rest):
    cached = _cache(rest, _signed({'id': 1, 'exp': int(time.time()) + 3600}))
    assert rest.get_token() == cached


def test_expired_token_is_renewed(rest):
    _cache(rest, _signed({'id': 1, 'exp': int(time.time()) - 60}))
    assert rest.get_token() == 'new-token'


def test_token_without_expiry_is_renewed(rest):
    _cache(rest, _signed({'id': 1}))
    assert rest.get_token() == 'new-token'


def test_unreadable_token_is_renewed(rest):
    _cache(rest, 'not a token')
    assert rest.get_token() == 'new-token'


def test_a_token_refused_for_any_other_reason_is_renewed(rest, monkeypatch):
    """Whatever PyJWT turns a cached token down for, the tile signs in again, as the luna command line does."""
    def turn_down(*args, **kwargs):
        raise jwt.exceptions.InvalidTokenError('not a token this version takes')
    monkeypatch.setattr(jwt, 'decode', turn_down)
    _cache(rest, _signed({'id': 1, 'exp': int(time.time()) + 3600}))
    try:
        token = rest.get_token()
    except jwt.exceptions.PyJWTError as error:
        token = f'not renewed: {error}'
    assert token == 'new-token'


def test_luna_ini_is_read_without_its_key(rest):
    with open(rest.ini_file, 'w', encoding='utf-8') as ini:
        ini.write(INI.replace('SECRET_KEY = a key the tile has no use for\n', ''))
    rest.get_ini_info()
    assert rest.errors == []
    assert rest.daemon == 'https://10.0.0.1:7050'


def test_a_key_still_in_luna_ini_is_not_read(rest):
    with open(rest.ini_file, 'w', encoding='utf-8') as ini:
        ini.write(INI)
    rest.get_ini_info()
    assert rest.errors == []
    assert not getattr(rest, 'secret_key', None)


# ── the resend rides on every call that sends Luna a token ──────────────

VERBS = ('get', 'post', 'put', 'patch', 'delete', 'request')


@pytest.mark.parametrize('name', REST_COPIES)
def test_every_call_that_sends_a_token_carries_the_resend(name):
    with open(os.path.join(ROOT, name, 'rest.py'), encoding='utf-8') as code:
        source = code.read()
    mounted = "self.session.hooks['response'].append(" in source
    by_default = "kwargs.setdefault('hooks'" in source
    bare = []
    for node in ast.walk(ast.parse(source)):
        if not (isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr in VERBS):
            continue
        sender = ast.unparse(node.func.value)
        given = {keyword.arg for keyword in node.keywords}
        if sender not in ('requests', 'self.session', 'session') or not given & {'headers', None}:
            continue
        if not ('hooks' in given or sender == 'self.session' and mounted or None in given and by_default):
            bare.append(node.lineno)
    assert bare == [], f'{name}/rest.py sends a token without the resend on line {bare}'
