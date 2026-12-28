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


from urllib.parse import quote
import requests
from requests import Session
from requests.adapters import HTTPAdapter
import urllib3
from urllib3.util import Retry
from log import Log
import trixd_client
from constant import RELABEL_SECONDS_PER_NODE, TRIXD_TIMEOUT


class Rest():
    """
    The Prometheus rules from trixd's prometheus plugin, and Luna's nodes through trixd's
    forward to Luna. The page keeps the shapes Luna's export and import plugins answered,
    so the rules are translated here.
    """

    def __init__(self):
        """
        Constructor - trixd and the account to reach it with, from trixd_client.
        """
        self.logger = Log.get_logger()
        self.errors = []
        self.trixd = trixd_client.Trixd()
        self.daemon = f'{self.trixd.base}/luna'
        self.prometheus = f'{self.trixd.base}/prometheus'
        self.alertmanager = f'{self.trixd.base}/alertmanager'
        self.security = self.trixd.verify
        urllib3.disable_warnings()
        self.session = Session()
        # trixd's own refusals are shown at once: only a read is asked again, briefly, and
        # the last answer reaches the page with trixd's message
        trixd_retries = Retry(
            total=2, connect=0, read=0, backoff_factor=0.5, status_forcelist=[503, 504], allowed_methods={'GET'},
            raise_on_status=False, respect_retry_after_header=False)
        for mount in (self.prometheus, self.daemon, self.alertmanager):
            self.session.mount(mount, HTTPAdapter(max_retries=trixd_retries))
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


    @staticmethod
    def as_one_group(document: dict) -> dict:
        """
        trixd's rules as the page reads them: one group, each rule labelled with its
        category; a rule without one takes it from the file its group is written to.
        """
        rules = []
        for group in document.get('groups') or []:
            category = 'service' if str(group.get('name', '')).startswith('service') else 'generic'
            for rule in group.get('rules') or []:
                labels = rule.get('labels') or {}
                rules.append({**rule, 'labels': {'category': category, **labels}})
        return {'groups': [{'name': 'trinityx', 'rules': rules}]}


    @staticmethod
    def by_category(data: dict) -> dict:
        """
        The page's one group as trixd writes it: groups named service* go to the service
        rule file, the others to the generic one.
        """
        generic, service = [], []
        for group in (data or {}).get('groups') or []:
            for rule in group.get('rules') or []:
                is_service = (rule.get('labels') or {}).get('category') == 'service'
                (service if is_service else generic).append(rule)
        groups = [{'name': 'trinityx', 'rules': generic}, {'name': 'service_trinityx', 'rules': service}]
        return {'groups': [group for group in groups if group['rules']]}


    def get_rules(self):
        """
        The generic and service rules, from trixd.
        """
        status = False
        response = {}
        headers = {'x-access-tokens': self.get_token()}
        daemon_url = f'{self.prometheus}/rules'
        self.logger.debug(f'GET URL => {daemon_url}')
        try:
            call = self.session.get(url=daemon_url, stream=True, headers=headers, timeout=TRIXD_TIMEOUT, verify=self.security)
            self.logger.info(f'Response {call.content} & HTTP Code {call.status_code}')
            response_json = call.json()
            if 'message' in response_json:
                # a message in place of the data: the page shows it, with the daemon's status
                raise trixd_client.Declined(response_json["message"], max(call.status_code, 400))
            else:
                response = self.as_one_group(response_json)
                status = True
        except (requests.exceptions.ConnectionError, requests.exceptions.Timeout) as error:
            raise trixd_client.Unanswered(f'trixd did not answer: {error}') from error
        except requests.exceptions.JSONDecodeError:
            self.errors.append(f'JSON Decode Error {daemon_url}')
        return status, response


    def post_rules(self, data=None):
        """
        Replace the generic and service rules in trixd, which writes both rule files and
        reloads Prometheus.
        """
        headers = {'x-access-tokens': self.get_token(), 'Content-Type':'application/json'}
        daemon_url = f'{self.prometheus}/rules'
        self.logger.info(f'PATCH URL => {daemon_url}')
        self.logger.debug(f'PATCH DATA => {data}')
        try:
            http_response = self.session.patch(url=daemon_url, json=self.by_category(data), headers=headers, timeout=TRIXD_TIMEOUT, verify=self.security)
            self.logger.info(f'Response {http_response.content} & HTTP Code {http_response.status_code}')
            if http_response.status_code >= 400:
                # refused: the page shows the daemon's reason, with the daemon's status
                raise trixd_client.Declined(self.said(http_response), http_response.status_code)
        except (requests.exceptions.ConnectionError, requests.exceptions.Timeout) as error:
            raise trixd_client.Unanswered(f'trixd did not answer: {error}') from error
        return 200, 'The rules are saved and Prometheus has reloaded them.'


    def alertmanager_call(self, method: str, path: str, body: dict = None, query: dict = None, plugin: str = None) -> dict:
        """
        One call to trixd's alertmanager plugin, or another one, its answer as trixd gives
        it. The person a silence is recorded against is the token's, never anything the
        page sends.
        """
        headers = {'x-access-tokens': self.get_token()}
        daemon_url = f'{plugin or self.alertmanager}/{path}'
        try:
            answer = getattr(self.session, method)(url=daemon_url, json=body, params=query, headers=headers,
                                                   timeout=TRIXD_TIMEOUT, verify=self.security)
            # the page reads the alerts every minute: their list is logged only when the call fails
            self.logger.info(f'{method.upper()} {daemon_url} => HTTP Code {answer.status_code}')
            if answer.status_code >= 400:
                self.logger.info(f'Response {answer.content}')
                raise trixd_client.Declined(self.said(answer), answer.status_code)
            return answer.json()
        except (requests.exceptions.ConnectionError, requests.exceptions.Timeout) as error:
            raise trixd_client.Unanswered(f'trixd did not answer: {error}') from error
        except requests.exceptions.JSONDecodeError as error:
            raise trixd_client.Declined(f'trixd answered {path} with something other than JSON', 502) from error


    def get_reported(self) -> dict:
        """
        The rules Prometheus evaluates, each with its state and its alerts, in the words of
        Prometheus itself, which the page reads.
        """
        held = self.alertmanager_call('get', 'reported/rules', query={'alerts': 'true'}, plugin=self.prometheus)
        try:
            return {'groups': [{'name': group['name'], 'rules': [{
                **rule, 'lastEvaluation': rule['last_evaluation'], 'evaluationTime': rule['evaluation_time'],
                'keepFiringFor': rule['keep_firing_for'],
                'alerts': [{**alert, 'activeAt': alert['starts_at']} for alert in rule['alerts']]
            } for rule in group['rules']]} for group in held['groups']]}
        except KeyError as missing:
            # rules shown without their alerts would read as a cluster with nothing firing
            raise trixd_client.Declined(f'trixd answered the rules without {missing}', 502) from missing


    def get_hostnames(self) -> dict:
        """
        The hosts Prometheus scrapes, which are the rows of the overview.
        """
        return self.alertmanager_call('get', 'reported/hostnames', plugin=self.prometheus)


    def get_inventory(self, node: str) -> dict:
        """
        The hardware Prometheus holds for one node, in the words of Prometheus itself,
        which the page reads.
        """
        held = self.alertmanager_call('get', f'reported/hardware/{quote(node, safe="")}', plugin=self.prometheus)
        try:
            return {'data': {'result': [{'metric': part} for part in held['components']]}}
        except KeyError as missing:
            # shown as an empty list it would read as a node without hardware
            raise trixd_client.Declined(f'trixd answered the hardware without {missing}', 502) from missing


    def get_labels(self) -> list:
        """
        The label names Prometheus holds, which the rule editor completes from.
        """
        held = self.alertmanager_call('get', 'reported/labels', plugin=self.prometheus)
        try:
            return held['names']
        except KeyError as missing:
            raise trixd_client.Declined(f'trixd answered the label names without {missing}', 502) from missing


    def get_label_values(self, label: str, exporter: str = '') -> list:
        """
        The values one label has in Prometheus; with an exporter named, among its series only.
        """
        held = self.alertmanager_call('get', f'reported/labels/{quote(label, safe="")}',
                                      query={'exporter': exporter} if exporter else None, plugin=self.prometheus)
        try:
            return held['values']
        except KeyError as missing:
            # shown as an empty list it would read as a cluster without exporters or groups
            raise trixd_client.Declined(f'trixd answered the values of {label} without {missing}', 502) from missing


    def query_prometheus(self, promql) -> dict:
        """
        What Prometheus answers an expression over the last minutes, in the words of
        Prometheus itself, which the page reads, and how many series it answered in all.
        """
        held = self.alertmanager_call('post', 'query', body={'promql': promql}, plugin=self.prometheus)
        try:
            return {'count': held['count'],
                    'data': {'result': [{'metric': one['labels'], 'values': one['points']} for one in held['series']]}}
        except KeyError as missing:
            # shown as an empty chart it would read as an expression that matches nothing
            raise trixd_client.Declined(f'trixd answered the query without {missing}', 502) from missing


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
        The hardware rules trixd holds for the nodes named, as Luna's export listed them:
        whether each node has a rule file (hasconfig), or the file itself (hostnames).
        """
        status = False
        response = {}
        headers = {'x-access-tokens': self.get_token()}
        daemon_url = f'{self.prometheus}/hw-rules'
        if nodes:
            daemon_url = f'{daemon_url}?nodes={nodes}'
            if config == 'hasconfig':
                daemon_url = f'{daemon_url}&detail=no'
        self.logger.debug(f'GET URL => {daemon_url}')
        try:
            call = self.session.get(url=daemon_url, stream=True, headers=headers, timeout=TRIXD_TIMEOUT, verify=self.security)
            self.logger.info(f'Response {call.content} & HTTP Code {call.status_code}')
            if call.status_code >= 400:
                raise trixd_client.Declined(self.said(call), call.status_code)
            response = []
            for entry in call.json().get('nodes') or []:
                node = {'hostname': entry.get('node'), 'status': entry.get('exists') is True}
                if config != 'hasconfig':
                    if node['status']:
                        node['data'] = entry.get('document')
                    else:
                        node['message'] = f"No hardware rules are held for {node['hostname']}."
                response.append(node)
            status = True
        except (requests.exceptions.ConnectionError, requests.exceptions.Timeout) as error:
            raise trixd_client.Unanswered(f'trixd did not answer: {error}') from error
        except requests.exceptions.JSONDecodeError:
            self.errors.append(f'JSON Decode Error {daemon_url}')
        return status, response


    def patch_hw_rules(self, nodes: list):
        """
        Regenerate or relabel several nodes' hardware rules in trixd; the answer per node as
        Luna's import gave it: hostname, status and, where it failed, message.
        """
        headers = {'x-access-tokens': self.get_token(), 'Content-Type':'application/json'}
        daemon_url = f'{self.prometheus}/hw-rules'
        self.logger.info(f'PATCH URL => {daemon_url}')
        self.logger.debug(f'PATCH DATA => {nodes}')
        try:
            http_response = self.session.patch(url=daemon_url, json={'nodes': nodes}, headers=headers,
                                               timeout=(TRIXD_TIMEOUT, TRIXD_TIMEOUT + len(nodes) * RELABEL_SECONDS_PER_NODE), verify=self.security)
            self.logger.info(f'Response {http_response.content} & HTTP Code {http_response.status_code}')
            if http_response.status_code >= 400:
                # refused: the page shows the daemon's reason, with the daemon's status
                raise trixd_client.Declined(self.said(http_response), http_response.status_code)
            answers = http_response.json().get('nodes') or []
        except (requests.exceptions.ConnectionError, requests.exceptions.Timeout) as error:
            raise trixd_client.Unanswered(f'trixd did not answer: {error}') from error
        except requests.exceptions.JSONDecodeError as error:
            # no answer per node: nothing says the save happened
            raise trixd_client.Declined('trixd answered the save with something other than its answer per node, '
                                        'so the hardware rules may not be saved', 502) from error
        response = []
        for answer in answers:
            result = {'hostname': answer.get('node'), 'status': answer.get('ok') is True}
            if not result['status']:
                result['message'] = answer.get('message', '')
            response.append(result)
        return response


    def post_nodes(self, data=None):
        """
        Regenerate (force) or switch the alerts (nhc, disabled) of the nodes the page sends.
        """
        nodes = [{'node': entry.get('hostname'), **{key: value for key, value in entry.items() if key != 'hostname'}}
                 for entry in data or []]
        return 200, self.patch_hw_rules(nodes)


    def get_global_hw(self):
        """
        The settings new hardware rules start from, from trixd; a value trixd does not hold
        reads as trixd writes it into new rules: nhc on, not disabled.
        """
        status = False
        response = {}
        headers = {'x-access-tokens': self.get_token()}
        daemon_url = f'{self.prometheus}/settings'
        self.logger.debug(f'GET URL => {daemon_url}')
        try:
            call = self.session.get(url=daemon_url, stream=True, headers=headers, timeout=TRIXD_TIMEOUT, verify=self.security)
            self.logger.info(f'Response {call.content} & HTTP Code {call.status_code}')
            response_json = call.json()
            if 'message' in response_json:
                # a message in place of the data: the page shows it, with the daemon's status
                raise trixd_client.Declined(response_json["message"], max(call.status_code, 400))
            else:
                held = (response_json.get('settings') or {}).get('hw') or {}
                response = {'hw': {'nhc': held.get('nhc', True), 'disabled': held.get('disabled', False)}}
                status = True
        except (requests.exceptions.ConnectionError, requests.exceptions.Timeout) as error:
            raise trixd_client.Unanswered(f'trixd did not answer: {error}') from error
        except requests.exceptions.JSONDecodeError:
            self.errors.append(f'JSON Decode Error {daemon_url}')
        return status, response


    def post_global_hw(self, data=None):
        """
        Replace the settings in trixd; a value not sent keeps what trixd holds. Answers
        the settings and the nodes whose hardware rule files trixd holds: trixd leaves those
        as written, and Luna's import relabelled every one, so the caller does.
        """
        # read first: trixd replaces the settings as a whole, and the page sends one switch per save
        read, held = self.get_global_hw()
        if not read:
            raise trixd_client.Declined('trixd answered the settings with something other than JSON, '
                                        'so nothing was saved', 502)
        headers = {'x-access-tokens': self.get_token(), 'Content-Type':'application/json'}
        daemon_url = f'{self.prometheus}/settings'
        self.logger.info(f'PATCH URL => {daemon_url}')
        self.logger.debug(f'PATCH DATA => {data}')
        sent = (data or {}).get('hw') or {}
        hw = {key: sent.get(key, held['hw'][key]) for key in ('nhc', 'disabled')}
        try:
            http_response = self.session.patch(url=daemon_url, json={'settings': {'hw': hw}}, headers=headers, timeout=TRIXD_TIMEOUT, verify=self.security)
            self.logger.info(f'Response {http_response.content} & HTTP Code {http_response.status_code}')
            if http_response.status_code >= 400:
                # refused: the page shows the daemon's reason, with the daemon's status
                raise trixd_client.Declined(self.said(http_response), http_response.status_code)
            held = self.session.get(url=f'{self.prometheus}/hw-rules-held', headers=headers, timeout=TRIXD_TIMEOUT, verify=self.security)
            if held.status_code >= 400:
                raise trixd_client.Declined(self.said(held), held.status_code)
            nodes = [entry.get('node') for entry in held.json().get('nodes') or []]
        except (requests.exceptions.ConnectionError, requests.exceptions.Timeout) as error:
            raise trixd_client.Unanswered(f'trixd did not answer: {error}') from error
        return hw, nodes
