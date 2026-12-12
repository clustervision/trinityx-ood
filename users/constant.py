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
Constant File for the Luna Web.
"""
__author__      = "Sumit Sharma"
__copyright__   = "Copyright 2026, Luna2 Project [OOD]"
__license__     = "GPL"
__version__     = "2.0"
__maintainer__  = "Sumit Sharma"
__email__       = "sumit.sharma@clustervision.com"
__status__      = "Development"

# trixd: the person's own login and the OnDemand account. Where trixd answers is read from
# these files; with neither readable, the defaults below name trixd on this controller.
TRIXD_PERSON_INI = '~/.trixd/trixd.ini'
TRIXD_PERSON_TOKEN = '~/.trixd/token'
TRIXD_CONFIG_INI = '/trinity/local/ondemand/3.0/config/trixd.ini'
TRIXD_DEFAULT_SOCKET = '/run/trixd/peercred.sock'
TRIXD_DEFAULT_ENDPOINT = 'localhost:7071'
TRIXD_DEFAULT_PROTOCOL = 'http'
TRIXD_TIMEOUT = 10

# The roles a trixd manager gives, lowest first.
TRIXD_ROLES = ('none', 'reader', 'operator', 'manager')

# Luna's own rights, through trixd's route to Luna: the roles a usergroup member holds,
# highest first, and the objects whose owners, usergroups and access the app sets.
LUNA_ROLES = ('admin', 'manager', 'operator', 'reader')
LUNA_OBJECTS = ('node', 'group', 'cluster')
# The sources Luna resolves directory people through. A Luna user made before a first
# sign-in must carry the source Luna would give it, or Luna refuses the sign-in.
LUNA_DIRECTORY_SOURCES = ('pam', 'ldap')
# What Luna shows as the owner of an object nobody owns.
LUNA_NO_OWNER = 'rootus'
