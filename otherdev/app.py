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
This File is a Main File Luna 2 Other Device.
This file will create flask object and serve the all routes for on demand.
"""

__author__      = "Sumit Sharma"
__copyright__   = "Copyright 2026, Luna2 Project [OOD]"
__license__     = "GPL"
__version__     = "3.0"
__maintainer__  = "Sumit Sharma"
__email__       = "sumit.sharma@clustervision.com"
__status__      = "Production"


import os
import sys
from flask import Flask, request, render_template, jsonify
from flask_cors import CORS
from rest import Rest
from constant import LICENSE, INI_FILE, TOKEN_FILE, APP_STATE
import credentials
from log import Log
from model import Model


LOGGER = Log.init_log('INFO')
TABLE = 'otherdev'
TABLE_CAP = 'Other Device'
API_VERSION = 'v1'

app = Flask(__name__, static_folder="app/assets", static_url_path="/app/assets", template_folder="app")

if APP_STATE is False:
    CORS(app, resources={r"/*": {"origins": "http://localhost:5173"}})
    app.config["DEBUG"] = True
    os.environ["FLASK_ENV"] = "development"


@app.route(f"/api/{API_VERSION}/routes", methods=['GET'])
def routes():
    """
    This method provide all the available routes in the application with method and function name.
    """
    response = []
    for rule in app.url_map.iter_rules():
        method = str(rule.methods).replace("'", "")
        method = method.replace("}", "")
        method = method.replace("{", "")
        method = method.replace("HEAD", "")
        method = method.replace("OPTIONS", "")
        method = method.replace(", ", "")
        route = f"https://{request.environ['HTTP_HOST']}{rule}"
        if "static" != str(rule.endpoint):
            response.append({"route": route, "function": str(rule.endpoint), "method": method})
    LOGGER.debug(response)
    return jsonify(response), 200


@app.before_request
def validate_home_directory():
    """
    Validate the $HOME directory of the user before proceeding further.
    """
    if request.path.startswith('/static/'):
        return
    if isinstance(TOKEN_FILE, dict):
        return render_template("error.html", table=TABLE_CAP, data="", error=TOKEN_FILE["error"])
    if request.endpoint == 'luna_login':
        return None
    if credentials.choose(INI_FILE, TOKEN_FILE)[0] == credentials.LOGIN:
        return credentials.refused(request, TABLE_CAP, INI_FILE,
                                   credentials.Refused(credentials.NOT_LOGGED_IN))
    return None


@app.route('/login', methods=['GET', 'POST'])
def luna_login():
    """
    Log in to Luna as yourself, as luna access login does.
    """
    return credentials.login_page(request, TABLE_CAP, INI_FILE)


@app.errorhandler(credentials.Refused)
def luna_refused(refusal):
    """
    Luna turned the sign-in down: the person sees why, never an HTTP 500.
    """
    return credentials.refused(request, TABLE_CAP, INI_FILE, refusal)


@app.errorhandler(404)
def page_not_found(e):
    """
    This method will redirect to error Template Page with Error Message on 404.
    """
    return render_template("error.html", table=TABLE_CAP, data="", error=f"ERROR :: {e}"), 200


@app.route('/', methods=['GET'])
def home():
    """
    This is the main method of application. It will list all Other Device which is available with daemon.
    """
    luna = Rest()
    # a refused sign-in shows at once, as the login form or Luna's message
    luna.get_token()
    url = luna.app_url(request)
    LOGGER.debug(url)
    return credentials.show_source(render_template("index.html", APP_URL=url["APP_URL"]), luna.source)


@app.route(f"/api/{API_VERSION}/otherdevs", methods=['GET'])
def otherdevs():
    """
    This API will return all the Other Devices which is available with daemon.
    """
    response = Rest().get_data(TABLE)
    LOGGER.debug(response)
    return jsonify(response), 200


@app.route(f"/api/{API_VERSION}/add", methods=['POST'])
def add_record():
    """
    This Method will add a requested record.
    """
    request_data = request.get_json()
    if not request_data:
        return jsonify({"status": False, "status_code": 400, "message": "No JSON payload received"}), 400

    name = next(iter(request_data["config"][TABLE]))
    response = Rest().post_data(TABLE, name, request_data, action="add")
    LOGGER.debug(response)
    return jsonify(response), 200


@app.route(f"/api/{API_VERSION}/update", methods=['PUT'])
def update_record():
    """
    This Method will update a requested record.
    """
    request_data = request.get_json()
    if not request_data:
        return jsonify({"status": False, "status_code": 400, "message": "No JSON payload received"}), 400

    name = next(iter(request_data["config"][TABLE]))
    response = Rest().post_data(TABLE, name, request_data, action="update")
    LOGGER.debug(response)
    return jsonify(response), 200


@app.route(f"/api/{API_VERSION}/clone", methods=['POST'])
def clone_record():
    """
    This Method will clone a requested record.
    """
    request_data = request.get_json()
    if not request_data:
        return jsonify({"status": False, "status_code": 400, "message": "No JSON payload received"}), 400

    name = next(iter(request_data["config"][TABLE]))
    response = Rest().post_data(TABLE, name, request_data, action="clone")
    LOGGER.debug(response)
    return jsonify(response), 200


@app.route(f"/api/{API_VERSION}/rename", methods=['PATCH'])
def rename_record():
    """
    This method will rename the requested record.
    """
    request_data = request.get_json()
    if not request_data:
        return jsonify({"status": False, "message": "No JSON payload received"}), 400

    record = next(iter(request_data["config"][TABLE]))
    newname = request_data["config"][TABLE][record].get("newotherdevname", "")
    if record and newname:
        response = Rest().post_data(TABLE, record, request_data, action="rename")
        LOGGER.debug(response)
        return jsonify(response), 200
    else:
        return jsonify({"status": False, "status_code": 400, "content": "ERROR :: Record name and new name must be provided."}), 400


@app.route(f"/api/{API_VERSION}/delete/<string:record>", methods=['DELETE'])
def delete_record(record: str):
    """
    This Method will delete a requested record.
    """
    response = Rest().get_delete(TABLE, record)
    LOGGER.info(response)
    return jsonify(response), 200


def _otherdev_record_network(table_data: dict, record: str):
    """
    Return the network field for an otherdev record, or (None, error_message).
    """
    if "status" not in table_data:
        return None, "Unexpected response while loading Other Device record."

    if table_data["status"] is not True:
        content = table_data.get("content")
        if isinstance(content, dict):
            message = content.get("message")
            if message:
                return None, str(message)
        if content:
            return None, str(content)
        return None, "Could not load Other Device record."

    try:
        data = table_data["content"]["config"][TABLE][record]
    except (KeyError, TypeError, AttributeError):
        return None, f"Other Device '{record}' not found in config."

    network = data.get("network")
    if network in (None, ""):
        return None, None
    return network, None


@app.route('/api/v1/get_networks', methods=['GET'])
@app.route('/api/v1/get_networks/<string:record>', methods=['GET'])
def get_networks(record: str = ""):
    """
    Network names for Vue selects. Always returns network_list from Luna.
    With a record, sets selected from that otherdev when the record loads.
    """
    selected = None
    record_error = None

    if record:
        table_data = Rest().get_data(TABLE, record)
        LOGGER.info(table_data)
        selected, record_error = _otherdev_record_network(table_data, record)

    network_list = Model().get_list_options_json('network', selected)
    body = {"network_list": network_list}
    if record_error:
        body["record_error"] = record_error
    return jsonify(body), 200


@app.route(f"/api/{API_VERSION}/license", methods=['GET'])
def license_info():
    """
    This Method will provide license in details.
    """
    response = 'LICENSE Information is not available at this moment.'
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
