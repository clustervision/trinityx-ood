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


import requests
from requests import Session
from requests.adapters import HTTPAdapter
import urllib3
from urllib3.util import Retry
from log import Log
import trixd_client


class Rest():
    """
    Luna's Prometheus rules and node data, through trixd's forward to Luna: this tile talks
    to trixd only.
    """

    def __init__(self):
        """
        Constructor - trixd and the account to reach it with, from trixd_client.
        """
        self.logger = Log.get_logger()
        self.errors = []
        self.trixd = trixd_client.Trixd()
        self.daemon = f'{self.trixd.base}/luna'
        self.security = self.trixd.verify
        urllib3.disable_warnings()
        self.session = Session()
        self.retries = Retry(
            total= 60,
            backoff_factor=0.1,
            status_forcelist=[502, 503, 504],
            allowed_methods={'GET', 'POST'},
        )
        self.session.mount('https://', HTTPAdapter(max_retries=self.retries))
        # a token trixd no longer takes is replaced once and the call resent
        self.session.hooks['response'].append(self.trixd.resend_on_401)


    def get_token(self):
        """
        A trixd token for the account trixd_client chose; a refused sign-in is raised.
        """
        return self.trixd.token()


    @staticmethod
    def said(answer) -> str:
        """
        The daemon's own words for an error, whatever content type it sends them with.
        """
        try:
            return answer.json()['message']
        except (ValueError, KeyError, TypeError):
            return answer.text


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
                # a message in place of the data: the page shows it, with the daemon's status
                raise trixd_client.Declined(response_json["message"], max(call.status_code, 400))
            else:
                response = response_json
                status = True
        except (requests.exceptions.ConnectionError, requests.exceptions.Timeout) as error:
            raise trixd_client.Unanswered(f'trixd did not answer: {error}') from error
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
            if http_response.status_code >= 400:
                # refused: the page shows the daemon's reason, with the daemon's status
                raise trixd_client.Declined(self.said(http_response), http_response.status_code)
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
        except (requests.exceptions.ConnectionError, requests.exceptions.Timeout) as error:
            raise trixd_client.Unanswered(f'trixd did not answer: {error}') from error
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
                # a message in place of the data: the page shows it, with the daemon's status
                raise trixd_client.Declined(response_json["message"], max(call.status_code, 400))
            else:
                response = response_json
                status = True
        except (requests.exceptions.ConnectionError, requests.exceptions.Timeout) as error:
            raise trixd_client.Unanswered(f'trixd did not answer: {error}') from error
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
        except (requests.exceptions.ConnectionError, requests.exceptions.Timeout) as error:
            raise trixd_client.Unanswered(f'trixd did not answer: {error}') from error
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
            if http_response.status_code >= 400:
                # refused: the page shows the daemon's reason, with the daemon's status
                raise trixd_client.Declined(self.said(http_response), http_response.status_code)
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
        except (requests.exceptions.ConnectionError, requests.exceptions.Timeout) as error:
            raise trixd_client.Unanswered(f'trixd did not answer: {error}') from error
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
                # a message in place of the data: the page shows it, with the daemon's status
                raise trixd_client.Declined(response_json["message"], max(call.status_code, 400))
            else:
                response = response_json
                status = True
        except (requests.exceptions.ConnectionError, requests.exceptions.Timeout) as error:
            raise trixd_client.Unanswered(f'trixd did not answer: {error}') from error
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
            if http_response.status_code >= 400:
                # refused: the page shows the daemon's reason, with the daemon's status
                raise trixd_client.Declined(self.said(http_response), http_response.status_code)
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
        except (requests.exceptions.ConnectionError, requests.exceptions.Timeout) as error:
            raise trixd_client.Unanswered(f'trixd did not answer: {error}') from error
        except requests.exceptions.JSONDecodeError:
            self.errors.append(f'JSON Decode Error {daemon_url}')
        return status, response

