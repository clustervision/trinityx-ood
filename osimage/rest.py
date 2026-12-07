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
Microservice Class for the Luna Web.
"""
__author__      = "Sumit Sharma"
__copyright__   = "Copyright 2022, Luna2 Project [OOD]"
__license__     = "GPL"
__version__     = "2.0"
__maintainer__  = "Sumit Sharma"
__email__       = "sumit.sharma@clustervision.com"
__status__      = "Development"


from configparser import RawConfigParser
import os
import logging
import requests
from flask import jsonify, url_for
from requests.adapters import HTTPAdapter
import jwt
import urllib3
from urllib3.util import Retry
from log import Log
from constant import INI_FILE, TOKEN_FILE


class Rest():
    """
    All kind of REST Call methods.
    """

    def __init__(self):
        """
        Constructor - Before calling any REST API it will fetch the credentials and endpoint url
        from luna.ini from Luna 2 Daemon.
        """
        self.timeout = 5
        self.logger = Log.get_logger()
        if self.logger is None:
            # Flask/WSGI code path may not call Log.init_log(); keep API alive with a fallback logger.
            self.logger = logging.getLogger('luna2-web')
        self.get_ini_info()
        self.hooks = {'response': self.resend_on_401}
        self.security = True if self.security.lower() in ['y', 'yes', 'true']  else False
        urllib3.disable_warnings()


    def _request(self, method, url, **kwargs):
        """
        Single exit for daemon HTTP calls. Uses a short-lived Session with the same
        retry policy as the former self.session (502/503/504 on HTTPS).
        """
        kwargs.setdefault('timeout', self.timeout)
        kwargs.setdefault('verify', self.security)
        kwargs.setdefault('hooks', self.hooks)
        retries = Retry(
            total=60,
            backoff_factor=0.1,
            status_forcelist=[502, 503, 504],
            allowed_methods={'GET', 'POST'},
        )
        with requests.Session() as session:
            session.mount('https://', HTTPAdapter(max_retries=retries))
            return session.request(method.upper(), url, **kwargs)


    @staticmethod
    def forward_daemon_response(resp):
        """Map a requests.Response (or falsy) to a Flask response."""
        if resp is False or resp is None:
            return jsonify({"error": "No response from daemon"}), 502
        if not resp.content:
            return '', resp.status_code
        try:
            body = resp.json()
        except ValueError:
            return jsonify({
                "message": "Daemon returned non-JSON body",
                "status_code": resp.status_code,
                "body": (resp.text or "").strip(),
            }), resp.status_code if not resp.ok else 200
        return jsonify(body), resp.status_code


    @staticmethod
    def app_url(request):
        """Base URL for the SPA shell (window.APP_URL). Must run inside a Flask request context."""
        response = {"APP_URL": ""}
        full_url = f"{request.scheme}://{request.host}{request.path}"
        full_url = full_url[:-1]
        full_url_app = f"{full_url}{url_for('home')}"
        response["APP_URL"] = full_url_app[:-1]
        return response


    def get_ini_info(self):
        """
        This method will get the information from the INI File.
        """
        self.username, self.password, self.daemon, self.secret_key, self.security = "", "", "", "", ""
        self.errors = []
        file_check = os.path.isfile(INI_FILE)
        read_check = os.access(INI_FILE, os.R_OK)
        if file_check is False:
            self.errors.append(f'Luna Configuration File Not Found. Default Path is : {INI_FILE}')
        if read_check is False:
            self.errors.append('Luna Configuration File is not readable.')
        self.logger.debug(f'INI File => {INI_FILE} READ Check is {read_check}')
        if file_check and read_check:
            parser = RawConfigParser()
            parser.read(INI_FILE)
            if parser.has_section('API'):
                self.username = self.get_option(parser, 'API', 'USERNAME')
                self.password = self.get_option(parser, 'API', 'PASSWORD')
                protocol = self.get_option(parser, 'API', 'PROTOCOL')
                daemon = self.get_option(parser, 'API', 'ENDPOINT')
                self.daemon = f'{protocol}://{daemon}'
                self.security = self.get_option(parser, 'API', 'VERIFY_CERTIFICATE')
            else:
                self.errors.append(f'API section is not found in {INI_FILE}.')
        return self.username, self.password, self.daemon, self.secret_key, self.errors, self.security


    def get_option(self, parser=None, section=None, option=None):
        """
        This method will retrieve the value from the INI
        """
        response = False
        if parser.has_option(section, option):
            response = parser.get(section, option)
        else:
            self.errors.append(f'{option} is not found in {section} section in {INI_FILE}.')
        return response


    def resend_on_401(self, response, *args, **kwargs):
        """
        A requests hook for every call to Luna: Luna refused the token it was sent, so log in
        once more and resend, as the luna command line does. A call that carries no token,
        the login itself, is left as it is, and so is the answer to the resent call. When
        the login fails too, Luna's 401 stands.
        """
        sent = response.request
        if (response.status_code != 401 or 'x-access-tokens' not in sent.headers
                or getattr(sent, 'resent', False)):
            return None
        token = self.token()
        if not token:
            return None
        response.close()
        again = sent.copy()
        again.headers['x-access-tokens'] = token
        again.resent = True
        return requests.Session().send(again, **kwargs)


    def token(self):
        """
        This method will fetch a valid token for further use.
        """
        response = False
        data = {'username': self.username, 'password': self.password}
        daemon_url = f'{self.daemon}/token'
        self.logger.debug(f'Token URL => {daemon_url}')
        try:
            call = self._request('POST', daemon_url, json=data, stream=True, timeout=5, verify=self.security)
            self.logger.debug(f'Response {call.content} & HTTP Code {call.status_code}')
            if call.content:
                data = call.json()
                if 'token' in data:
                    response = data['token']
                    with open(TOKEN_FILE, 'w', encoding='utf-8') as file_data:
                        file_data.write(response)
                    os.chmod(TOKEN_FILE, mode=0o600)
                elif 'message' in data:
                    self.errors.append(data["message"])
            else:
                self.errors.append(call.content)
        except requests.exceptions.SSLError as ssl_loop_error:
            self.errors.append(f'ERROR :: {ssl_loop_error}')
        except requests.exceptions.ConnectionError:
            self.errors.append(f'Request Timeout while {daemon_url}')
        except requests.exceptions.JSONDecodeError:
            self.errors.append(call.content)
        return response


    def get_token(self):
        """
        This method will fetch a valid token
        for further use.
        """
        response = False
        if os.path.isfile(TOKEN_FILE):
            with open(TOKEN_FILE, 'r', encoding='utf-8') as token:
                token_data = token.read()
            try:
                jwt.decode(token_data, options={'verify_signature': False, 'verify_exp': True, 'require': ['exp']})
                response = token_data
            except (jwt.exceptions.DecodeError, jwt.exceptions.MissingRequiredClaimError):
                self.logger.debug('Token Decode Error, Getting New Token.')
                response = self.token()
            except jwt.exceptions.ExpiredSignatureError:
                self.logger.debug('Expired Signature Error, Getting New Token.')
                response = self.token()
        if response is False:
            response = self.token()
        return response


    def get_data(self, table=None, name=None, data=None):
        """
        This method is based on REST API's GET method.
        It will fetch the records from Luna 2 Daemon
        via REST API's.
        """
        response = {"status": False, "status_code": 500, "content": ""}
        headers = {'x-access-tokens': self.get_token(), 'User-Agent': 'Luna2-web'}
        daemon_url = f'{self.daemon}/config/{table}'
        if name:
            daemon_url = f'{daemon_url}/{name}'
        self.logger.debug(f'GET URL => {daemon_url}')
        try:
            response = self._request('GET', daemon_url, headers=headers, timeout=self.timeout, verify=self.security)
            self.logger.debug(f'Response {response.content} & HTTP Code {response.status_code}')
            data = response.json()
            if isinstance(data, dict) and 'message' in data:
                self.errors.append(data["message"])
                response = {"status": False, "status_code": response.status_code, "content": response.json()}
            else:
                response = {"status": True, "status_code": response.status_code, "content": response.json()}
        except requests.exceptions.SSLError as ssl_loop_error:
            self.errors.append(f'ERROR :: {ssl_loop_error}')
            response = {"status": False, "status_code": 400, "content": f'ERROR :: {ssl_loop_error}'}
        except requests.exceptions.ConnectionError:
            self.errors.append(f'Request Timeout while {daemon_url}')
            response = {"status": False, "status_code": 400, "content": f'Request Timeout while {daemon_url}'}
        except requests.exceptions.JSONDecodeError as json_decode_error:
            self.errors.append(f'ERROR :: {json_decode_error}')
            response = {"status": False, "status_code": 400, "content": f'ERROR :: {json_decode_error}'}
        return response


    # def get_data(self, table=None, name=None, data=None):
    #     """
    #     This method is based on REST API's GET method.
    #     It will fetch the records from Luna 2 Daemon
    #     via REST API's.
    #     """
    #     response = False
    #     headers = {'x-access-tokens': self.get_token(), 'User-Agent': 'Luna2-web'}
    #     daemon_url = f'{self.daemon}/config/{table}'
    #     if name:
    #         daemon_url = f'{daemon_url}/{name}'
    #     self.logger.debug(f'GET URL => {daemon_url}')
    #     try:
    #         call = self._request('GET', daemon_url, params=data, stream=True, headers=headers, timeout=5, verify=self.security)
    #         self.logger.debug(f'Response {call.content} & HTTP Code {call.status_code}')
    #         response_json = call.json()
    #         if 'message' in response_json:
    #             self.errors.append(response_json["message"])
    #         else:
    #             response = response_json
    #     except requests.exceptions.SSLError as ssl_loop_error:
    #         self.errors.append(f'ERROR :: {ssl_loop_error}')
    #     except requests.exceptions.ConnectionError:
    #         self.errors.append(f'Request Timeout while {daemon_url}')
    #     except requests.exceptions.JSONDecodeError:
    #         response = False
    #     return response


    def post_data(self, table=None, name=None, data=None):
        """
        This method is based on REST API's POST method.
        It will post data to Luna 2 Daemon via REST API's.
        And use for creating and updating records.
        """
        response = False
        headers = {'x-access-tokens': self.get_token(), 'Content-Type':'application/json', 'User-Agent': 'Luna2-web'}
        daemon_url = f'{self.daemon}/config/{table}'
        if name:
            daemon_url = f'{daemon_url}/{name}'
        self.logger.debug(f'POST URL => {daemon_url}')
        self.logger.debug(f'POST DATA => {data}')
        try:
            response = self._request('POST', daemon_url, json=data, stream=True, headers=headers, timeout=5, verify=self.security)
            self.logger.debug(f'Response {response.content} & HTTP Code {response.status_code}')
        except requests.exceptions.SSLError as ssl_loop_error:
            self.errors.append(f'ERROR :: {ssl_loop_error}')
        except requests.exceptions.ConnectionError:
            self.errors.append(f'Request Timeout while {daemon_url}')
        return response


    def get_delete(self, table=None, name=None):
        """
        This method is based on REST API's GET method.
        It will delete the records from Luna 2 Daemon
        via REST API's.
        """
        response = False
        headers = {'x-access-tokens': self.get_token(), 'User-Agent': 'Luna2-web'}
        daemon_url = f'{self.daemon}/config/{table}/{name}/_delete'
        self.logger.debug(f'GET URL => {daemon_url}')
        try:
            response = self._request('GET', daemon_url, stream=True, headers=headers, timeout=5, verify=self.security)
            self.logger.debug(f'Response {response.content} & HTTP Code {response.status_code}')
        except requests.exceptions.SSLError as ssl_loop_error:
            self.errors.append(f'ERROR :: {ssl_loop_error}')
        except requests.exceptions.ConnectionError:
            self.errors.append(f'Request Timeout while {daemon_url}')
        return response


    def post_clone(self, table=None, name=None, data=None):
        """
        This method is based on REST API's POST method.
        It will post data to Luna 2 Daemon via REST API's.
        And use for cloning the records.
        """
        response = False
        headers = {'x-access-tokens': self.get_token(), 'Content-Type':'application/json', 'User-Agent': 'Luna2-web'}
        daemon_url = f'{self.daemon}/config/{table}/{name}/_clone'
        self.logger.debug(f'Clone URL => {daemon_url}')
        try:
            response = self._request('POST', daemon_url, json=data, stream=True, headers=headers, timeout=5, verify=self.security)
            self.logger.debug(f'Response {response.content} & HTTP Code {response.status_code}')
        except requests.exceptions.SSLError as ssl_loop_error:
            self.errors.append(f'ERROR :: {ssl_loop_error}')
        except requests.exceptions.ConnectionError:
            self.errors.append(f'Request Timeout while {daemon_url}')
        return response


    def get_status(self, table=None, name=None, data=None):
        """
        This method is based on REST API's GET method.
        It will fetch the records from Luna 2 Daemon
        via REST API's.
        """
        response = False
        headers = {'x-access-tokens': self.get_token(), 'User-Agent': 'Luna2-web'}
        daemon_url = f'{self.daemon}/config/{table}'
        if name:
            daemon_url = f'{daemon_url}/{name}'
        self.logger.debug(f'Status URL => {daemon_url}')
        try:
            call = self._request('GET', daemon_url, params=data, stream=True, headers=headers, timeout=5, verify=self.security)
            self.logger.debug(f'Response {call.content} & HTTP Code {call.status_code}')
            response = call.status_code
        except requests.exceptions.SSLError as ssl_loop_error:
            self.errors.append(f'ERROR :: {ssl_loop_error}')
        except requests.exceptions.ConnectionError:
            self.errors.append(f'Request Timeout while {daemon_url}')
        return response


    def get_raw(self, route=None, uri=None):
        """
        This method is based on REST API's GET method.
        It will fetch the records from Luna 2 Daemon
        via REST API's.
        """
        response = False
        headers = {'x-access-tokens': self.get_token(), 'User-Agent': 'Luna2-web'}
        daemon_url = f'{self.daemon}/{route}'
        if uri:
            daemon_url = f'{daemon_url}/{uri}'
        self.logger.debug(f'RAW URL => {daemon_url}')
        try:
            response = self._request('GET', daemon_url, stream=True, headers=headers, timeout=5, verify=self.security)
            self.logger.debug(f'Response {response.content} & HTTP Code {response.status_code}')
        except requests.exceptions.SSLError as ssl_loop_error:
            self.errors.append(f'ERROR :: {ssl_loop_error}')
        except requests.exceptions.ConnectionError:
            self.errors.append(f'Request Timeout while {daemon_url}')
        return response


    def post_raw(self, route=None, payload=None):
        """
        This method is based on REST API's GET method.
        It will fetch the records from Luna 2 Daemon
        via REST API's.
        """
        response = False
        headers = {'x-access-tokens': self.get_token(), 'Content-Type':'application/json', 'User-Agent': 'Luna2-web'}
        daemon_url = f'{self.daemon}/{route}'
        self.logger.debug(f'Clone URL => {daemon_url}')
        try:
            response = self._request('POST', daemon_url, json=payload, stream=True, headers=headers, timeout=5, verify=self.security)
            self.logger.debug(f'Response {response.content} & HTTP Code {response.status_code}')
        except requests.exceptions.SSLError as ssl_loop_error:
            self.errors.append(f'ERROR :: {ssl_loop_error}')
        except requests.exceptions.ConnectionError:
            self.errors.append(f'Request Timeout while {daemon_url}')
        return response


    def get_url_data(self, route=None, payload=None):
        """
        This method is based on REST API's GET method.
        It will fetch the records from Luna 2 Daemon
        via REST API's.
        """
        response = False
        try:
            response = self._request('GET', route, stream=True, data=payload, timeout=5, verify=self.security)
            self.logger.debug(f'Response {response.content} & HTTP Code {response.status_code}')
        except requests.exceptions.SSLError as ssl_loop_error:
            self.errors.append(f'ERROR :: {ssl_loop_error}')
        except requests.exceptions.ConnectionError:
            self.errors.append(f'Request Timeout while {route}')
        return response
