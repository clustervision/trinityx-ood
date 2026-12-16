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
This File is a Main File AlertX.
This file will provide the functionality to configure and manage the monitoring alerts for nodes.
"""

__author__      = 'Sumit Sharma'
__copyright__   = 'Copyright 2025, TrinityX[AlertX]'
__license__     = 'GPL'
__version__     = '2.0'
__maintainer__  = 'Sumit Sharma'
__email__       = 'sumit.sharma@clustervision.com'
__status__      = 'Development'

import os
import socket
import sys
from urllib.parse import urlsplit
import requests
import urllib3
import json
from flask import Flask, render_template, request, jsonify, stream_with_context, Response, g
from flask_cors import CORS
from constant import LICENSE, APP_STATE, INI_FILE, RELABEL_BATCH_SIZE, TRIXD_REACH_TIMEOUT
from log import Log
import rest
import luna_rest
import trixd_client
import credentials
from helper import Helper

urllib3.disable_warnings(urllib3.exceptions.InsecureRequestWarning)

NODE_BATCH_SIZE = 10
HTTP_CONNECT_TIMEOUT = 5
HTTP_READ_TIMEOUT = 60

LOGGER = Log.init_log('INFO')
TABLE = 'monitor'
TABLE_CAP = 'Alert Configurator'
# The key this app's page reads the reason of a failed call from.
FAILURE = 'response'
app = Flask(__name__, static_folder="app/assets", static_url_path="/app/assets", template_folder="app")

if APP_STATE is False: # FOR Development Only
    CORS(app, resources={r"/*": {"origins": "http://localhost:5173"}})


def chunk_list(items, size):
    """
    Yield items in chunks of `size`.
    """
    for index in range(0, len(items), size):
        yield items[index:index + size]


def sse_event(event_name, data):
    """
    Format data as a Server-Sent Event.
    """
    return f"event: {event_name}\ndata: {json.dumps(data)}\n\n"


@app.route('/proxy', methods=['GET'])
def proxy():
    """
    AlertX proxy endpoint.
    """
    target_url = request.args.get('url')

    if not target_url:
        return jsonify({'error': 'URL parameter is required'}), 400

    try:
        response = requests.get(target_url, verify=False, timeout=(HTTP_CONNECT_TIMEOUT, HTTP_READ_TIMEOUT))
        try:
            return jsonify(response.json()), response.status_code
        except ValueError:
            return Response(response.content, status=response.status_code, content_type=response.headers.get('content-type', 'text/plain'))
    except requests.exceptions.Timeout as exc:
        return jsonify({'error': f'Upstream request timed out: {exc}'}), 504
    except requests.exceptions.RequestException as exc:
        return jsonify({'error': str(exc)}), 500


def trixd_answers() -> bool:
    """
    Something accepts a connection at trixd's address. Who is signed in plays no part.
    """
    where = trixd_client.place()
    try:
        address = urlsplit(f"{where['protocol']}://{where['endpoint']}")
        port = address.port or (443 if where['protocol'] == 'https' else 80)
        socket.create_connection((address.hostname, port), timeout=TRIXD_REACH_TIMEOUT).close()
    except (OSError, ValueError):
        return False
    return True


def trixd_here() -> bool:
    """
    trixd is the path whenever it can be reached; only without it does the tile talk to
    Luna, as it did before trixd. Asked once per request, so one request never uses both.
    """
    if 'trixd_here' not in g:
        g.trixd_here = trixd_answers()
    return g.trixd_here


def rules_client():
    """
    The rules through trixd, else through Luna; one client per request.
    """
    if 'rules_client' not in g:
        g.rules_client = rest.Rest() if trixd_here() else luna_rest.Rest()
    return g.rules_client


@app.before_request
def sign_in_gate():
    """
    Nobody to sign in as yet: trixd's password prompt where trixd answers, else Luna's
    login, as the Luna tiles ask for it; for the page's own calls, the reason.
    """
    if request.path.startswith('/app/assets/'):
        return None
    if trixd_here():
        return trixd_client.gate(request, TABLE_CAP, FAILURE)
    if request.endpoint == 'luna_login' or credentials.choose(INI_FILE)[0] != credentials.LOGIN:
        return None
    return luna_refused(credentials.Refused(credentials.NOT_LOGGED_IN))


@app.route('/luna_login', methods=['GET', 'POST'])
def luna_login():
    """
    Log in to Luna as yourself, as luna access login does.
    """
    return credentials.login_page(request, TABLE_CAP, INI_FILE)


@app.errorhandler(credentials.Refused)
def luna_refused(refusal):
    """
    Luna turned the sign-in down: a page gets Luna's login form or message, the page's own
    calls the reason under the key they read.
    """
    if request.accept_mimetypes.best_match(['application/json', 'text/html']) == 'text/html':
        return credentials.refused(request, TABLE_CAP, INI_FILE, refusal)
    return jsonify({FAILURE: str(refusal)}), refusal.status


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
    return trixd_client.refused(request, TABLE_CAP, refusal, FAILURE)


@app.errorhandler(trixd_client.Declined)
def trixd_declined(declined):
    """
    trixd, or Luna behind it, answered a call with an error: the page shows its reason.
    """
    return jsonify({FAILURE: str(declined)}), declined.status


@app.route('/', methods=['GET'])
def home():
    """
    This is the main method of application. It will Show Monitor Options.
    """
    url = Helper().app_url(request)
    page = render_template("index.html", PROMQL_URL=url['PROMQL_URL'], APP_URL=url['APP_URL'])
    if not trixd_here():
        luna = luna_rest.Rest()
        # a refused sign-in shows at once, as the login form or Luna's message
        luna.get_token()
        return credentials.show_source(page, luna.source)
    trixd = trixd_client.Trixd()
    # a refused sign-in shows at once, as the password prompt or trixd's message
    trixd.token()
    return trixd_client.show_source(page, trixd.source)


@app.route('/get_nodes/', methods=['GET'])
@app.route('/get_nodes/<string:node>', methods=['GET'])
def get_nodes(node: str = ""):
    """
    /get_nodes/ -> Stream node hardware details in batches of 10 using SSE.
    /get_nodes/<node>- > Return hardware data for one specific node only.
    """
    if node:
        status, hw_response = rules_client().get_node_hw(nodes = node, config = "hostnames")
        return jsonify(hw_response), 200 if status is True else 400

    def node_events():
        status, luna_response = rules_client().get_luna_nodes()
        if status is not True:
            yield sse_event("error", {"status": False, "message": "Failed to fetch Luna nodes", "response": luna_response})
            return
        try:
            nodes = luna_response.get("config", {}).get("node", {})
            hostnames = [details["hostname"] for details in nodes.values() if details.get("hostname")]

        except (AttributeError, TypeError, KeyError) as exc:
            yield sse_event("error", {"status": False, "message": "Unexpected Luna node response format", "details": str(exc)})
            return

        if not hostnames:
            yield sse_event("done", {"status": True, "message": "No nodes found", "total": 0, "processed": 0, "has_more": False})
            return

        total = len(hostnames)
        processed = 0
        del luna_response
        yield sse_event("meta", {"status": True, "total": total, "batch_size": NODE_BATCH_SIZE})

        for hostname_chunk in chunk_list(hostnames, NODE_BATCH_SIZE):
            node_csv = ",".join(hostname_chunk)
            status, hw_response = rules_client().get_node_hw(nodes=node_csv, config="hasconfig")
            processed += len(hostname_chunk)
            if status is True:
                yield sse_event("batch", {"status": True, "data": hw_response, "nodes": hostname_chunk, "batch_size": len(hostname_chunk), "processed": processed, "total": total, "has_more": processed < total})
            else:
                yield sse_event("batch_error", {"status": False, "nodes": hostname_chunk, "response": hw_response, "batch_size": len(hostname_chunk), "processed": processed, "total": total, "has_more": processed < total})
        yield sse_event("done", {"status": True, "message": "Completed node hardware streaming", "processed": processed, "total": total, "has_more": False})

    def event_stream():
        # the answer has started: the stream says why instead of the error handlers
        try:
            yield from node_events()
        except trixd_client.Refused as refusal:
            yield sse_event("error", {"status": False, "message": trixd_client.reason(refusal)})
        except trixd_client.Declined as declined:
            yield sse_event("error", {"status": False, "message": str(declined)})
        except credentials.Refused as refusal:
            yield sse_event("error", {"status": False, "message": str(refusal)})

    return Response(
        stream_with_context(event_stream()),
        mimetype="text/event-stream",
        headers={ "Cache-Control": "no-cache", "X-Accel-Buffering": "no", "Connection": "keep-alive"}
    )


@app.route('/save_config', methods=['POST'])
def save_config():
    """
    This method to show the monitor status and queue.
    """
    rules = request.get_json(silent=True)
    if not isinstance(rules, dict) or not isinstance(rules.get('groups'), list):
        return jsonify({FAILURE: 'Nothing was saved: the rules sent are not a document with a list of groups.'}), 400
    if not rest.Rest.by_category(rules)['groups'] and request.args.get('empty') != 'confirmed':
        return jsonify({FAILURE: 'Nothing was saved: this save removes every generic and service rule and was not confirmed.'}), 409
    status, response = rules_client().post_rules(data=rules)
    return jsonify({"response": response}), status


@app.route('/get_rules', methods=['GET'])
def get_rules():
    """
    This method to show the monitor status and queue.
    """
    check, configuration = rules_client().get_rules()
    if check is True:
        return jsonify(configuration), 200
    else:
        return jsonify(configuration), 400


@app.route('/save_nodes', methods=['POST'])
def save_nodes():
    """
    This method save the Node hardware.
    """
    status, response = rules_client().post_nodes(data=request.json)
    return jsonify({"response": response}), status


@app.route('/get_global', methods=['GET'])
def get_global():
    """
    This method will get the global settings for the Node Hardware.
    """
    check, setting = rules_client().get_global_hw()
    if check is True:
        return jsonify(setting), 200
    else:
        return jsonify(setting), 400


@app.route('/set_global', methods=['POST'])
def set_global():
    """
    This method will save the global settings for the Node Hardware. Through trixd the
    answer is a stream: the relabelling of the rule files held, batch by batch.
    """
    client = rules_client()
    if not trixd_here():
        status, response = client.post_global_hw(data=request.json)
        return jsonify({"response": response}), status
    labels, nodes = client.post_global_hw(data=request.json)
    return Response(
        stream_with_context(relabel_events(client, labels, nodes)),
        mimetype="text/event-stream",
        headers={ "Cache-Control": "no-cache", "X-Accel-Buffering": "no", "Connection": "keep-alive"}
    )


def relabel_events(client, labels: dict, nodes: list):
    """
    Relabel the nodes' hardware rule files in batches, an event per batch. The first batch
    trixd does not take ends it: the later ones would wait for the same failure.
    """
    total = len(nodes)
    batches = -(-total // RELABEL_BATCH_SIZE)
    processed = 0
    yield sse_event("meta", {"status": True, "total": total, "batch_size": RELABEL_BATCH_SIZE})
    for number, batch in enumerate(chunk_list(nodes, RELABEL_BATCH_SIZE), start=1):
        try:
            answers = client.patch_hw_rules([{'node': node, **labels} for node in batch])
        except (trixd_client.Refused, trixd_client.Declined) as failure:
            why = trixd_client.reason(failure) if isinstance(failure, trixd_client.Refused) else str(failure)
            yield sse_event("error", {"status": False, "batch": number, "batches": batches, "nodes": batch, "processed": processed, "total": total,
                                      "message": f"Batch {number} of {batches} ({batch[0]} to {batch[-1]}) failed: {why}. "
                                                 f"{processed} of {total} nodes were relabelled before it; save the setting again to relabel them all."})
            return
        processed += len(batch)
        yield sse_event("batch", {"status": True, "data": answers, "batch": number, "batches": batches, "processed": processed, "total": total})
    yield sse_event("done", {"status": True, "processed": processed, "total": total})


NEEDS_TRIXD = ('Alerts, silences and the Alertmanager status need trixd, which does not answer on this '
               'controller. The alert rules are not affected.')
# what a silence may carry from the page: who made it is the token's, never the page's
SILENCE_KEYS = ('matchers', 'comment', 'duration', 'ends_at')


def alertmanager(method: str, path: str, body: dict = None, query: dict = None):
    """
    The page's call to trixd's alertmanager plugin. Without trixd there is no other way to
    Alertmanager: the page is told so, and neither Luna nor Alertmanager is called.
    """
    if not trixd_here():
        return jsonify({FAILURE: NEEDS_TRIXD}), 503
    return jsonify(rest.Rest().alertmanager_call(method, path, body, query)), 200


@app.route('/get_alerts', methods=['GET'])
def get_alerts():
    """
    What is firing, the silenced and inhibited alerts among it marked as such.
    """
    return alertmanager('get', 'alerts')


@app.route('/get_silences', methods=['GET'])
def get_silences():
    """
    The silences Alertmanager holds, newest first.
    """
    return alertmanager('get', 'silences')


@app.route('/get_alertmanager', methods=['GET'])
def get_alertmanager():
    """
    Alertmanager's version and whether the pair's two have found each other.
    """
    return alertmanager('get', 'status')


@app.route('/save_silence', methods=['POST'])
def save_silence():
    """
    Silence what the matchers select, recorded against the person signed in.
    """
    sent = request.get_json(silent=True)
    if not isinstance(sent, dict):
        return jsonify({FAILURE: 'Nothing was silenced: the silence sent is not a document.'}), 400
    return alertmanager('post', 'actions/silence', {key: sent[key] for key in SILENCE_KEYS if key in sent})


@app.route('/expire_silence', methods=['POST'])
def expire_silence():
    """
    End a silence now.
    """
    sent = request.get_json(silent=True)
    if not isinstance(sent, dict):
        return jsonify({FAILURE: 'No silence was ended: the request names no silence.'}), 400
    return alertmanager('post', 'actions/expire', {'silence_id': sent.get('silence_id')})


@app.route('/license', methods=['GET'])
def license_info():
    """
    This Method will provide license in details.
    """
    response= 'LICENSE Information is not available at this moment.'
    file_check = os.path.isfile(LICENSE)
    read_check = os.access(LICENSE, os.R_OK)
    if file_check and read_check:
        with open(LICENSE, 'r', encoding="utf-8") as file_data:
            response = file_data.readlines()
            response = '<br />'.join(response)
    return response


if __name__ == "__main__":
    if APP_STATE is False:
        # devserver.py sits in the repository root, next to the app folders.
        sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
        from devserver import run_dev
        run_dev(app, port=7755)
    else:
        app.run()
