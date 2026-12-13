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
Luna's users and usergroups through trixd, as the signed-in person: usergroups with their
members and roles, and the Luna user of a directory person. The same calls the luna command
line makes; Luna decides who may, and what it refuses is shown with its reason.
"""

__author__      = 'Sumit Sharma'
__copyright__   = 'Copyright 2026, Luna2 Project [OOD]'
__license__     = 'GPL'
__version__     = '2.0'
__maintainer__  = 'Sumit Sharma'
__email__       = 'sumit.sharma@clustervision.com'
__status__      = 'Development'

from constant import LUNA_DIRECTORY_SOURCES, LUNA_ROLES
from trixd_client import Declined
from trixd_requests import (
    HalfDone, Invalid, TrixdRequestHandler, get_error_message, named, reason_of, status_of,
)

# Luna answers a change with 201, or 204 when it changed something that was there.
CHANGED = (200, 201, 204)


class NotFromDirectory(Invalid):
    """
    The signed-in person is no directory person to Luna, so Luna users cannot be made for
    directory people in their name; Luna makes each at that person's own first sign-in.
    """


def lunas_own(resp) -> bool:
    """
    Whether Luna itself gave this answer: its errors carry a message. A 404 of trixd's
    own, as with no route to Luna, does not, and says nothing about what was asked for.
    """
    try:
        return 'message' in resp.json()
    except (ValueError, TypeError):
        return False


class LunaAccessHandler():

    roles = LUNA_ROLES

    def __init__(self, trixd: TrixdRequestHandler):
        self.trixd = trixd

    def ask(self, path: str, body: dict = None):
        """
        One call to Luna through trixd: a body is posted, anything else is a GET. A 404
        that is not Luna's own is an error, never an empty answer of Luna's.
        """
        resp = self.trixd.call('GET' if body is None else 'POST', f'luna/{path}', body)
        if resp.status_code == 404 and not lunas_own(resp):
            raise Declined(f'trixd answered 404 on its route to Luna, so Luna was not asked ({path})', 404)
        return resp

    def read(self, path: str, kind: str, gone: str = None):
        """
        One of Luna's answers. Luna answers a listing with nothing in it with 404, which is
        an empty listing; for one object, gone says what the 404 means.
        """
        resp = self.ask(path)
        if resp.status_code == 404:
            if gone:
                raise LookupError(gone)
            return {}
        if resp.status_code != 200:
            raise Declined(f"Error {get_error_message(resp)} while reading {path}, received status code {resp.status_code}", resp.status_code)
        return resp.json()['config'][kind]

    def send(self, path: str, body: dict = None, doing: str = '') -> None:
        """
        One change at Luna: a body is posted, and a path without one is a removal, which
        Luna takes as a GET.
        """
        resp = self.ask(path, body)
        if resp.status_code not in CHANGED:
            raise Declined(f"Error {get_error_message(resp)} while {doing}, received status code {resp.status_code}", resp.status_code)

    def run(self, changes: list) -> None:
        """
        Changes made one at a time, as Luna takes them. Nothing is rolled back, so when one
        fails after others were made, the message says which were made.
        """
        made = []
        for path, body, doing in changes:
            try:
                self.send(path, body, doing)
            except Exception as error:
                if not made:
                    raise
                raise HalfDone(f"{reason_of(error)}. Done before that: {'; '.join(made)}", status_of(error)) from error
            made.append(doing)

    # ── users ───────────────────────────────────────────────────────────

    def luna_users(self) -> list:
        """
        The users Luna knows, by name.
        """
        return sorted(self.read('config/user', 'user'))

    def new_users(self, names) -> list:
        """
        The changes that make Luna users of the names Luna does not know yet, so rights
        can be given to them before their first sign-in. A name must be a person in the
        directory; any other is refused before anything is changed.
        """
        missing = []
        for name in dict.fromkeys(names):
            resp = self.ask(f'config/user/{named(name)}')
            if resp.status_code == 200:
                continue
            if resp.status_code != 404:
                raise Declined(f"Error {get_error_message(resp)} while looking up {name} in Luna, received status code {resp.status_code}", resp.status_code)
            resp = self.trixd.call('GET', f'directory/users/{name}')
            if resp.status_code == 404:
                raise LookupError(f'User {name} is not available: Luna does not know it and the directory has no such person')
            if resp.status_code != 200:
                raise Declined(f"Error {get_error_message(resp)} while looking up {name} in the directory, received status code {resp.status_code}", resp.status_code)
            missing.append(name)
        if not missing:
            return []
        source = self.person_source()
        return [(f'config/user/{name}', {'config': {'user': {name: {'source': source}}}},
                 f'adding {name} to Luna') for name in missing]

    def person_source(self) -> str:
        """
        The source Luna resolves directory people by, as it resolved the signed-in person: a
        Luna user made before a first sign-in has to carry it, or Luna refuses the sign-in.
        """
        source = self.whoami().get('source')
        if source not in LUNA_DIRECTORY_SOURCES:
            raise NotFromDirectory(f'Luna resolves you through {source}, not the directory, so it cannot tell which '
                                   'source a directory person needs; they can be given rights after their first Luna sign-in')
        return source

    def whoami(self) -> dict:
        """
        The signed-in person as Luna knows them.
        """
        resp = self.ask('whoami')
        if resp.status_code != 200:
            raise Declined(f"Error {get_error_message(resp)} while asking Luna who you are, received status code {resp.status_code}", resp.status_code)
        return resp.json()

    def ensure_user(self, name: str) -> str:
        """
        A directory person is made a Luna user, unless Luna knows them already. Where the
        signed-in person is no directory person to Luna, nothing is made and the sentence
        returned says why: Luna makes the user at their first sign-in.
        """
        try:
            self.run(self.new_users([name]))
        except NotFromDirectory as waits:
            return str(waits)
        return ''

    def remove_user(self, name: str) -> str:
        """
        After a person left the directory their Luna user goes too: Luna finds a user by
        name, so a later person of that name would take over what this one held. Nothing
        is returned when Luna has no such user any more, else a sentence saying that it is
        still there and why; the person has left the directory either way. Only a user
        Luna resolves through the directory is removed, never a local one. Luna shows its
        users to its admins only, so anyone else is told that the Luna user stays.
        """
        resp = self.trixd.call('GET', f'luna/config/user/{name}')
        if self.unknown_to_luna(resp, name):
            return ''
        if resp.status_code == 403:
            return (f'Luna still has user {name}, if it had one: you may not look it up or remove it '
                    f'({get_error_message(resp)}, received status code {resp.status_code})')
        if resp.status_code != 200:
            return f'Luna may still have user {name}: {self.not_asked(resp)}'
        source = (resp.json()['config']['user'].get(name) or {}).get('source')
        if source not in LUNA_DIRECTORY_SOURCES:
            return f'Luna still has user {name}: its source is {source}, not the directory, so it is not removed here'
        resp = self.trixd.call('GET', f'luna/config/user/{name}/_delete')
        if resp.status_code in CHANGED or self.unknown_to_luna(resp, name):
            return ''
        if resp.status_code == 404:
            return f'Luna may still have user {name}: {self.not_asked(resp)}'
        return f'Luna still has user {name}: {get_error_message(resp)}, received status code {resp.status_code}'

    @staticmethod
    def unknown_to_luna(resp, name: str) -> bool:
        """
        Luna itself saying it has no such user. Any other 404, as from a trixd that has no
        route to Luna, says nothing about the user.
        """
        return resp.status_code == 404 and get_error_message(resp) == f'User {name} is not available'

    @staticmethod
    def not_asked(resp) -> str:
        """
        Why Luna gave no answer about a user.
        """
        if resp.status_code == 404:
            return 'trixd answered 404 on its route to Luna, so Luna was not asked'
        return f'it could not be looked up, {get_error_message(resp)}, received status code {resp.status_code}'

    # ── usergroups ──────────────────────────────────────────────────────

    def usergroups(self) -> list:
        """
        Every usergroup with its hardware flag, comment and members with their roles.
        """
        return list(self.read('config/usergroup', 'usergroup').values())

    def usergroup(self, name: str) -> dict:
        return self.read(f'config/usergroup/{name}', 'usergroup',
                         f'The usergroup {name} no longer exists. The list has been refreshed.')[name]

    def save_usergroup(self, name: str, data: dict, create: bool = False) -> None:
        """
        Creates the usergroup, or changes what differs in one that is there; one that is
        gone is not created again. Members come and go one at a time, as Luna takes them; a
        member has to be a Luna user, so a directory person who is not one yet is made one.
        """
        try:
            current = self.usergroup(name)
        except LookupError:
            if not create:
                raise
            current = None
        if create and current is not None:
            raise Invalid(f'Usergroup {name} already exists')
        fields = {key: data[key] for key in ('comment', 'hardware')
                  if key in data and (current is None or data[key] != current.get(key))}
        held = current['members'] if current else {}
        wanted = data.get('members', held)
        joining = {user: role for user, role in wanted.items() if held.get(user) != role}
        changes = self.new_users(joining)
        if current is None or fields:
            changes.append((f'config/usergroup/{name}', {'config': {'usergroup': {name: fields}}},
                            f'saving usergroup {name}'))
        changes += [(f'config/usergroup/{name}/members',
                     {'config': {'usergroup': {name: {'username': user, 'role': role}}}},
                     f'giving {user} the role {role} in usergroup {name}')
                    for user, role in joining.items()]
        changes += [(f'config/usergroup/{name}/members/_remove',
                     {'config': {'usergroup': {name: {'username': user}}}},
                     f'taking {user} out of usergroup {name}')
                    for user in held if user not in wanted]
        self.run(changes)

    def delete_usergroup(self, name: str) -> None:
        self.send(f'config/usergroup/{name}/_delete', doing=f'deleting usergroup {name}')
