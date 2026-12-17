#!/usr/bin/env python3
# -*- coding: utf-8 -*-

# This code is part of the TrinityX software suite
# Copyright (C) 2023  ClusterVision Solutions b.v.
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
This is main file. It will create flask object and serve the API's.
"""

__author__      = 'Diego Sonaglia'
__copyright__   = 'Copyright 2022, Luna2 Project[OOD]'
__license__     = 'GPL'
__version__     = '2.0'
__maintainer__  = 'Diego Sonaglia'
__email__       = 'diego.sonaglia@clustervision.com'
__status__      = 'Development'


import datetime
import os
from flask import Flask, jsonify, render_template, request
from luna_access import LunaAccessHandler
from trixd_requests import HalfDone, Invalid, NO_ROLE, TrixdRequestHandler, named, reason_of, status_of
import trixd_client

from base.config import get_configs

CONFIGS = get_configs()
LICENSE = '/trinity/local/ondemand/3.1/LICENSE.txt'
TABLE_CAP = 'User Management'

app = Flask(__name__, static_url_path='/')
# Through trixd only, as the account trixd_client chooses; Luna's rights through its forward.
handler = TrixdRequestHandler()
access = LunaAccessHandler(handler)
fields = {
    'users': { 
        "uid": {"label": "Username"},
        "cn": {"label": "Common Name"},
        "sn": {"label": "Surname"},
        "givenName": {"label": "Given Name"},
        "uidNumber": {"label": "UID"},
        "gidNumber": {"label": "GID"},
        "homeDirectory": {"label": "Home Directory"},
        "loginShell": {"label": "Login Shell"},
        "telephoneNumber": {"label": "Telephone Number"},
        "mail": {"label": "Email"},
        "shadowExpire": {"label": "Password Expire"},
        "shadowLastChange": {"label": "Last Change"},
        "userPassword": {"label": "Password"},
        'memberOf': {"label": "Groups"},
        },
    'groups': {
        'cn': {},
        'gidNumber': {},
        'member' : {},
        }
    }


@app.template_filter('get_names')
def get_name_filter(items):
    return [i['name'] for i in items]

def split_group_members(group):
    """
    Split a group's members into users whose primary group this is (removable
    only by changing the user's primary group or deleting the user) and
    secondary members (removable by editing the user's group list).
    """
    members = group.get('member') or []
    if not members:
        return [], []
    gid = str(group.get('gidNumber'))
    user_gids = {str(u.get('uid')): str(u.get('gidNumber')) for u in handler.list('users')}
    primary = [m for m in members if user_gids.get(m) == gid]
    secondary = [m for m in members if m not in primary]
    return primary, secondary

@app.before_request
def trixd_gate():
    """
    Nobody to sign in to trixd as yet: the password prompt, or for the page's own calls
    the reason.
    """
    return trixd_client.gate(request, TABLE_CAP)


@app.before_request
def name_in_the_address():
    """
    A name from the address goes into a daemon's path as it is, so one that would read
    there as another path is turned down first.
    """
    name = (request.view_args or {}).get('name')
    if name is not None:
        named(name)


@app.route('/login', methods=['GET', 'POST'])
def trixd_login():
    """
    Log in to trixd as yourself.
    """
    return trixd_client.login_page(request, TABLE_CAP)


@app.errorhandler(trixd_client.Refused)
def trixd_refused(refusal):
    """
    trixd turned the sign-in down: the person sees why, never an HTTP 500.
    """
    return trixd_client.refused(request, TABLE_CAP, refusal)


# add a wrapper to all the routes to catch errors
@app.errorhandler(Exception)
def wrap_errors(error):
    """Decorator to wrap errors in a JSON response."""
    if app.debug:
        raise error
    if isinstance(error, LookupError):
        return jsonify({"message": str(error)}), 404
    if isinstance(error, trixd_client.Declined):
        # trixd's or Luna's own answer: its status, not this app's 500
        return jsonify({"message": str(error)}), error.status
    return jsonify({"message": str(error)}), 500


@app.context_processor
def inject_settings():
    return {"CONFIGS": CONFIGS}


@app.route("/")
def index():
    """
    This is main route of application, it will serve index page of the application.
    """
    trixd = trixd_client.Trixd()
    # a refused sign-in shows at once, as the password prompt or trixd's message
    trixd.token()
    return trixd_client.show_source(render_template('index.html', trixd_roles=handler.roles), trixd.source)

@app.route("/users")
def users():
    """
    This is main route of application, it will serve index page of the application.
    """
    users = handler.list('users')
    return users

@app.route("/groups")
def groups():
    """
    This is main route of application, it will serve index page of the application.
    """
    groups = handler.list('groups')
    return groups



@app.route("/modal/<target>/<mode>/<name>")
@app.route("/modal/<target>/<mode>/", defaults={'name': None})
@app.route("/modal/<target>/<mode>", defaults={'name': None})
def modal(target, mode, name):
    """
    This API will get all the users.
    """
    
    if target not in ['users', 'groups']:
        raise Invalid(f'Invalid target {target}, should be either users or groups')
    if mode not in ['create', 'update', 'show', 'delete']:
        raise Invalid(f'Invalid mode {mode}, should be either create, update, show or delete')
    if mode in ['update', 'show', 'delete']:
        if name is None:
            raise Invalid(f'Invalid name {name}, should be a valid name')
        item = handler.get(target, name)
    else:
        item = None
    
    if mode == 'delete':
        primary_members, secondary_members = [], []
        if target == 'groups':
            primary_members, secondary_members = split_group_members(item)
        return render_template('osusers_delete_modal.html',
                            target=target,
                            mode=mode,
                            name=name,
                            item=item,
                            primary_members=primary_members,
                            secondary_members=secondary_members
                            )

    all_users = handler.list('users') if target == 'groups' else None
    all_groups = handler.list('groups') if target == 'users' else None

    return render_template('osusers_modal.html',
                           target=target,
                           mode=mode,
                           name=name,
                           item=item,
                           all_users=all_users,
                           all_groups=all_groups,
                           fields=fields[target])


def unchanged(sent, held) -> bool:
    """
    Whether the form sent back what the directory holds: a list in any order, anything
    else as the text the form shows.
    """
    if isinstance(sent, list):
        return sorted(sent) == sorted(held or [])
    return held is not None and sent == str(held)


def luna_user_left(name: str) -> str:
    """
    The Luna user of a person just deleted from the directory, removed when Luna allows.
    Nothing when it is gone, else a sentence for the message. Never an error: the person
    has left the directory either way.
    """
    try:
        return access.remove_user(name)
    except Exception as error:
        return f'Luna may still have user {name}: Luna was not asked, {reason_of(error)}'


def luna_group_left(name: str) -> str:
    """
    The role Luna gives a group just deleted from the directory, removed when Luna allows:
    a later group of that name would take it over. Nothing when none is left, else a
    sentence for the message. Never an error: the group has left the directory either way.
    """
    try:
        for entry in access.usergroup_map():
            if entry['external_group'] == name:
                access.take_group(name, entry['source'])
    except Exception as error:
        return f'Luna may still give a group named {name} a role: {reason_of(error)}'
    return ''


@app.route("/action/<target>/<name>/_<action>", methods=['GET', 'POST'])
@app.route("/action/<target>/_<action>", defaults={'name': None}, methods=['GET', 'POST'])
def action(target, name, action):
    if target not in ['users', 'groups']:
        raise Invalid(f'Invalid target {target}, should be either users or groups')
    if action not in ['update', 'delete', 'create']:
        raise Invalid(f'Invalid action {action}, should be either update or delete')
    if action in ['update', 'create']:
        data = request.get_json(force=True) or {}
        if target == 'users':
            if 'uid' not in data:
                raise Invalid(f'Invalid data {data}, should contain username')
            else:
                name = data.pop('uid')
            # roles are given on the Roles tab; a form from before that still sends one
            data.pop('role', None)
        if target == 'groups':
            if 'cn' not in data:
                raise Invalid(f'Invalid data {data}, should contain groupname')
            else:
                name = data.pop('cn')
    else:
        data = {}
    named(name)

    data = {k:(v if v != '' else None) for k,v in data.items() if k not in ['shadowLastChange']}
    if action == 'update':
        # only what differs is sent
        old_data = handler.get(target, name)
        data = {key: None if unchanged(value, old_data.get(key)) else value for key, value in data.items()}


    if action == 'delete':
        if target == 'groups':
            group = handler.get(target, name)
            members = group.get('member') or []
            if members:
                return jsonify({"message": f"Group {name} still has members: {', '.join(members)}. "
                                            "Remove the users from the group before deleting it."}), 400
        # the directory and trixd's role first, then Luna's user: Luna finds a user by name,
        # so a later person of that name would take over what this one held. Luna keeping
        # the user does not fail the delete; the message says that it is still there
        half = None
        try:
            handler.delete(target, name)
        except HalfDone as error:
            half = error
        left = luna_user_left(name) if target == 'users' else luna_group_left(name)
        if half:
            raise HalfDone(f'{half}. {left}' if left else str(half), half.status)
        if left:
            return {"message": f'{target[:-1].capitalize()} {name} was deleted. {left}', "warning": True}
        return {"message": f'{target} {name} deleted successfully'}
    if action == 'update':
        handler.update(target, name, data)
        return {"message": f'{target} {name} updated successfully'}
    if action == 'create':
        handler.create(target, name, data)
        return {"message": f'{target} {name} created successfully'}


    return '', 200


def shown(read) -> tuple:
    """
    What a daemon shows the signed-in person, or the reason it refused.
    """
    try:
        return read(), None
    except trixd_client.Declined as refused:
        if refused.status != 403:
            raise
        return None, str(refused)


@app.route("/usergroups")
def usergroups():
    """
    Luna's usergroups, with their members and roles.
    """
    return jsonify(access.manageable())


@app.route("/luna/modal/usergroups/<mode>/<name>")
@app.route("/luna/modal/usergroups/<mode>", defaults={'name': None})
def usergroup_modal(mode, name):
    if mode not in ['create', 'update', 'delete']:
        raise Invalid(f'Invalid mode {mode}, should be either create, update or delete')
    if mode in ['update', 'delete'] and name is None:
        raise Invalid(f'Invalid name {name}, should be a valid name')
    item = access.usergroup(name) if name else None
    if mode == 'delete':
        return render_template('osusers_delete_modal.html', target='usergroups', mode=mode, name=name,
                               item=item, primary_members=[], secondary_members=[])
    mapped, _ = shown(access.usergroup_map)
    return render_template('luna_usergroup_modal.html', mode=mode, name=name, item=item,
                           groups=[entry for entry in mapped or [] if entry['usergroup'] == name])


@app.route("/luna/action/usergroups/<name>/_<action>", methods=['POST'])
@app.route("/luna/action/usergroups/_<action>", defaults={'name': None}, methods=['POST'])
def usergroup_action(name, action):
    if action not in ['create', 'update', 'delete']:
        raise Invalid(f'Invalid action {action}, should be either create, update or delete')
    if action == 'delete':
        access.delete_usergroup(named(name))
        return {"message": f'usergroup {name} deleted successfully'}
    data = request.get_json(force=True) or {}
    name = name or data.pop('name', None)
    if not name:
        raise Invalid('Invalid data, should contain the usergroup name')
    data['comment'] = data.get('comment') or None
    access.save_usergroup(named(name), data, create=(action == 'create'))
    return {"message": f'usergroup {name} {action}d successfully'}


@app.route("/roles")
def roles():
    """
    Who holds a role: a row per Luna membership, a row per directory group Luna gives a
    role, and a row per user with a trixd role or Luna's administrator rights and no
    membership. What a daemon refused is left out and named; with all of it refused the
    answer is the refusals.
    """
    held, no_roles = shown(handler.held_roles)
    usergroups, no_usergroups = shown(access.manageable)
    mapped, no_map = shown(access.usergroup_map)
    administrators, no_administrators = shown(access.administrators)
    refused = [reason for reason in (no_roles, no_usergroups, no_map, no_administrators) if reason]
    if len(refused) == 4:
        raise trixd_client.Declined('; '.join(refused), 403)
    rows = [{'kind': 'user', 'name': user, 'role': role, 'usergroup': usergroup['name']}
            for usergroup in usergroups or [] for user, role in usergroup['members'].items()]
    members = {row['name'] for row in rows}
    # trixd's own accounts hold roles it gives nobody here: not listed, so not changed here
    alone = {user: stored for user, (stored, _) in (held or {}).items()
             if stored in handler.roles and stored != NO_ROLE}
    alone.update({user: alone.get(user, '') for user in sorted(administrators or ())})
    rows += [{'kind': 'user', 'name': user, 'role': role, 'usergroup': ''}
             for user, role in alone.items() if user not in members]
    for row in rows:
        row['administrator'] = row['name'] in (administrators or ())
    rows += [{'kind': 'group', 'name': entry['external_group'], 'role': entry['role'],
              'usergroup': entry['usergroup'], 'source': entry['source']} for entry in mapped or []]
    return {'rows': rows, 'refused': refused}


@app.route("/roles/modal")
def role_modal():
    """
    The form a role is given or changed with; a row of the list arrives as its arguments.
    Names are offered where trixd lists them and typed where it does not.
    """
    users, _ = shown(lambda: handler.list('users'))
    groups, _ = shown(lambda: handler.list('groups'))
    usergroups, no_usergroups = shown(access.manageable)
    return render_template('roles_modal.html', held=request.args, roles=access.roles[::-1],
                           trixd_roles=handler.roles, no_usergroups=no_usergroups,
                           usergroups=[usergroup['name'] for usergroup in usergroups or []],
                           names={'user': users and [user['uid'] for user in users],
                                  'group': groups and [group['cn'] for group in groups]})


def trixd_follows(name: str, given: str = NO_ROLE) -> str:
    """
    Writes the role trixd gets for a user: the highest it has among the role just given
    and the roles the user holds in Luna. Where Luna does not show every usergroup, one
    it hides may hold a higher role, so the trixd role is raised or kept, never lowered;
    the sentence returned says when it was kept for that. A stored role that is not one
    given here belongs to an account of trixd's own and is refused, never written over.
    """
    stored = handler.stored_role(name)
    if stored not in handler.roles:
        raise Invalid(f'The trixd role of {name}, {stored}, is not one given here; it was left as it is')
    usergroups, hidden = shown(access.usergroups)
    held = [usergroup['members'].get(name) for usergroup in usergroups or []] + [given, NO_ROLE]
    role = max((role for role in held if role in handler.roles), key=handler.roles.index)
    if hidden and handler.roles.index(stored) > handler.roles.index(role):
        return f'The trixd role of {name} was left as it is, {stored}: Luna does not show you every usergroup {name} may be in'
    handler.update('users', name, {'role': role}, stored)
    return ''


def both_halves(halves: dict, done: str) -> dict:
    """
    A user's role is written to Luna and to trixd, each tried whatever the other answered.
    Nothing is rolled back, so the message says where it was written and why not elsewhere.
    """
    failed, notes = {}, []
    for daemon, half in halves.items():
        try:
            notes.append(half())
        except Exception as error:
            failed[daemon] = error
    done = '. '.join([done] + [note for note in notes if note])
    if not failed:
        return {"message": done}
    reasons = '. '.join(f'Not written to {daemon}: {reason_of(error)}' for daemon, error in failed.items())
    status = status_of(next(iter(failed.values())))
    if len(failed) == len(halves):
        raise trixd_client.Declined(reasons, status)
    raise HalfDone(f"{done}, in {' and '.join(daemon for daemon in halves if daemon not in failed)} only. {reasons}", status)


@app.route("/roles/action/_<action>", methods=['POST'])
def role_action(action):
    if action not in ['assign', 'remove']:
        raise Invalid(f'Invalid action {action}, should be either assign or remove')
    data = request.get_json(force=True) or {}
    kind, name, usergroup, role = data.get('kind'), named(data.get('name')), data.get('usergroup'), data.get('role')
    if kind not in ['user', 'group']:
        raise Invalid(f'Invalid kind {kind}, should be either user or group')
    if usergroup:
        named(usergroup)
    if action == 'remove':
        if kind == 'group':
            access.take_group(name, data.get('source'))
            return {"message": f'The role of group {name} was removed'}
        halves = {'Luna': lambda: access.take_user(name, usergroup)} if usergroup else {}
        if data.get('administrator') and not usergroup:
            # a row that is the administrator rights alone
            halves['Luna'] = lambda: access.administrator(name, False)
        halves['trixd'] = lambda: trixd_follows(name)
        return both_halves(halves, f'The role of {name} was removed')
    administrator = data.get('administrator') if kind == 'user' else None
    if role not in access.roles and (role or administrator is None):
        raise Invalid(f"Invalid role {role}, should be one of {', '.join(access.roles)}")
    if kind == 'group':
        access.give_group(name, named(usergroup), role, data.get('source'))
        return {"message": f'Group {name} has the role {role} in usergroup {usergroup}'}
    access.in_directory(name)

    def in_luna():
        if role and not usergroup:
            # Luna's own refusal of its usergroups, where that is why none was picked
            access.manageable()
            raise Invalid('No Luna usergroup was picked to hold the role in')
        if role:
            access.give_user(name, usergroup, role, data.get('was'))
        if administrator is not None:
            access.administrator(name, administrator)
    halves = {'Luna': in_luna}
    if role in handler.roles:
        halves['trixd'] = lambda: trixd_follows(name, role)
    return both_halves(halves, f'{name} has the role {role}' if role else f'The Luna administrator rights of {name} were changed')


@app.route('/license', methods=['GET'])
def license_info():
    """Human-readable license page (footer link opens this in a new tab)."""
    response = 'LICENSE Information is not available at this moment.'
    if os.path.isfile(LICENSE) and os.access(LICENSE, os.R_OK):
        with open(LICENSE, 'r', encoding='utf-8') as file_data:
            response = '<br />'.join(file_data.readlines())
    return response

