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
Helper Class for the AlertX.
"""
__author__      = "Sumit Sharma"
__copyright__   = "Copyright 2025, TrinityX[AlertX]"
__license__     = "GPL"
__version__     = "2.0"
__maintainer__  = "Sumit Sharma"
__email__       = "sumit.sharma@clustervision.com"
__status__      = "Development"

from time import time
import requests
import urllib3
from flask import url_for
from log import Log

urllib3.disable_warnings()

SCHEME_CACHE_TTL = 600
scheme_cache = {}


class Helper():
    """
    All kind of helper methods.
    """

    def __init__(self):
        """
        Constructor - As of now, nothing have to initialize.
        """
        self.logger = Log.get_logger()


    def detect_protocol(self, host, port, timeout=2):
        """
        Prometheus/Alert Manager TLS is configured independently of the OOD portal
        and the Luna daemon, so probe the port directly instead of assuming either
        scheme applies. Results are cached so pages do not re-probe on every load.
        """
        now = time()
        cached = scheme_cache.get((host, port))
        if cached and cached[1] > now:
            return cached[0]
        try:
            requests.get(f"https://{host}:{port}/", timeout=timeout, verify=False)
            scheme = "https"
        except requests.exceptions.RequestException:
            try:
                requests.get(f"http://{host}:{port}/", timeout=timeout)
                scheme = "http"
            except requests.exceptions.RequestException:
                scheme = "https"
        scheme_cache[(host, port)] = (scheme, now + SCHEME_CACHE_TTL)
        return scheme


    def app_url(self, request=None):
        """
        This method will provide the URL's for the frontend application.
        """
        response = {"PROMQL_URL": "", "APP_URL": ""}
        scheme = request.headers.get('X-Forwarded-Proto', request.scheme)
        full_url = f"{scheme}://{request.host}{request.path}"
        full_url = full_url[:-1]
        full_url_app = f"{full_url}{url_for('home')}"
        APP_URL = full_url_app[:-1]
        hostname = request.host.split(':')[0]
        promql_scheme = self.detect_protocol(hostname, 9090)
        PROMQL_URL = f"{promql_scheme}://{hostname}:9090"
        response['PROMQL_URL'] = PROMQL_URL
        response['APP_URL'] = APP_URL
        return response
