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
import sys
import requests
import urllib3
import json
from flask import Flask, render_template, request, jsonify, stream_with_context, Response
from flask_cors import CORS
from constant import LICENSE, APP_STATE
from log import Log
import rest
import luna_rest
import trixd_client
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


@app.route('/proxy_post', methods=['POST'])
def proxy_post():
    """
    This is AlertX application proxy pass, which can pass alert manager, Prometheus or any other
    CORS related URL, and give back the clean response.
    """
    target_url = request.args.get('url')
    payload = request.get_json()
    if not target_url:
        return jsonify({'error': 'URL parameter is required'}), 400
    try:
        response = requests.post(target_url, json=payload, verify=False, timeout=5)
        response.raise_for_status()
        return jsonify(response.json()), response.status_code
    except requests.exceptions.RequestException as e:
        return jsonify({'error': str(e)}), 500


def trixd_here() -> bool:
    """
    trixd runs here when a trixd ini is readable or its peercred socket answers; else the
    tile talks to Luna, as it did before trixd.
    """
    return trixd_client.choose(trixd_client.place()) != trixd_client.LOGIN


def Rest():
    """
    The rules through trixd where it runs here, else through Luna.
    """
    return rest.Rest() if trixd_here() else luna_rest.Rest()


@app.before_request
def trixd_gate():
    """
    Nobody to sign in to trixd as yet: the password prompt, or for the page's own calls
    the reason.
    """
    if request.path.startswith('/app/assets/') or not trixd_here():
        return None
    return trixd_client.gate(request, TABLE_CAP, FAILURE)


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
    page = render_template("index.html", PROMQL_URL=url['PROMQL_URL'], APP_URL=url['APP_URL'], ALERT_URL=url['ALERT_URL'])
    if not trixd_here():
        return page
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
        status, hw_response = Rest().get_node_hw(nodes = node, config = "hostnames")
        return jsonify(hw_response), 200 if status is True else 400

    def node_events():
        status, luna_response = Rest().get_luna_nodes()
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
            status, hw_response = Rest().get_node_hw(nodes=node_csv, config="hasconfig")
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
    status, response = Rest().post_rules(data=request.json)
    return jsonify({"response": response}), status


@app.route('/get_rules', methods=['GET'])
def get_rules():
    """
    This method to show the monitor status and queue.
    """
    check, configuration = Rest().get_rules()
    if check is True:
        return jsonify(configuration), 200
    else:
        return jsonify(configuration), 400


@app.route('/save_nodes', methods=['POST'])
def save_nodes():
    """
    This method save the Node hardware.
    """
    status, response = Rest().post_nodes(data=request.json)
    return jsonify({"response": response}), status


@app.route('/get_global', methods=['GET'])
def get_global():
    """
    This method will get the global settings for the Node Hardware.
    """
    check, setting = Rest().get_global_hw()
    if check is True:
        return jsonify(setting), 200
    else:
        return jsonify(setting), 400


@app.route('/set_global', methods=['POST'])
def set_global():
    """
    This method will save the global settings for the Node Hardware.
    """
    status, response = Rest().post_global_hw(data=request.json)
    return jsonify({"response": response}), status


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
