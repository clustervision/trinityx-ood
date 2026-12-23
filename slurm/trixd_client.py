#!/usr/bin/env python3
# -*- coding: utf-8 -*-

# This code is part of the TrinityX software suite
# Copyright (C) 2026  ClusterVision Solutions b.v.
#
# This program is free software: you can redistribute it and/or modify
# it under the terms of the GNU General Public License as published by
# the Free Software Foundation, either version 3 of the License, or
# (at your option) any later version.
#
# This program is distributed in the hope that it will be useful,
# but WITHOUT ANY WARRANTY; without even the implied warranty of
# MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE.  See the
# GNU General Public License for more details.
#
# You should have received a copy of the GNU General Public License
# along with this program.  If not, see <https://www.gnu.org/licenses/>

"""
Whose account a trixd tile reaches trixd with: the person's own trixd login,
~/.trixd/trixd.ini, which holds an address and a name and no password; else trixd's peercred
socket, as the signed-in person; else the OnDemand trixd.ini; else a password prompt, which
writes the person's own login. An account the socket refuses goes on to the next of these.
Where trixd answers comes from the ini. Luna data goes through trixd's forward,
/api/v1/luna/..., never to Luna itself. Every trixd tile carries the same copy of this file.
"""
__author__      = "Sumit Sharma"
__copyright__   = "Copyright 2026, Luna2 Project [OOD]"
__license__     = "GPL"
__version__     = "2.0"
__maintainer__  = "Sumit Sharma"
__email__       = "sumit.sharma@clustervision.com"
__status__      = "Development"

import http.client
import json
import os
import pwd
import socket
import stat
from configparser import Error as IniError
from configparser import RawConfigParser
from urllib.parse import urlsplit

import jwt
import requests
from flask import jsonify, redirect, render_template_string, url_for
from markupsafe import escape

from constant import (
    TRIXD_CONFIG_INI, TRIXD_DEFAULT_ENDPOINT, TRIXD_DEFAULT_PROTOCOL,
    TRIXD_DEFAULT_SOCKET, TRIXD_PERSON_INI, TRIXD_PERSON_TOKEN, TRIXD_TIMEOUT,
)

PEERCRED, PERSON, CONFIG, LOGIN = 'peercred', 'person', 'config', 'login'
NOT_LOGGED_IN = 'You are not logged in to trixd'
ELSEWHERE = 'This login was not sent from this page, so it was refused. Log in here.'
NEEDS_TRIXD = 'This app needs trixd, and trixd did not answer. Start trixd on the controller and try again.'
API = '/api/v1'
SIGN_IN = f'{API}/auth/token'
# trixd's forward answers 401 with this when Luna wants the person's own Luna sign-in;
# a new trixd token does not change that answer.
LUNA_REALM = 'realm="luna"'

PAGE = """<!doctype html>
<html lang="en">
  <head>
    <meta charset="UTF-8" />
    <meta name="viewport" content="width=device-width, initial-scale=1.0" />
    <title>{{ title }} :: trixd login</title>
    <style>
      body { font-family: system-ui, sans-serif; margin: 2rem; max-width: 32rem; }
      label { display: block; margin-top: .8rem; }
      input { width: 100%; padding: .4rem; box-sizing: border-box; }
      button { margin-top: 1rem; padding: .4rem 1.2rem; }
      .reason { color: #b00020; }
      .hint { color: #555; font-size: .9rem; }
    </style>
  </head>
  <body>
    <h1>{{ title }}</h1>
    {% if error_only %}
    <p class="reason">{{ reason }}</p>
    {% if detail %}<p class="hint">{{ detail }}</p>{% endif %}
    {% if again %}<p><a href="">Try again</a></p>{% endif %}
    {% else %}
    <p>Log in to trixd as yourself. Your password is used for this login only and is not
      stored.</p>
    {% if reason %}<p class="reason">{{ reason }}</p>{% endif %}
    <form method="post" action="{{ action }}">
      <label>User name <input name="username" value="{{ username }}" autocomplete="username" required></label>
      <label>Password <input name="password" type="password" autocomplete="current-password" required></label>
      {% if not known %}
      <label>trixd address (host:port) <input name="endpoint" placeholder="{{ default }}"></label>
      <p class="hint">Leave it empty for {{ default }}. A host:port you type is asked over
        https.</p>
      {% endif %}
      <button type="submit">Log in</button>
    </form>
    {% endif %}
    <p class="hint">Tried: {{ tried }}.</p>
  </body>
</html>"""


class Refused(Exception):
    """
    trixd turned the sign-in down, or nobody is logged in; the message says why. status
    is what the tile answers with: 401 for an account trixd refuses.
    """
    status = 401


class SocketRefused(Refused):
    """
    trixd's peercred socket does not sign this account in: the next source is tried.
    """


class NotLoggedIn(Refused):
    """
    Nobody is logged in to trixd, or the person's own login ran out: the password prompt
    is what helps.
    """


class Unanswered(Refused):
    """
    trixd did not answer at all; logging in again would not help. That says nothing about
    the account: 503.
    """
    status = 503


class Busy(Unanswered):
    """
    trixd answered that it cannot sign anybody in at this moment. That says nothing about
    the account, so it is shown as a reason to try again, not as a refusal.
    """


class Declined(Exception):
    """
    The sign-in was taken and trixd answered the call itself with an error, as when the
    person's role does not allow it. status is the one trixd gave, for the tile to answer
    with in place of an HTTP 500 of its own.
    """

    def __init__(self, message: str, status: int):
        super().__init__(message)
        self.status = status


class _SocketConnection(http.client.HTTPConnection):
    """
    HTTP over a Unix socket, which the standard library has no client for.
    """

    def __init__(self, path: str) -> None:
        super().__init__('localhost', timeout=TRIXD_TIMEOUT)
        self.socket_path = path

    def connect(self) -> None:
        self.sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        self.sock.settimeout(self.timeout)
        self.sock.connect(self.socket_path)


def _ini(path: str):
    """
    The file's [API] section as parsed, or None when it is not there or not readable.
    """
    if not (path and os.path.isfile(path) and os.access(path, os.R_OK)):
        return None
    parser = RawConfigParser()
    try:
        parser.read(path, encoding='utf-8')
    except (IniError, UnicodeError):
        return None
    return parser if parser.has_option('API', 'ENDPOINT') else None


def _listening(path: str) -> bool:
    try:
        return stat.S_ISSOCK(os.stat(path).st_mode)
    except OSError:
        return False


def _yes(value) -> bool:
    return str(value).lower() in ('y', 'yes', 'true')


def place() -> dict:
    """
    Where trixd answers: from the person's own trixd ini, else the OnDemand one; with
    neither readable, trixd's default on this controller.
    """
    for path in (os.path.expanduser(TRIXD_PERSON_INI), TRIXD_CONFIG_INI):
        parser = _ini(path)
        if parser:
            return {'endpoint': parser.get('API', 'ENDPOINT'),
                    'protocol': parser.get('API', 'PROTOCOL', fallback='https'),
                    'verify': _yes(parser.get('API', 'VERIFY_CERTIFICATE', fallback='no')),
                    'socket': TRIXD_DEFAULT_SOCKET,
                    'file': path}
    return {'endpoint': TRIXD_DEFAULT_ENDPOINT, 'protocol': TRIXD_DEFAULT_PROTOCOL,
            'verify': False, 'socket': TRIXD_DEFAULT_SOCKET, 'file': None}


def choose(where: dict, peercred: bool = True) -> str:
    """
    The source: the person's own login, peercred, the OnDemand account, else a login.
    peercred is False once the socket has refused the account.
    """
    if _ini(os.path.expanduser(TRIXD_PERSON_INI)):
        return PERSON
    if peercred and _listening(where['socket']):
        return PEERCRED
    if _ini(TRIXD_CONFIG_INI):
        return CONFIG
    return LOGIN


def tried(where: dict) -> str:
    """
    The address and the socket the tile uses and where the address comes from, named on
    every failure.
    """
    origin = (f"from {where['file']}" if where['file']
              else where.get('origin', 'the default, as no trixd ini is readable'))
    return (f"trixd address {where['protocol']}://{where['endpoint']} ({origin}), "
            f"peercred socket {where['socket']}")


def reason(refusal: Exception) -> str:
    """
    A refusal in words for an answer that is not a page, with what was tried.
    """
    return f'{refusal}. Tried: {tried(place())}'


def nobody(where: dict) -> str:
    """
    Why nobody is signed in, naming what was looked for.
    """
    return f"{NOT_LOGGED_IN}: no peercred socket at {where['socket']} and no trixd ini is readable"


def describe(source: str) -> str:
    """
    Which account the tile uses, in words for its log and its page.
    """
    if source == PEERCRED:
        return f'signed in as {account(PEERCRED)}'
    return {
        PERSON: f'your own trixd login ({TRIXD_PERSON_INI})',
        CONFIG: 'the OnDemand trixd account',
        LOGIN: 'nobody yet: not logged in to trixd',
    }[source]


def token_file() -> str:
    """
    One token, as the luna command line keeps one: that of the source that signed in last.
    """
    return os.path.expanduser(TRIXD_PERSON_TOKEN)


def account(source: str) -> str:
    """
    The name trixd knows the source's account by, which a token it issues carries as sub.
    """
    if source == PEERCRED:
        return pwd.getpwuid(os.getuid()).pw_name
    parser = _ini(os.path.expanduser(TRIXD_PERSON_INI) if source == PERSON else TRIXD_CONFIG_INI)
    return parser.get('API', 'USERNAME', fallback='') if parser else ''


class Trixd():
    """
    Calls to trixd as the source chosen. A token trixd no longer takes is replaced once
    and the call resent, as the luna command line does with Luna.
    """

    def __init__(self):
        self.where = place()
        self.source = choose(self.where)
        self.base = f"{self.where['protocol']}://{self.where['endpoint']}{API}"
        self.verify = self.where['verify']
        self.session = requests.Session()
        self.session.hooks['response'].append(self.resend_on_401)

    def token(self, fresh: bool = False) -> str:
        """
        The cached token while its expiry lies ahead and it is the source's account's,
        else a new one from the source. An account the peercred socket refuses goes on
        to the next source.
        """
        if fresh:
            # trixd no longer takes the cached token: it is dropped, and the order starts
            # again
            _drop(token_file())
            self.source = choose(self.where)
        try:
            return self._from_source(fresh)
        except SocketRefused as refusal:
            self.source = choose(self.where, peercred=False)
            if self.source == LOGIN:
                raise NotLoggedIn(f'{NOT_LOGGED_IN}: {refusal} (peercred socket '
                                  f"{self.where['socket']}) and no trixd ini is readable") from refusal
            return self._from_source(fresh)

    def _from_source(self, fresh: bool) -> str:
        cache = token_file()
        held = _cached(cache, account(self.source))
        if held:
            return held
        if self.source == PEERCRED:
            return _keep(cache, _peercred(self.where['socket']))
        if self.source == CONFIG:
            parser = _ini(TRIXD_CONFIG_INI)
            return _keep(cache, sign_in(self.base, self.verify,
                                        parser.get('API', 'USERNAME', fallback=''),
                                        parser.get('API', 'PASSWORD', fallback='')))
        if self.source == PERSON:
            # trixd does not renew a login yet: the socket is asked for the same account,
            # else the person logs in again; the OnDemand account is not their choice
            if _listening(self.where['socket']):
                try:
                    token = _peercred(self.where['socket'])
                except SocketRefused:
                    token = ''
                if _issued_to(token, account(PERSON)):
                    return _keep(cache, token)
            raise NotLoggedIn('trixd no longer takes your login; log in again' if fresh
                              else 'Your trixd login has expired; log in again')
        raise NotLoggedIn(nobody(self.where))

    def call(self, method: str, path: str, body=None) -> requests.Response:
        """
        One call to trixd, path under /api/v1; Luna's routes are under luna/.
        """
        token = self.token()
        try:
            return self.session.request(method, f'{self.base}/{path}', json=body,
                                        headers={'x-access-tokens': token},
                                        timeout=TRIXD_TIMEOUT, verify=self.verify)
        except requests.exceptions.RequestException as error:
            raise Unanswered(f'trixd did not answer: {error}') from error

    def resend_on_401(self, response, *args, **kwargs):
        """
        A requests hook: trixd refused the token it was sent, so sign in once more and
        resend. Luna asking for the person's own Luna sign-in is left as it is.
        """
        sent = response.request
        if (response.status_code != 401 or 'x-access-tokens' not in sent.headers
                or getattr(sent, 'resent', False)
                or LUNA_REALM in response.headers.get('WWW-Authenticate', '')):
            return None
        response.close()
        again = sent.copy()
        again.headers['x-access-tokens'] = self.token(fresh=True)
        again.resent = True
        return requests.Session().send(again, **kwargs)


def _peercred(path: str) -> str:
    """
    A token from trixd's peercred socket: trixd reads who connects from the connection
    itself, so no password is sent.
    """
    connection = _SocketConnection(path)
    try:
        connection.request('POST', SIGN_IN)
        answer = connection.getresponse()
        body = json.loads(answer.read())
    except (OSError, http.client.HTTPException, ValueError) as error:
        raise Unanswered(f'trixd did not answer on {path}: {error}') from error
    finally:
        connection.close()
    said = body.get('message') if isinstance(body, dict) else None
    if answer.status == 503:
        raise Busy(f"{said or 'trixd cannot sign anybody in now'} (peercred socket {path}); "
                   'your account was not refused')
    if answer.status == 401:
        raise SocketRefused(said or f'trixd answered 401 on {path}')
    if not isinstance(body, dict) or answer.status != 201 or 'token' not in body:
        raise Refused(said or f'trixd answered {answer.status} on {path}')
    return body['token']


def sign_in(base: str, verify: bool, username: str, password: str) -> str:
    """
    A token for a name and a password, from trixd's own sign-in.
    """
    try:
        answer = requests.post(f'{base}/auth/token',
                               json={'username': username, 'password': password},
                               timeout=TRIXD_TIMEOUT, verify=verify)
    except requests.exceptions.RequestException as error:
        raise Unanswered(f'trixd did not answer at {base}: {error}') from error
    try:
        body = answer.json()
    except ValueError:
        body = None
    said = body.get('message') if isinstance(body, dict) else None
    if answer.status_code == 503:
        raise Busy(f"{said or 'trixd cannot sign anybody in now'} (at {base}); "
                   'your account was not refused')
    if not isinstance(body, dict) or 'token' not in body:
        raise Refused(said or f'trixd answered {answer.status_code} at {base}')
    return body['token']


def login(username: str, password: str, where: dict) -> None:
    """
    The password prompt: the token goes into the person's own cache and their own trixd
    ini gets the address and the name, never the password. When trixd refuses, the files
    that were there stay as they were.
    """
    base = f"{where['protocol']}://{where['endpoint']}{API}"
    token = sign_in(base, where['verify'], username, password)
    ini = os.path.expanduser(TRIXD_PERSON_INI)
    parser = RawConfigParser()
    try:
        parser.read(ini, encoding='utf-8')
    except (IniError, UnicodeError):
        parser = RawConfigParser()
    parser['API'] = {'USERNAME': username, 'ENDPOINT': where['endpoint'],
                     'PROTOCOL': where['protocol'],
                     'VERIFY_CERTIFICATE': 'yes' if where['verify'] else 'no'}
    _private(ini, parser.write)
    _keep(token_file(), token)


def _typed(endpoint: str) -> dict:
    """
    Where the person said trixd answers, a host:port asked over https; nothing typed
    means trixd's default on this controller.
    """
    endpoint = (endpoint or '').strip()
    where = {'verify': False, 'socket': TRIXD_DEFAULT_SOCKET, 'file': None}
    if not endpoint:
        return {'endpoint': TRIXD_DEFAULT_ENDPOINT, 'protocol': TRIXD_DEFAULT_PROTOCOL, **where}
    return {'endpoint': endpoint, 'protocol': 'https', 'origin': 'as typed at the prompt', **where}


def _held(cache: str) -> str:
    try:
        with open(cache, encoding='utf-8') as handle:
            return handle.read().strip()
    except (OSError, TypeError, ValueError):
        return ''


def _cached(cache: str, name: str):
    """
    The cached token while its own expiry lies ahead and it was issued to this account,
    else None. trixd decides whether a token is valid; this only saves asking for a new
    one on every call.
    """
    token = _held(cache)
    return token if _issued_to(token, name) else None


def _issued_to(token: str, name: str) -> bool:
    try:
        claims = jwt.decode(token, options={'verify_signature': False, 'verify_exp': True, 'require': ['exp']})
    except jwt.exceptions.PyJWTError:
        return False
    # a source may spell the name in another case than the person typed it
    return bool(name) and str(claims.get('sub')).lower() == name.lower()


def _drop(cache: str) -> None:
    """
    Forget a cached token trixd no longer takes.
    """
    try:
        os.remove(cache)
    except OSError:
        pass


def _keep(cache: str, token: str) -> str:
    """
    Cache a token, readable by its owner only.
    """
    _private(cache, lambda handle: handle.write(token))
    return token


def _private(path: str, write) -> None:
    """
    A file of the person's own: 0600 in a 0700 folder, replaced in one step. A file that
    cannot be written is a refusal with that reason, not the tile's HTTP 500.
    """
    temporary = f'{path}.{os.getpid()}'
    try:
        os.makedirs(os.path.dirname(path), mode=0o700, exist_ok=True)
        with os.fdopen(os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600), 'w',
                       encoding='utf-8') as handle:
            write(handle)
        os.replace(temporary, path)
    except OSError as error:
        raise Refused(f'{path} cannot be written: {error}') from error


def _wants_page(request) -> bool:
    return request.accept_mimetypes.best_match(['application/json', 'text/html']) == 'text/html'


def _form(title: str, where: dict, why: str, username: str = '') -> str:
    known = f"{where['protocol']}://{where['endpoint']}" if where['file'] else ''
    return render_template_string(PAGE, title=title, reason=why, username=username, known=known,
                                  default=TRIXD_DEFAULT_ENDPOINT,
                                  action=url_for('trixd_login'), error_only=False,
                                  tried=tried(where))


def _from_elsewhere(request) -> bool:
    """
    Whether another site made the browser send this post. A browser says so itself, or else
    names the site, which is compared with the host it asked; a post with neither passes.
    """
    site = request.headers.get('Sec-Fetch-Site')
    if site:
        return site != 'same-origin'
    origin = request.headers.get('Origin')
    # the portal's Apache may ask the tile as localhost, and forwards the host the browser asked
    asked = request.headers.get('X-Forwarded-Host', request.host).split(',')[-1].strip()
    return bool(origin) and urlsplit(origin).netloc.lower() != asked.lower()


def login_page(request, title: str):
    """
    The tile's password prompt: the form, and on a post the login itself, which goes back
    to the tile when trixd takes it.
    """
    where = place()
    if request.method != 'POST':
        return _form(title, where, '')
    if _from_elsewhere(request):
        return _form(title, where, ELSEWHERE), 403
    username = request.form.get('username', '').strip()
    if not where['file']:
        where = _typed(request.form.get('endpoint'))
    try:
        login(username, request.form.get('password', ''), where)
    except Refused as refusal:
        # the form names the address this login went to, also one that was typed
        return _form(title, where, str(refusal), username), refusal.status
    return redirect(f'{request.script_root}/')


def refused(request, title: str, refusal: Exception, key: str = 'message'):
    """
    A refusal as the person sees it, never an HTTP 500: the tile's own calls get trixd's
    message under the key their page reads; a page gets the password prompt where logging
    in can help, else the message, with a way to try again when trixd was only busy. Every
    answer names what was tried.
    """
    if not _wants_page(request):
        return jsonify({key: reason(refusal)}), refusal.status
    where = place()
    if not isinstance(refusal, NotLoggedIn):
        # Not answering at all is not a refusal: the tile cannot work without trixd.
        silent = isinstance(refusal, Unanswered) and not isinstance(refusal, Busy)
        return render_template_string(PAGE, title=title, reason=NEEDS_TRIXD if silent else str(refusal),
                                      detail=str(refusal) if silent else '', error_only=True,
                                      again=isinstance(refusal, Unanswered),
                                      tried=tried(where)), refusal.status
    return _form(title, where, str(refusal)), 401


def gate(request, title: str, key: str = 'message'):
    """
    For a before_request: nobody to sign in as yet gets the password prompt, or for the
    tile's own calls the reason; the prompt itself and static files pass.
    """
    if request.endpoint in ('trixd_login', 'static'):
        return None
    where = place()
    if choose(where) == LOGIN:
        return refused(request, title, NotLoggedIn(nobody(where)), key)
    return None


def show_source(html: str, source: str) -> str:
    """
    The page says which trixd account the tile works with, not only its log.
    """
    note = ('<style>.tx-account{padding:.3rem 1rem .6rem;text-align:center;font-size:.8rem;'
            'line-height:1.2rem;color:#666}@media (min-width:1000px){.tx-account{margin-top:-3.625rem;'
            'padding:0;line-height:3.625rem;pointer-events:none}}</style>'
            f'<div class="tx-account">trixd: {escape(describe(source))}</div>')
    return html.replace('</body>', f'{note}</body>', 1)
