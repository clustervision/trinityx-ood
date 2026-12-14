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
Constant File for the Luna Web.
"""
__author__      = "Sumit Sharma"
__copyright__   = "Copyright 2022, Luna2 Project [OOD]"
__license__     = "GPL"
__version__     = "2.0"
__maintainer__  = "Sumit Sharma"
__email__       = "sumit.sharma@clustervision.com"
__status__      = "Development"


# Luna, where trixd does not run here: the OnDemand account, and a person's own Luna login
# and token, where the luna command line keeps them; the Luna tiles read the same files.
INI_FILE = '/trinity/local/ondemand/3.0/config/luna.ini'
PERSON_INI_FILE = '~/.luna/luna.ini'
PERSON_TOKEN_FILE = '~/.luna/token'
LUNA_TIMEOUT = 10
CLI_INI_FILE = '/trinity/local/luna/cli/config/luna.ini'
LUNA_DEFAULT_ENDPOINT = 'localhost:7050'
LUNA_DEFAULT_PROTOCOL = 'https'

LICENSE = '/trinity/local/ondemand/3.0/LICENSE.txt'

# trixd: the person's own login and the OnDemand account. Where trixd answers is read from
# these files; with neither readable, the defaults below name trixd on this controller.
TRIXD_PERSON_INI = '~/.trixd/trixd.ini'
TRIXD_PERSON_TOKEN = '~/.trixd/token'
TRIXD_CONFIG_INI = '/trinity/local/ondemand/3.0/config/trixd.ini'
TRIXD_DEFAULT_SOCKET = '/run/trixd/peercred.sock'
TRIXD_DEFAULT_ENDPOINT = 'localhost:7071'
TRIXD_DEFAULT_PROTOCOL = 'http'
TRIXD_TIMEOUT = 10
# How long a connection to trixd may take before the app calls Luna instead.
TRIXD_REACH_TIMEOUT = 2
# A settings save relabels the hardware rule files a batch of nodes per call; each call's
# time limit grows with its nodes.
RELABEL_SECONDS_PER_NODE = 0.1
RELABEL_BATCH_SIZE = 100

LOG_DIR = '/var/log/luna'
TRIX_CONFIG = '/trinity/local/etc/prometheus_server/rules/trix.rules'
ALERT_MANAGER_DIR = '/etc/trinity/passwords/prometheus'
APP_STATE = True # False for Development, True for Production
LOG_FILE = '/var/log/luna/luna2-web.log' if APP_STATE is True else '/tmp/luna2-web-dev.log'
