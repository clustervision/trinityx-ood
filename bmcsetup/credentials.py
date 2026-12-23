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
Whose account a Luna tile reaches Luna with, as the luna command line chooses it: the
signed-in person's own login (~/.luna/luna.ini), else the OnDemand luna.ini. One file is
chosen, and a refusal does not fall through to the next. With neither readable the tile
asks the person to log in, as luna access login does, and never stores the password.
Every Luna tile carries the same copy of this file.
"""
__author__      = "Sumit Sharma"
__copyright__   = "Copyright 2026, Luna2 Project [OOD]"
__license__     = "GPL"
__version__     = "2.0"
__maintainer__  = "Sumit Sharma"
__email__       = "sumit.sharma@clustervision.com"
__status__      = "Development"

import os
from configparser import Error as IniError
from configparser import RawConfigParser

import requests
from flask import jsonify, redirect, render_template_string, url_for
from markupsafe import escape

from constant import (
    CLI_INI_FILE, LUNA_DEFAULT_ENDPOINT, LUNA_DEFAULT_PROTOCOL, LUNA_TIMEOUT, PERSON_INI_FILE,
    PERSON_TOKEN_FILE,
)

PERSON, CONFIG, LOGIN = 'person', 'config', 'login'
NOT_LOGGED_IN = 'You are not logged in to Luna'

PAGE = """<!doctype html>
<html lang="en">
  <head>
    <meta charset="UTF-8" />
    <meta name="viewport" content="width=device-width, initial-scale=1.0" />
    <title>{{ title }} :: Luna login</title>
    <link rel="stylesheet" href="{{ url_for('static', filename='index.css') }}">
    <style>
      main { font-family: system-ui, sans-serif; margin: 2rem; max-width: 32rem; }
      p { margin: .6rem 0; }
      code { display: inline; width: auto; height: auto; }
      label { display: block; margin-top: .8rem; }
      input { width: 100%; padding: .4rem; box-sizing: border-box; }
      button { margin-top: 1rem; padding: .4rem 1.2rem; }
      .reason { color: #b00020; }
      .hint { color: #555; font-size: .9rem; }
    </style>
  </head>
  <body>
    {% include "nav.html" %}
    <main>
    <h1>{{ title }}</h1>
    {% if error_only %}
    <p class="reason">{{ reason }}</p>
    {% else %}
    <p>Log in to Luna as yourself, as <code>luna access login</code> does. Your password
      is used for this login only and is not stored.</p>
    {% if reason %}<p class="reason">{{ reason }}</p>{% endif %}
    <form method="post" action="{{ action }}">
      <label>User name <input name="username" value="{{ username }}" autocomplete="username" required></label>
      <label>Password <input name="password" type="password" autocomplete="current-password" required></label>
      {% if known %}
      <p class="hint">Luna: {{ known }}</p>
      {% else %}
      <label>Luna endpoint (host:port) <input name="endpoint" placeholder="{{ default }}"></label>
      <p class="hint">Leave it empty for {{ default }}.</p>
      {% endif %}
      <button type="submit">Log in</button>
    </form>
    {% endif %}
    </main>
  </body>
</html>"""


class Refused(Exception):
    """
    Luna turned the sign-in down, or nobody is logged in; the message says why. status
    is what the tile answers with.
    """
    status = 401


class Unanswered(Refused):
    """
    Luna did not answer at all, which says nothing about the account.
    """
    status = 502


def _readable(path) -> bool:
    return bool(path) and os.path.isfile(path) and os.access(path, os.R_OK)


def choose(config_ini: str) -> tuple:
    """
    (source, ini file, token file): the person's own login first, the OnDemand file
    second, as the luna command line reads them; with neither readable, a login. Only a
    person's own login has a token file; the OnDemand account's token is held in memory.
    """
    person_ini = os.path.expanduser(PERSON_INI_FILE)
    if _readable(person_ini):
        return PERSON, person_ini, os.path.expanduser(PERSON_TOKEN_FILE)
    if _readable(config_ini):
        return CONFIG, config_ini, None
    return LOGIN, None, None


# The OnDemand account's token is held in this process only and never written to a file.
_ondemand_token = ''


def hold(token: str) -> None:
    """
    Keep the OnDemand account's token for this process.
    """
    global _ondemand_token
    _ondemand_token = token


def held(source: str, token_file: str) -> str:
    """
    The token held, '' when there is none: the OnDemand account's from this process, a
    person's own from their file.
    """
    if source == CONFIG:
        return _ondemand_token
    try:
        with open(token_file, encoding='utf-8') as cache:
            return cache.read().strip()
    except (OSError, TypeError):
        return ''


def describe(source: str) -> str:
    """
    Which account the tile uses, in words for its log and its page.
    """
    return {
        PERSON: f'your own Luna login ({PERSON_INI_FILE})',
        CONFIG: "the OnDemand Luna account",
        LOGIN: 'nobody yet: not logged in to Luna',
    }[source]


def reason(errors: list) -> str:
    """
    What went wrong, as one line for the person; Luna's answers can arrive as bytes.
    """
    said = [error.decode('utf-8', 'replace') if isinstance(error, bytes) else str(error)
            for error in errors if error]
    return '; '.join(said) or 'Luna refused the sign-in'


def renew(daemon: str, token_file: str, verify: bool) -> str:
    """
    A person's own login keeps no password: the token held is exchanged at Luna for a new
    one, up to Luna's renewal age, as the luna command line does.
    """
    token = held(PERSON, token_file)
    if not token:
        raise Refused(NOT_LOGGED_IN)
    try:
        answer = requests.post(f'{daemon}/token', json={'token': token}, timeout=LUNA_TIMEOUT,
                               verify=verify).json()
    except (requests.exceptions.RequestException, ValueError) as error:
        raise Unanswered(f'Luna did not answer at {daemon}/token: {error}') from error
    if isinstance(answer, dict) and 'token' in answer:
        keep(token_file, answer['token'])
        return answer['token']
    said = answer.get('message') if isinstance(answer, dict) else None
    raise Refused(f"{said or 'Your Luna login could not be renewed'}; log in again")


def resend_on_401(sign_in, errors: list):
    """
    A requests hook for every call to Luna: Luna refused the token it was sent, so sign in
    once more and resend, as the luna command line does. A call that carries no token, a
    sign-in itself, is left as it is, and so is the answer to the resent call. When the
    sign-in fails, the reason sign_in left in errors is raised.
    """
    def hook(response, *args, **kwargs):
        sent = response.request
        if (response.status_code != 401 or 'x-access-tokens' not in sent.headers
                or getattr(sent, 'resent', False)):
            return None
        token = sign_in()
        if not token:
            raise Refused(reason(errors))
        response.close()
        again = sent.copy()
        again.headers['x-access-tokens'] = token
        again.resent = True
        return requests.Session().send(again, **kwargs)
    return hook


def known_endpoint(config_ini: str):
    """
    (endpoint, protocol, verify) from a readable global luna.ini, so a person need not know
    Luna's address; None when neither the OnDemand nor the command line's file is readable.
    """
    for path in (config_ini, CLI_INI_FILE):
        if not _readable(path):
            continue
        parser = RawConfigParser()
        try:
            parser.read(path, encoding='utf-8')
        except (IniError, UnicodeError):
            continue
        if parser.has_option('API', 'ENDPOINT'):
            return (parser.get('API', 'ENDPOINT'), parser.get('API', 'PROTOCOL', fallback='https'),
                    parser.get('API', 'VERIFY_CERTIFICATE', fallback='no'))
    return None


def login(username: str, password: str, endpoint: tuple) -> None:
    """
    As luna access login: the token is fetched into the person's own cache and their own
    luna.ini is written without the password. When Luna refuses, the file that was there
    stays as it was.
    """
    address, protocol, verify = endpoint
    daemon = f'{protocol}://{address}'
    try:
        answer = requests.post(f'{daemon}/token', json={'username': username, 'password': password},
                               timeout=LUNA_TIMEOUT, verify=_verify(verify))
        body = answer.json()
    except (requests.exceptions.RequestException, ValueError) as error:
        raise Unanswered(f'Luna did not answer at {daemon}/token: {error}') from error
    if not isinstance(body, dict) or 'token' not in body:
        said = body.get('message') if isinstance(body, dict) else None
        raise Refused(said or f'Luna answered {answer.status_code}')
    ini = os.path.expanduser(PERSON_INI_FILE)
    parser = RawConfigParser()
    try:
        # logging in again keeps the person's display preferences
        parser.read(ini, encoding='utf-8')
    except (IniError, UnicodeError):
        parser = RawConfigParser()
    parser['API'] = {'USERNAME': username, 'ENDPOINT': address, 'PROTOCOL': protocol,
                     'VERIFY_CERTIFICATE': verify}
    _private(ini, parser.write)
    keep(os.path.expanduser(PERSON_TOKEN_FILE), body['token'])


def keep(token_file: str, token: str) -> None:
    """
    Cache a token, readable by its owner only.
    """
    _private(token_file, lambda cache: cache.write(token))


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


def _verify(value) -> bool:
    return str(value).lower() in ('y', 'yes', 'true')


def _wants_page(request) -> bool:
    return request.accept_mimetypes.best_match(['application/json', 'text/html']) == 'text/html'


def _form(title: str, config_ini: str, why: str, username: str = '') -> str:
    known = known_endpoint(config_ini)
    return render_template_string(PAGE, title=title, reason=why, username=username,
                                  known=f'{known[1]}://{known[0]}' if known else '',
                                  default=LUNA_DEFAULT_ENDPOINT, action=url_for('luna_login'),
                                  error_only=False)


def login_page(request, title: str, config_ini: str):
    """
    The tile's own luna access login: the form, and on a post the login itself, which goes
    back to the tile when Luna takes it.
    """
    if request.method != 'POST':
        return _form(title, config_ini, '')
    username = request.form.get('username', '').strip()
    known = known_endpoint(config_ini)
    endpoint = known or ((request.form.get('endpoint') or '').strip() or LUNA_DEFAULT_ENDPOINT,
                         LUNA_DEFAULT_PROTOCOL, 'no')
    try:
        login(username, request.form.get('password', ''), endpoint)
    except Refused as refusal:
        return _form(title, config_ini, str(refusal), username), refusal.status
    return redirect(url_for('home'))


def refused(request, title: str, config_ini: str, refusal: Exception):
    """
    A refusal as the person sees it, never an HTTP 500: the tile's own calls get Luna's
    message; a page gets the login form for a person's own login, else the message.
    """
    if not _wants_page(request):
        return jsonify({'message': str(refusal)}), refusal.status
    if choose(config_ini)[0] == CONFIG:
        return render_template_string(PAGE, title=title, reason=str(refusal), error_only=True), refusal.status
    return _form(title, config_ini, str(refusal)), refusal.status


def show_source(html: str, source: str) -> str:
    """
    The page says which Luna account the tile works with, not only its log.
    """
    note = ('<style>.tx-account{padding:.3rem 1rem .6rem;text-align:center;font-size:.8rem;'
            'line-height:1.2rem;color:#666}@media (min-width:1200px){.tx-account{margin-top:-3.625rem;'
            'padding:0;line-height:3.625rem;pointer-events:none}}</style>'
            f'<div class="tx-account">Luna: {escape(describe(source))}</div>')
    return html.replace('</body>', f'{note}</body>', 1)
