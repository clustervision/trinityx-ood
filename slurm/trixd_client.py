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
Whose account a trixd tile reaches trixd with: trixd's peercred socket, as the signed-in
person; else the person's own trixd login, ~/.trixd/trixd.ini, which holds an address and a
name and no password; else the OnDemand trixd.ini; else a password prompt, which writes the
person's own login. One source is chosen, and a refusal does not fall through to the next.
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

import base64
import http.client
import json
import os
import socket
import stat
import time
from configparser import Error as IniError
from configparser import RawConfigParser

import requests
from flask import jsonify, redirect, render_template_string, url_for
from markupsafe import escape

from constant import (
    TRIXD_CONFIG_INI, TRIXD_DEFAULT_ENDPOINT, TRIXD_DEFAULT_PROTOCOL, TRIXD_DEFAULT_SOCKET,
    TRIXD_DIR, TRIXD_PERSON_INI, TRIXD_TIMEOUT,
)

PEERCRED, PERSON, CONFIG, LOGIN = 'peercred', 'person', 'config', 'login'
NOT_LOGGED_IN = 'You are not logged in to trixd'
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
    {% if again %}<p><a href="">Try again</a></p>{% endif %}
    {% else %}
    <p>Log in to trixd as yourself. Your password is used for this login only and is not
      stored.</p>
    {% if reason %}<p class="reason">{{ reason }}</p>{% endif %}
    <form method="post" action="{{ action }}">
      <label>User name <input name="username" value="{{ username }}" autocomplete="username" required></label>
      <label>Password <input name="password" type="password" autocomplete="current-password" required></label>
      {% if not known %}
      <label>trixd address (host:port, or a URL) <input name="endpoint" placeholder="{{ default }}"></label>
      <p class="hint">Leave it empty for {{ default }}. A host:port is asked over https; type a
        URL to use http.</p>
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
    Where trixd answers and where its peercred socket is: from the person's own trixd ini,
    else the OnDemand one; with neither readable, trixd's defaults on this controller.
    """
    for path in (os.path.expanduser(TRIXD_PERSON_INI), TRIXD_CONFIG_INI):
        parser = _ini(path)
        if parser:
            return {'endpoint': parser.get('API', 'ENDPOINT'),
                    'protocol': parser.get('API', 'PROTOCOL', fallback='https'),
                    'verify': _yes(parser.get('API', 'VERIFY_CERTIFICATE', fallback='no')),
                    'socket': parser.get('API', 'SOCKET', fallback=TRIXD_DEFAULT_SOCKET),
                    'file': path}
    return {'endpoint': TRIXD_DEFAULT_ENDPOINT, 'protocol': TRIXD_DEFAULT_PROTOCOL,
            'verify': False, 'socket': TRIXD_DEFAULT_SOCKET, 'file': None}


def choose(where: dict) -> str:
    """
    The source: peercred, the person's own login, the OnDemand account, else a login.
    """
    if _listening(where['socket']):
        return PEERCRED
    if _ini(os.path.expanduser(TRIXD_PERSON_INI)):
        return PERSON
    if _ini(TRIXD_CONFIG_INI):
        return CONFIG
    return LOGIN


def tried(where: dict) -> str:
    """
    The address and the socket the tile uses and where the address comes from. A site can
    move both, so every failure names them.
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
    return {
        PEERCRED: "your own account, through trixd's peercred socket",
        PERSON: f'your own trixd login ({TRIXD_PERSON_INI})',
        CONFIG: 'the OnDemand trixd account',
        LOGIN: 'nobody yet: not logged in to trixd',
    }[source]


def token_file(source: str) -> str:
    """
    One cache per source, so one account's token is never sent as another's. A cached
    token trixd answers 401 to, as one another controller signed, is dropped by the caller.
    """
    name = {PEERCRED: 'token.peercred', CONFIG: 'token.ondemand'}.get(source, 'token')
    return os.path.join(os.path.expanduser(TRIXD_DIR), name)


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
        The cached token while its expiry lies ahead, else a new one from the source.
        """
        if fresh:
            # trixd no longer takes the cached token: it is dropped, and the order starts
            # again at peercred
            _drop(token_file(self.source))
            self.source = choose(self.where)
        cache = token_file(self.source)
        held = _cached(cache)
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
            # trixd does not renew a login yet: the person logs in again
            raise Refused('trixd no longer takes your login; log in again' if fresh
                          else 'Your trixd login has expired; log in again')
        raise Refused(nobody(self.where))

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
    _keep(token_file(PERSON), token)


def _typed(endpoint: str) -> dict:
    """
    Where the person said trixd answers: host:port over https, or a URL; nothing typed
    means trixd's default on this controller.
    """
    endpoint = (endpoint or '').strip().rstrip('/')
    protocol, _, address = endpoint.rpartition('://')
    where = {'verify': False, 'socket': TRIXD_DEFAULT_SOCKET, 'file': None}
    if not address:
        return {'endpoint': TRIXD_DEFAULT_ENDPOINT, 'protocol': TRIXD_DEFAULT_PROTOCOL, **where}
    return {'endpoint': address, 'protocol': protocol or 'https', 'origin': 'as typed at the prompt', **where}


def _held(cache: str) -> str:
    try:
        with open(cache, encoding='utf-8') as handle:
            return handle.read().strip()
    except (OSError, TypeError, ValueError):
        return ''


def _cached(cache: str):
    """
    The cached token while its own expiry lies ahead, else None. trixd decides whether a
    token is valid; this only saves asking for a new one on every call.
    """
    token = _held(cache)
    try:
        claims = token.split('.')[1]
        claims = json.loads(base64.urlsafe_b64decode(claims + '=' * (-len(claims) % 4)))
        return token if claims['exp'] > time.time() else None
    except (IndexError, KeyError, ValueError, TypeError):
        return None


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
                                  default=f'{TRIXD_DEFAULT_PROTOCOL}://{TRIXD_DEFAULT_ENDPOINT}',
                                  action=url_for('trixd_login'), error_only=False,
                                  tried=tried(where))


def login_page(request, title: str):
    """
    The tile's password prompt: the form, and on a post the login itself, which goes back
    to the tile when trixd takes it.
    """
    where = place()
    if request.method != 'POST':
        return _form(title, where, '')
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
    if isinstance(refusal, Unanswered) or choose(where) in (PEERCRED, CONFIG):
        return render_template_string(PAGE, title=title, reason=str(refusal), error_only=True,
                                      again=isinstance(refusal, Busy),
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
        return refused(request, title, Refused(nobody(where)), key)
    return None


def show_source(html: str, source: str) -> str:
    """
    The page says which trixd account the tile works with, not only its log.
    """
    note = ('<div style="position:fixed;right:.6rem;bottom:.3rem;font:12px system-ui,sans-serif;'
            f'opacity:.7;z-index:9999">trixd: {escape(describe(source))}</div>')
    return html.replace('</body>', f'{note}</body>', 1)
