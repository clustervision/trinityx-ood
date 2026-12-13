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
Users and groups through trixd, as the signed-in person; trixd decides what they may do.
"""

import trixd_client
from constant import TRIXD_ROLES
from trixd_client import Declined

# The form's LDAP names, as trixd's directory routes take them.
FIELDS = {
    'users': {
        'uidNumber': 'uid', 'gidNumber': 'gid', 'loginShell': 'shell', 'homeDirectory': 'home',
        'mail': 'mail', 'telephoneNumber': 'phone', 'cn': 'commonname', 'sn': 'surname',
        'givenName': 'givenname', 'shadowExpire': 'expiry', 'memberOf': 'groups',
        'userPassword': 'password',
    },
    'groups': {'gidNumber': 'gid', 'member': 'members'},
}
NUMBERS = ('uid', 'gid', 'expiry')
NAMED = {'users': 'username', 'groups': 'groupname'}
NO_ROLE = TRIXD_ROLES[0]
# What would make a name read as another path in a daemon's address.
NOT_IN_A_NAME = '/?#%'


def get_error_message(resp):
    """
    Extract the daemon's message field from an error response, so alerts show
    one readable sentence instead of the raw JSON body.
    """
    try:
        return resp.json()['message']
    except (ValueError, KeyError, TypeError):
        return resp.text


def status_of(error: Exception) -> int:
    """
    The status a step that failed is answered with: the daemon's own where a daemon
    answered, that of a sign-in trixd did not take or did not answer, else the tile's 500.
    """
    return getattr(error, 'status', 500)


def reason_of(error: Exception) -> str:
    """
    A step that failed in words: where trixd took no sign-in or gave no answer, with the
    address and the socket that were tried.
    """
    return trixd_client.reason(error) if isinstance(error, trixd_client.Refused) else str(error)


class HalfDone(Declined):
    """
    A change of several steps stopped after the first were made; nothing is rolled back,
    so the message says what was done. The status is that of the step that stopped it.
    """


class Invalid(Declined):
    """
    The app's own check turned the request down before a daemon was changed: a bad
    request, not this app's HTTP 500.
    """

    def __init__(self, message: str):
        super().__init__(message, 400)


def named(name) -> str:
    """
    A name as it goes into a daemon's path. Luna removes on a GET, so a name that would
    read there as another path is turned down before anything is asked.
    """
    if not isinstance(name, str) or name in ('', '.', '..') or any(char in name for char in NOT_IN_A_NAME):
        raise Invalid(f'Invalid name {name}, should be a valid name')
    return name


class TrixdRequestHandler():

    roles = TRIXD_ROLES

    def call(self, method: str, path: str, body: dict = None):
        """
        One call to trixd as the account trixd_client chooses, a token trixd no longer
        takes replaced once. A refused sign-in is raised as trixd_client.Refused.
        """
        return trixd_client.Trixd().call(method, path, body)

    def then(self, done: str, method: str, path: str, body: dict = None):
        """
        A step after one that was made. Nothing is rolled back, so when trixd gives no
        answer to it the message still says what was done.
        """
        try:
            return self.call(method, path, body)
        except trixd_client.Refused as error:
            if not done:
                raise
            raise HalfDone(f'{done}, but the next step failed: {reason_of(error)}', status_of(error)) from error

    def held_roles(self) -> dict:
        """
        For each user trixd lists: the role stored for them, and the role trixd applies,
        the higher of that and what GROUP_ROLES gives their groups. A trixd that does not
        say which role it applies leaves that one empty.
        """
        resp = self.call('GET', 'identity/users')
        if resp.status_code != 200:
            raise Declined(f"Error {get_error_message(resp)} while listing roles, received status code {resp.status_code}", resp.status_code)
        return {user['name']: (user['role'], user.get('effective'))
                for user in resp.json()['users']}

    def stored_role(self, name: str) -> str:
        """
        The role trixd stores under a name, read before a change is made so that a failure
        to read it leaves nothing half done.
        """
        return self.held_roles().get(name, (NO_ROLE,))[0]

    @staticmethod
    def _with_roles(user: dict, name: str, roles: dict) -> dict:
        user['role'], user['effective'] = roles.get(name, (NO_ROLE, NO_ROLE))
        return user

    def list(self, target: str) -> list:
        """
        This method will get all the groups/users from the directory.
        """
        resp = self.call('GET', f'directory/{target}')
        if resp.status_code != 200:
            raise Declined(f"Error {get_error_message(resp)} while listing {target}, received status code {resp.status_code}", resp.status_code)
        data = resp.json()
        if target == 'users':
            roles = self.held_roles()
            data = [self._with_roles(user, user.get('uid'), roles) for user in data]
        return data

    def get(self, target: str, name: str) -> dict:
        """
        This method will get the group/user from the directory.
        """
        resp = self.call('GET', f'directory/{target}/{name}')
        if resp.status_code == 404:
            raise LookupError(f"The {target[:-1]} {name} no longer exists. The list has been refreshed.")
        if resp.status_code != 200:
            raise Declined(f"Error {get_error_message(resp)} while getting {target}, received status code {resp.status_code}", resp.status_code)
        item = resp.json()
        if target == 'users':
            self._with_roles(item, name, self.held_roles())
        return item

    def delete(self, target: str, name: str) -> None:
        """
        This method will delete the group/user from the directory. A deleted user's role
        goes too, so a later user of the same name does not inherit it.
        """
        resp = self.call('DELETE', f'directory/{target}/{name}')
        if resp.status_code != 200:
            raise Declined(f"Error {get_error_message(resp)} while deleting {target}, received status code {resp.status_code}", resp.status_code)
        if target == 'users':
            resp = self.then(f'User {name} was deleted from the directory', 'DELETE', f'identity/users/{name}')
            if resp.status_code not in (200, 404):
                raise HalfDone(f"User {name} was deleted from the directory, but its trixd role was not removed: "
                               f"{get_error_message(resp)}, received status code {resp.status_code}", resp.status_code)

    def create(self, target: str, name: str, data: dict) -> None:
        """
        A new user or group. trixd refuses a name that is taken, so nothing is overwritten.
        A user's role is given after it, through trixd's own users; that also replaces a
        role still stored under the name, which the new user would otherwise take over.
        """
        role = data.get('role') if target == 'users' else None
        stored = self.stored_role(name) if role is not None else None
        resp = self.call('POST', f'directory/{target}', {NAMED[target]: name, **self._body(target, data)})
        if resp.status_code not in (200, 201):
            raise Declined(f"Error {get_error_message(resp)} while creating {target[:-1]} {name}, received status code {resp.status_code}", resp.status_code)
        if role != stored:
            self._give_role(name, role, f'User {name} was created')

    def update(self, target: str, name: str, data: dict, stored: str = None) -> None:
        """
        Changes what was sent on a user or group that is there; a name that is gone is not
        created again. A user's role is given through trixd's own users. stored is the
        user's role when the caller has read it, so trixd's users are not listed again.
        """
        body = self._body(target, data)
        role = data.get('role') if target == 'users' else None
        if role is not None and stored is None:
            stored = self.stored_role(name)
        if body:
            resp = self.call('PATCH', f'directory/{target}/{name}', body)
            if resp.status_code == 404:
                raise LookupError(f"The {target[:-1]} {name} no longer exists. The list has been refreshed.")
            if resp.status_code != 200:
                raise Declined(f"Error {get_error_message(resp)} while updating {target}, received status code {resp.status_code}", resp.status_code)
        if role is not None and role != stored:
            self._give_role(name, role, f'User {name} was changed' if body else '')

    @staticmethod
    def _body(target: str, data: dict) -> dict:
        """
        The form's fields that were sent, under trixd's names.
        """
        body = {}
        for field, value in data.items():
            if value is None or field not in FIELDS[target]:
                continue
            sent = FIELDS[target][field]
            if sent in NUMBERS:
                try:
                    value = int(str(value))
                except ValueError:
                    raise Invalid(f"{field} should be a number, not {value}") from None
            body[sent] = value
        return body

    def _give_role(self, name: str, role: str, done: str) -> None:
        """
        The role trixd stores for a user. When the directory change before it was made and
        this is refused, the message says so.
        """
        resp = self.then(done, 'PUT', f'identity/users/{name}', {'role': role})
        if resp.status_code == 200:
            return
        failure = f"{get_error_message(resp)}, received status code {resp.status_code}"
        if done:
            raise HalfDone(f"{done}, but the role {role} was not given: {failure}", resp.status_code)
        raise Declined(f"Error {failure} while giving {name} the role {role}", resp.status_code)
