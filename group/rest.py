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
import requests
from requests import Session
from requests.adapters import HTTPAdapter
import jwt
import urllib3
from flask import url_for
from urllib3.util import Retry
from log import Log
from constant import INI_FILE, TOKEN_FILE
import credentials


class Rest():
    """
    All kind of REST Call methods.
    """

    @staticmethod
    def app_url(request):
        """Base URL for the SPA shell (window.APP_URL). Must run inside a Flask request context."""
        response = {"APP_URL": ""}
        scheme = request.headers.get('X-Forwarded-Proto', request.scheme)
        full_url = f"{scheme}://{request.host}{request.path}"
        full_url = full_url[:-1]
        full_url_app = f"{full_url}{url_for('home')}"
        response["APP_URL"] = full_url_app[:-1]
        return response

    def __init__(self):
        """
        Constructor - Before calling any REST API it will fetch the credentials and endpoint url
        from luna.ini from Luna 2 Daemon.
        """
        self.timeout = 5
        self.logger = Log.get_logger()
        self.get_ini_info()
        self.hooks = {'response': credentials.resend_on_401(self.token, self.errors)}
        self.security = True if self.security.lower() in ['y', 'yes', 'true']  else False
        urllib3.disable_warnings()
        self.session = Session()
        self.retries = Retry(
            total= 60,
            backoff_factor=0.1,
            status_forcelist=[502, 503, 504],
            allowed_methods={'GET', 'POST'},
        )
        self.session.mount('https://', HTTPAdapter(max_retries=self.retries))
        # the calls through this session carry the hook; those made without it are handed it
        self.session.hooks['response'].append(self.hooks['response'])


    def get_ini_info(self):
        """
        This method will get the information from the INI File.
        """
        self.username, self.password, self.daemon, self.secret_key, self.security = "", "", "", "", ""
        self.errors = []
        self.source, self.ini_file, self.token_file = credentials.choose(INI_FILE, TOKEN_FILE)
        if self.source == credentials.LOGIN:
            self.errors.append(credentials.NOT_LOGGED_IN)
            return self.username, self.password, self.daemon, self.secret_key, self.errors, self.security
        file_check = os.path.isfile(self.ini_file)
        read_check = os.access(self.ini_file, os.R_OK)
        if file_check is False:
            self.errors.append(f'Luna Configuration File Not Found. Default Path is : {self.ini_file}')
        if read_check is False:
            self.errors.append('Luna Configuration File is not readable.')
        self.logger.debug(f'INI File => {self.ini_file} READ Check is {read_check}')
        if file_check and read_check:
            parser = RawConfigParser()
            parser.read(self.ini_file)
            if parser.has_section('API'):
                self.username = self.get_option(parser, 'API', 'USERNAME')
                if self.source != credentials.PERSON:
                    # a person's own file holds no password: their token is renewed instead
                    self.password = self.get_option(parser, 'API', 'PASSWORD')
                protocol = self.get_option(parser, 'API', 'PROTOCOL')
                daemon = self.get_option(parser, 'API', 'ENDPOINT')
                self.daemon = f'{protocol}://{daemon}'
                self.security = self.get_option(parser, 'API', 'VERIFY_CERTIFICATE')
            else:
                self.errors.append(f'API section is not found in {self.ini_file}.')
        return self.username, self.password, self.daemon, self.secret_key, self.errors, self.security


    def get_option(self, parser=None, section=None, option=None):
        """
        This method will retrieve the value from the INI
        """
        response = False
        if parser.has_option(section, option):
            response = parser.get(section, option)
        else:
            self.errors.append(f'{option} is not found in {section} section in {self.ini_file}.')
        return response


    def token(self):
        """
        This method will fetch a valid token for further use.
        """
        self.logger.info('Signing in to Luna with %s', credentials.describe(self.source))
        if self.source != credentials.CONFIG:
            # a person's own login keeps no password: the token held is renewed instead
            try:
                return credentials.renew(self.daemon, self.token_file, self.security)
            except credentials.Refused as refusal:
                self.errors.append(str(refusal))
                return False
        response = False
        data = {'username': self.username, 'password': self.password}
        daemon_url = f'{self.daemon}/token'
        self.logger.debug(f'Token URL => {daemon_url}')
        try:
            call = self.session.post(url=daemon_url, json=data, stream=True, timeout=5, verify=self.security)
            self.logger.debug(f'Response {call.content} & HTTP Code {call.status_code}')
            if call.content:
                data = call.json()
                if 'token' in data:
                    response = data['token']
                    with open(self.token_file, 'w', encoding='utf-8') as file_data:
                        file_data.write(response)
                    os.chmod(self.token_file, mode=0o600)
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
        if os.path.isfile(self.token_file):
            with open(self.token_file, 'r', encoding='utf-8') as token:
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
        else:
            response = self.token()
        if not response:
            raise credentials.Refused(credentials.reason(self.errors))
        return response


    def get_data(self, table=None, name=None, data=None):
        """
        This method is based on REST API's GET method.
        It will fetch the records from Luna 2 Daemon
        via REST API's.
        """
        response = {"status": False, "status_code": 500, "content": ""}
        headers = {'x-access-tokens': self.get_token()}
        daemon_url = f'{self.daemon}/config/{table}'
        if name:
            daemon_url = f'{daemon_url}/{name}'
        self.logger.debug(f'GET URL => {daemon_url}')
        try:
            response = requests.get(hooks=self.hooks, url=daemon_url, headers=headers, timeout=self.timeout, verify=self.security)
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



    def get_raw_data(self, table=None, name=None, data=None):
        """
        This method is based on REST API's GET method.
        It will fetch the records from Luna 2 Daemon
        via REST API's.
        """
        response = False
        headers = {'x-access-tokens': self.get_token()}
        daemon_url = f'{self.daemon}/config/{table}'
        if name:
            daemon_url = f'{daemon_url}/{name}'
        self.logger.debug(f'GET URL => {daemon_url}')
        try:
            call = self.session.get(url=daemon_url, params=data, stream=True, headers=headers, timeout=5, verify=self.security)
            self.logger.debug(f'Response {call.content} & HTTP Code {call.status_code}')
            response_json = call.json()
            if 'message' in response_json:
                self.errors.append(response_json["message"])
            else:
                response = response_json
        except requests.exceptions.SSLError as ssl_loop_error:
            self.errors.append(f'ERROR :: {ssl_loop_error}')
        except requests.exceptions.ConnectionError:
            self.errors.append(f'Request Timeout while {daemon_url}')
        except requests.exceptions.JSONDecodeError:
            response = False
        return response


    def post_data(self, table: str="", name: str="", data: dict={}):
        """
        This method is based on REST API's POST method.
        It will post data to Luna 2 Daemon via REST API's.
        And use for creating and updating records.
        """
        response = {"status": False, "status_code": 500, "content": ""}
        headers = {'x-access-tokens': self.get_token(), 'Content-Type':'application/json'}
        daemon_url = f'{self.daemon}/config/{table}'
        if name:
            daemon_url = f'{daemon_url}/{name}'
        self.logger.debug(f'POST URL => {daemon_url}')
        self.logger.debug(f'POST DATA => {data}')
        try:
            response = requests.post(hooks=self.hooks, url=daemon_url, json=data, headers=headers, timeout=self.timeout, verify=self.security)
            self.logger.debug(f'Response {response.content} & HTTP Code {response.status_code}')
            if response.status_code == 201:
                data = response.json()
                response = {"status": True, "status_code": response.status_code, "content": data}
            elif response.status_code == 204:
                response = {"status": True, "status_code": response.status_code, "content": {"message": f"{table.capitalize()} {name} is created/updated successfully."}}
            else:
                data = response.json()
                response = {"status": False, "status_code": response.status_code, "content": data}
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


    def get_delete(self, table: str="", name: str=""):
        """
        This method is based on REST API's GET method.
        It will delete the records from Luna 2 Daemon
        via REST API's.
        """
        response = {"status": False, "status_code": 500, "content": ""}
        headers = {'x-access-tokens': self.get_token()}
        daemon_url = f'{self.daemon}/config/{table}/{name}/_delete'
        self.logger.debug(f'GET URL => {daemon_url}')
        try:
            response = requests.get(hooks=self.hooks, url=daemon_url, headers=headers, timeout=self.timeout, verify=self.security)
            self.logger.debug(f'Response {response.content} & HTTP Code {response.status_code}')
            if 200 <= response.status_code < 300:
                if response.status_code == 204 or not response.content:
                    content = {"message": f"{table.capitalize()} {name} is deleted successfully."}
                else:
                    content = response.json()
                    if not isinstance(content, dict):
                        content = {"message": str(content)}
                response = {"status": True, "status_code": response.status_code, "content": content}
            else:
                data = response.json()
                if isinstance(data, dict) and 'message' in data:
                    self.errors.append(data["message"])
                    response = {"status": False, "status_code": response.status_code, "content": response.json()}
                else:
                    response = {"status": False, "status_code": response.status_code, "content": response.json()}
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


    def post_clone(self, table: str="", name: str="", data: dict={}):
        """
        This method is based on REST API's POST method.
        It will post data to Luna 2 Daemon via REST API's.
        And use for cloning the records.
        """
        response = {"status": False, "status_code": 500, "content": ""}
        headers = {'x-access-tokens': self.get_token(), 'Content-Type':'application/json'}
        daemon_url = f'{self.daemon}/config/{table}/{name}/_clone'
        self.logger.debug(f'Clone URL => {daemon_url}')
        try:
            response = requests.post(hooks=self.hooks, url=daemon_url, json=data, headers=headers, timeout=self.timeout, verify=self.security)
            self.logger.debug(f'Response {response.content} & HTTP Code {response.status_code}')
            if response.status_code == 201:
                data = response.json()
                response = {"status": True, "status_code": response.status_code, "content": data}
            else:
                data = response.json()
                response = {"status": False, "status_code": response.status_code, "content": data}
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


    def get_status(self, table=None, name=None, data=None):
        """
        This method is based on REST API's GET method.
        It will fetch the records from Luna 2 Daemon
        via REST API's.
        """
        response = False
        headers = {'x-access-tokens': self.get_token()}
        daemon_url = f'{self.daemon}/config/{table}'
        if name:
            daemon_url = f'{daemon_url}/{name}'
        self.logger.debug(f'Status URL => {daemon_url}')
        try:
            call = self.session.get(url=daemon_url, params=data, stream=True, headers=headers, timeout=5, verify=self.security)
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
        response = {"status": False, "status_code": 500, "content": ""}
        headers = {'x-access-tokens': self.get_token()}
        daemon_url = f'{self.daemon}/{route}'
        if uri:
            daemon_url = f'{daemon_url}/{uri}'
        self.logger.debug(f'RAW URL => {daemon_url}')
        try:
            response = self.session.get(url=daemon_url, stream=True, headers=headers, timeout=5, verify=self.security)
            self.logger.debug(f'Response {response.content} & HTTP Code {response.status_code}')
            data = response.json()
            if response.status_code == 200:
                response = {"status": True, "status_code": response.status_code, "content": data}
            else:
                response = {"status": False, "status_code": response.status_code, "content": data}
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


    def post_raw(self, route: str="", payload: dict={}):
        """
        This method is based on REST API's GET method.
        It will fetch the records from Luna 2 Daemon
        via REST API's.
        """
        response = {"status": False, "status_code": 500, "content": ""}
        headers = {'x-access-tokens': self.get_token(), 'Content-Type':'application/json'}
        daemon_url = f'{self.daemon}/{route}'
        self.logger.debug(f'Clone URL => {daemon_url}')
        try:
            response = requests.post(hooks=self.hooks, url=daemon_url, json=payload, headers=headers, timeout=self.timeout, verify=self.security)
            self.logger.debug(f'Response {response.content} & HTTP Code {response.status_code}')
            data = response.json()
            if response.status_code == 200:
                response = {"status": True, "status_code": response.status_code, "content": data}
            else:
                response = {"status": False, "status_code": response.status_code, "content": data}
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


    def get_url_data(self, route=None, payload=None):
        """
        This method is based on REST API's GET method.
        It will fetch the records from Luna 2 Daemon
        via REST API's.
        """
        response = False
        try:
            response = self.session.get(url=route, stream=True, data=payload, timeout=5, verify=self.security)
            self.logger.debug(f'Response {response.content} & HTTP Code {response.status_code}')
        except requests.exceptions.SSLError as ssl_loop_error:
            self.errors.append(f'ERROR :: {ssl_loop_error}')
        except requests.exceptions.ConnectionError:
            self.errors.append(f'Request Timeout while {route}')
        return response
