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
from urllib3.util import Retry
from log import Log
from constant import INI_FILE
import credentials


class Rest():
    """
    The Prometheus rules through Luna's export and import plugins, where trixd does not run
    here; the account is chosen by credentials.py, as the Luna tiles choose it.
    """

    def __init__(self):
        """
        Constructor - Before calling any REST API it will fetch the credentials and endpoint url
        from luna.ini from Luna 2 Daemon.
        """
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
        self.source, self.ini_file, self.token_file = credentials.choose(INI_FILE)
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
            except credentials.Unanswered:
                raise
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
                    credentials.hold(response)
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
        token_data = credentials.held(self.source, self.token_file)
        if token_data:
            try:
                jwt.decode(token_data, options={'verify_signature': False, 'verify_exp': True, 'require': ['exp']})
                response = token_data
            except (jwt.exceptions.DecodeError, jwt.exceptions.MissingRequiredClaimError):
                self.logger.debug('Token Decode Error, Getting New Token.')
                response = self.token()
            except jwt.exceptions.PyJWTError:
                self.logger.debug('Token Expired Or Not Usable, Getting New Token.')
                response = self.token()
        else:
            response = self.token()
        if not response:
            raise credentials.Refused(credentials.reason(self.errors))
        return response


    def get_rules(self):
        """
        This method will call the export API to export the Trinity Rules from the Prometheus Server
        Configuration file via Luna2 Daemon.
        """
        status = False
        response = {}
        headers = {'x-access-tokens': self.get_token()}
        daemon_url = f'{self.daemon}/export/prometheus_rules'
        self.logger.debug(f'GET URL => {daemon_url}')
        try:
            call = self.session.get(url=daemon_url, stream=True, headers=headers, timeout=5, verify=self.security)
            self.logger.info(f'Response {call.content} & HTTP Code {call.status_code}')
            response_json = call.json()
            if 'message' in response_json:
                self.errors.append(response_json["message"])
            else:
                response = response_json
                status = True
        except requests.exceptions.SSLError as ssl_loop_error:
            self.errors.append(f'ERROR :: {ssl_loop_error}')
        except requests.exceptions.ConnectionError:
            self.errors.append(f'Request Timeout while {daemon_url}')
        except requests.exceptions.JSONDecodeError:
            self.errors.append(f'JSON Decode Error {daemon_url}')
        return status, response


    def post_rules(self, data=None):
        """
        This method will call the import API to import the Trinity Rules from the Prometheus Server
        Configuration file via Luna2 Daemon.
        """
        status = 400
        response = ""
        headers = {'x-access-tokens': self.get_token(), 'Content-Type':'application/json'}
        daemon_url = f'{self.daemon}/import/prometheus_rules'
        self.logger.info(f'POST URL => {daemon_url}')
        self.logger.debug(f'POST DATA => {data}')
        try:
            http_response = self.session.post(url=daemon_url, json=data, stream=True, headers=headers, timeout=5, verify=self.security)
            self.logger.info(f'Response {http_response.content} & HTTP Code {http_response.status_code}')
            content_type = http_response.headers.get("Content-Type", "")
            if "application/json" in content_type:
                response_json = http_response.json()
                if 'message' in response_json:
                    response = response_json["message"]
                else:
                    response = http_response.content
            else:
                response = http_response.text
                status = 200
        except requests.exceptions.SSLError as ssl_loop_error:
            self.errors.append(f'ERROR :: {ssl_loop_error}')
        except requests.exceptions.ConnectionError:
            self.errors.append(f'Request Timeout while {daemon_url}')
        except requests.exceptions.JSONDecodeError:
            self.errors.append(f'JSON Decode Error {daemon_url}')
        return status, response


    def get_luna_nodes(self):
        """
        This method will call the export API to export the Trinity Rules from the Prometheus Server
        Configuration file via Luna2 Daemon.
        """
        status = False
        response = {}
        headers = {'x-access-tokens': self.get_token()}
        daemon_url = f'{self.daemon}/config/node'
        self.logger.debug(f'GET URL => {daemon_url}')
        try:
            call = self.session.get(url=daemon_url, stream=True, headers=headers, timeout=5, verify=self.security)
            self.logger.info(f'Response {call.content} & HTTP Code {call.status_code}')
            response_json = call.json()
            if 'message' in response_json:
                self.errors.append(response_json["message"])
            else:
                response = response_json
                status = True
        except requests.exceptions.SSLError as ssl_loop_error:
            self.errors.append(f'ERROR :: {ssl_loop_error}')
        except requests.exceptions.ConnectionError:
            self.errors.append(f'Request Timeout while {daemon_url}')
        except requests.exceptions.JSONDecodeError:
            self.errors.append(f'JSON Decode Error {daemon_url}')
        return status, response


    def get_node_hw(self, nodes: str = '', config: str = 'hasconfig'):
        """
        This method will call the export API to export the Trinity Rules from the Prometheus Server
        Configuration file via Luna2 Daemon.
        """
        status = False
        response = {}
        headers = {'x-access-tokens': self.get_token()}
        daemon_url = f'{self.daemon}/export/prometheus_hw_rules'
        if nodes:
            daemon_url = f'{daemon_url}?{config}={nodes}'
        self.logger.debug(f'GET URL => {daemon_url}')
        # print(f'GET URL => {daemon_url}')
        try:
            call = self.session.get(url=daemon_url, stream=True, headers=headers, timeout=5, verify=self.security)
            self.logger.info(f'Response {call.content} & HTTP Code {call.status_code}')
            # print(f'Response {call.content} & HTTP Code {call.status_code}')
            response_json = call.json()
            # if 'message' in response_json:
            #     self.errors.append(response_json["message"])
            # else:
            #     response = response_json
            #     status = True
            response = response_json
            status = True
        except requests.exceptions.SSLError as ssl_loop_error:
            self.errors.append(f'ERROR :: {ssl_loop_error}')
        except requests.exceptions.ConnectionError:
            self.errors.append(f'Request Timeout while {daemon_url}')
        except requests.exceptions.JSONDecodeError:
            self.errors.append(f'JSON Decode Error {daemon_url}')
        return status, response


    def post_nodes(self, data=None):
        """
        This method will call the import API to import the Trinity Rules from the Prometheus Server
        Configuration file via Luna2 Daemon.
        """
        status = 400
        response = ""
        headers = {'x-access-tokens': self.get_token(), 'Content-Type':'application/json'}
        daemon_url = f'{self.daemon}/import/prometheus_hw_rules'
        self.logger.info(f'POST URL => {daemon_url}')
        self.logger.debug(f'POST DATA => {data}')
        try:
            http_response = self.session.post(url=daemon_url, json=data, stream=True, headers=headers, timeout=5, verify=self.security)
            self.logger.info(f'Response {http_response.content} & HTTP Code {http_response.status_code}')
            content_type = http_response.headers.get("Content-Type", "")
            if "application/json" in content_type:
                response_json = http_response.json()
                if 'message' in response_json:
                    response = response_json["message"]
                else:
                    response = response_json
                    status = 200
            else:
                response = http_response.text
        except requests.exceptions.SSLError as ssl_loop_error:
            self.errors.append(f'ERROR :: {ssl_loop_error}')
        except requests.exceptions.ConnectionError:
            self.errors.append(f'Request Timeout while {daemon_url}')
        except requests.exceptions.JSONDecodeError:
            self.errors.append(f'JSON Decode Error {daemon_url}')
        return status, response


    def get_global_hw(self):
        """
        This method will call the export API to export the Trinity Rules from the Prometheus Server
        Configuration file via Luna2 Daemon.
        """
        status = False
        response = {}
        headers = {'x-access-tokens': self.get_token()}
        daemon_url = f'{self.daemon}/export/prometheus_rules_settings'
        self.logger.debug(f'GET URL => {daemon_url}')
        try:
            call = self.session.get(url=daemon_url, stream=True, headers=headers, timeout=5, verify=self.security)
            self.logger.info(f'Response {call.content} & HTTP Code {call.status_code}')
            response_json = call.json()
            if 'message' in response_json:
                self.errors.append(response_json["message"])
            else:
                response = response_json
                status = True
        except requests.exceptions.SSLError as ssl_loop_error:
            self.errors.append(f'ERROR :: {ssl_loop_error}')
        except requests.exceptions.ConnectionError:
            self.errors.append(f'Request Timeout while {daemon_url}')
        except requests.exceptions.JSONDecodeError:
            self.errors.append(f'JSON Decode Error {daemon_url}')
        return status, response


    def post_global_hw(self, data=None):
        """
        This method will call the import API to import the Trinity Rules from the Prometheus Server
        Configuration file via Luna2 Daemon.
        """
        status = 400
        response = ""
        headers = {'x-access-tokens': self.get_token(), 'Content-Type':'application/json'}
        daemon_url = f'{self.daemon}/import/prometheus_rules_settings'
        self.logger.info(f'POST URL => {daemon_url}')
        self.logger.debug(f'POST DATA => {data}')
        try:
            http_response = self.session.post(url=daemon_url, json=data, stream=True, headers=headers, timeout=5, verify=self.security)
            self.logger.info(f'Response {http_response.content} & HTTP Code {http_response.status_code}')
            content_type = http_response.headers.get("Content-Type", "")
            if "application/json" in content_type:
                response_json = http_response.json()
                if 'message' in response_json:
                    response = response_json["message"]
                else:
                    response = response_json
                    status = 200
            else:
                response = http_response.text
        except requests.exceptions.SSLError as ssl_loop_error:
            self.errors.append(f'ERROR :: {ssl_loop_error}')
        except requests.exceptions.ConnectionError:
            self.errors.append(f'Request Timeout while {daemon_url}')
        except requests.exceptions.JSONDecodeError:
            self.errors.append(f'JSON Decode Error {daemon_url}')
        return status, response

