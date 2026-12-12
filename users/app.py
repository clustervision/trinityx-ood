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
from luna_access import LunaAccessHandler, owner_names, split_names
from trixd_requests import HalfDone, Invalid, TrixdRequestHandler, named, reason_of, status_of
import trixd_client

from base.config import get_configs

CONFIGS = get_configs()
LICENSE = '/trinity/local/ondemand/3.0/LICENSE.txt'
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
        'role': {"label": "trixd role"},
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
    return trixd_client.show_source(render_template('index.html'), trixd.source)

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
                           roles=handler.roles,
                           fields=fields[target])


def unchanged(sent, held) -> bool:
    """
    Whether the form sent back what the directory holds: a list in any order, anything
    else as the text the form shows.
    """
    if isinstance(sent, list):
        return sorted(sent) == sorted(held or [])
    return held is not None and sent == str(held)


def luna_user_made(name: str) -> tuple:
    """
    The Luna user of a person just created in the directory. Nothing when Luna has it,
    else why not, with the status that goes out with: 200 where nothing is wrong and Luna
    makes the user itself at the person's first sign-in.
    """
    try:
        waits = access.ensure_user(name)
    except Exception as error:
        return f'{name} is not a Luna user yet: {reason_of(error)}', status_of(error)
    return (f'{name} is not a Luna user yet: {waits}' if waits else ''), 200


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
        left = luna_user_left(name) if target == 'users' else ''
        if half:
            raise HalfDone(f'{half}. {left}' if left else str(half), half.status)
        if left:
            return {"message": f'User {name} was deleted. {left}', "warning": True}
        return {"message": f'{target} {name} deleted successfully'}
    if action == 'update':
        handler.update(target, name, data, old_data.get('role'))
        return {"message": f'{target} {name} updated successfully'}
    if action == 'create':
        # the directory first, so Luna is never given a name the directory does not have;
        # a role that was not given does not keep the new person out of Luna
        half = None
        try:
            handler.create(target, name, data)
        except HalfDone as error:
            half = error
        left, status = luna_user_made(name) if target == 'users' else ('', 200)
        if half:
            raise HalfDone(f'{half}. {left}' if left else str(half), half.status)
        if status != 200:
            raise HalfDone(f'User {name} was created, but {left}', status)
        if left:
            return {"message": f'User {name} was created. {left}', "warning": True}
        return {"message": f'{target} {name} created successfully'}


    return '', 200


def person_names() -> list:
    """
    Everyone a right can be given to: the directory's people and Luna's own users.
    """
    return sorted({user['uid'] for user in handler.list('users')} | set(access.luna_users()))


def offered(listing, known) -> tuple:
    """
    What a form offers: the list where the signed-in person may read it, else what is known
    without it. Luna lets an owner change an object without showing them every user.
    """
    try:
        return listing(), False
    except trixd_client.Declined as refusal:
        if refusal.status != 403:
            raise
        return sorted(known()), True


@app.route("/usergroups")
def usergroups():
    """
    Luna's usergroups, with their members and roles.
    """
    return jsonify(access.usergroups())


@app.route("/access/<kind>")
def access_objects(kind):
    """
    One page of the nodes, the groups or the cluster with their owners, usergroups and
    access, as the table asks for it: page, size and the name typed into its filter.
    """
    return jsonify(access.access_page(kind, request.args.get('page', 1, type=int),
                                      request.args.get('size', 20, type=int),
                                      request.args.get('filter[0][value]', '')))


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
    return render_template('luna_usergroup_modal.html', mode=mode, name=name, item=item,
                           candidates=person_names(), roles=access.roles)


@app.route("/luna/modal/access/<kind>/<name>")
def access_modal(kind, name):
    item = access.access_object(kind, name)
    owners, usergroups = owner_names(item.get('owners')), split_names(item.get('usergroups'))
    candidates, few_people = offered(person_names, lambda: {*owners, access.whoami()['user']})
    all_usergroups, few_usergroups = offered(
        lambda: [usergroup['name'] for usergroup in access.usergroups()],
        lambda: {*usergroups, *(access.whoami().get('usergroups') or {})})
    return render_template('luna_access_modal.html', kind=kind, name=name, owners=owners, usergroups=usergroups,
                           access_mode=item.get('access') or '', candidates=candidates,
                           all_usergroups=all_usergroups, limited=few_people or few_usergroups)


@app.route("/luna/modal/holds/<target>/<name>")
def holds_modal(target, name):
    """
    What a user or a usergroup holds, as Luna judges it.
    """
    if target == 'users':
        held = access.user_holds(name)
    elif target == 'usergroups':
        held = access.usergroup_holds(name)
    else:
        raise Invalid(f'Invalid target {target}, should be either users or usergroups')
    return render_template('luna_holds_modal.html', target=target, name=name, held=held, roles=access.roles)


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


@app.route("/luna/action/access/<kind>/<name>/_update", methods=['POST'])
def access_action(kind, name):
    access.save_access(kind, name, request.get_json(force=True) or {})
    return {"message": f'{kind} {name} updated successfully'}


@app.route('/license', methods=['GET'])
def license_info():
    """Human-readable license page (footer link opens this in a new tab)."""
    response = 'LICENSE Information is not available at this moment.'
    if os.path.isfile(LICENSE) and os.access(LICENSE, os.R_OK):
        with open(LICENSE, 'r', encoding='utf-8') as file_data:
            response = '<br />'.join(file_data.readlines())
    return response

