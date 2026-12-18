import os
import requests
import hostlist
from json import loads, dumps, JSONDecodeError
from textwrap import wrap
from flask import Flask, render_template, request, jsonify
from markupsafe import escape

from base.config import get_configs
from helper import slurm_states
import trixd_client
from constant import HOME_ERROR, LICENSE, DRAIN_REASON
STATE_PATH = os.path.join(os.path.dirname(__file__), "state.json")
CONFIGS = get_configs()


from log import Log
LOGGER = Log.init_log('INFO')

app = Flask(
    __name__, template_folder="templates", static_folder="static", static_url_path="/"
)
TITLE = CONFIGS['APP']['APP_NAME']
# The key this app's page reads the reason of a failed call from.
FAILURE = 'message'
# The device types of trixd's fabric plugin, as the page draws them.
TYPES = {'switch': 'S', 'hca': 'H'}
NO_FABRIC_PLUGIN = "trixd on this controller has no fabric plugin, so the InfiniBand fabric cannot be shown."

@app.before_request
def validate_home_directory():
    """
    Validate the $HOME directory of the user before proceeding further.
    """
    if request.path.startswith('/static/'):
        return
    if HOME_ERROR:
        raise Exception(HOME_ERROR)
    return None


@app.before_request
def sign_in_gate():
    """
    Nobody to sign in to trixd as yet: trixd's password prompt, or for the page's own calls
    the reason. Drain, resume and power answer it themselves, in the shape the page shows.
    """
    if request.endpoint in ('static', 'perform', 'slurm_action'):
        return None
    return trixd_client.gate(request, TITLE, FAILURE)


@app.route('/login', methods=['GET', 'POST'])
def trixd_login():
    """
    Log in to trixd as yourself.
    """
    return trixd_client.login_page(request, TITLE)


@app.errorhandler(trixd_client.Refused)
def trixd_refused(refusal):
    """
    trixd turned the sign-in down: the person sees why, never an HTTP 500. Drain, resume
    and power are shown by the page only as an answer in their own shape.
    """
    if request.endpoint in ('slurm_action', 'perform'):
        # the page renders these as HTML
        said = str(escape(trixd_client.reason(refusal)))
        if request.endpoint == 'slurm_action':
            return jsonify({"status": False, "data": said})
        return jsonify({"status": "danger", "message": said})
    return trixd_client.refused(request, TITLE, refusal, FAILURE)


@app.errorhandler(trixd_client.Declined)
def trixd_declined(declined):
    """
    trixd, or Luna behind it, answered a call with an error: the page shows its reason.
    """
    return jsonify({FAILURE: str(declined)}), declined.status


def trixd_call(method: str, path: str, limit: int, body=None) -> requests.Response:
    """
    One call to trixd, path under /api/v1, with the app's own time limit: a reader waits
    for the first fabric scan after trixd starts, and a drain for scontrol and Luna, which
    both outlast the client's.
    """
    trixd = trixd_client.Trixd()
    try:
        return trixd.session.request(method, f'{trixd.base}/{path}', json=body,
                                     headers={'x-access-tokens': trixd.token()},
                                     timeout=limit, verify=trixd.verify)
    except requests.exceptions.RequestException as error:
        raise trixd_client.Unanswered(f'trixd did not answer: {error}') from error


def trixd_said(answer: requests.Response) -> str:
    """
    trixd's own words for an error, whatever content type it sends them with.
    """
    try:
        return answer.json()['message']
    except (ValueError, KeyError, TypeError):
        return answer.text


def trixd_read(path: str, limit: int):
    """
    What trixd answers a read with; its refusal is raised with its words and status.
    """
    answer = trixd_call('GET', path, limit)
    if answer.status_code >= 400:
        raise trixd_client.Declined(trixd_said(answer), answer.status_code)
    return answer.json()


@app.errorhandler(Exception)
def wrap_errors(error):
    """
    Decorator to wrap errors in a JSON response.
    """
    if app.debug:
        raise error
    return dumps({"message": str(error)}), 500


@app.context_processor
def inject_settings():
    return {"CONFIGS": CONFIGS}


def save_graph_state(state):
    with open(STATE_PATH, "w") as f:
        f.write(dumps(state))

def get_graph_state():
    try:
        if os.path.exists(STATE_PATH):
            with open(STATE_PATH, "r") as f:
                return loads(f.read())
    except JSONDecodeError:
        pass
    return None

def trixd_graph():
    """
    The graph as the page draws it, from trixd's fabric plugin; a trixd without one gets
    an empty graph and the page says so.
    """
    answer = trixd_call('GET', 'fabric/topology', CONFIGS['APP']['TRIXD_FABRIC_TIMEOUT'])
    if answer.status_code == 404:
        LOGGER.warning(f"trixd answers fabric/topology with 404: {NO_FABRIC_PLUGIN}")
        return {'nodes': [], 'links': [], 'notice': {'level': 'warning', 'message': NO_FABRIC_PLUGIN}}
    if answer.status_code >= 400:
        raise trixd_client.Declined(trixd_said(answer), answer.status_code)
    topology = answer.json()
    ports = trixd_read('fabric/ports?counted=true', CONFIGS['APP']['TRIXD_FABRIC_TIMEOUT'])
    devices = {}
    for device in topology['devices']:
        # where trixd named the node, the page's first word is the name Luna and Slurm know
        rest = device['description'].split(' ', 1)[1:]
        name = ' '.join([device['node']] + rest) if device['node'] else device['description']
        devices[device['guid']] = {'uid': device['guid'], 'name': name,
                                   'n_ports': str(device['ports']), 'type': TYPES[device['type']]}
    counters = {(port['guid'], port['port']): port['counters'] for port in ports['ports']}
    links = []
    for link in topology['links']:
        source, target = link['a'], link['b']
        errors = [(counter['severity'], f"{devices[target['guid']]['name']} {end['guid']}",
                   counter['metric'], str(counter['value']))
                  for end in (source, target) for counter in counters.get((end['guid'], end['port']), [])]
        links.append({'source_uid': source['guid'], 'source_port_id': str(source['port']),
                      'target_uid': target['guid'], 'target_port_id': str(target['port']),
                      'type': devices[source['guid']]['type'] + devices[target['guid']]['type'],
                      'errors': errors})
    graph = {'nodes': list(devices.values()), 'links': links}
    said = topology['why'] + ([ports['degraded']] if ports['degraded'] else [])
    if said:
        # the page renders a notice as HTML; trixd's sentences are plain text
        graph['notice'] = {'level': 'warning' if devices else 'info', 'message': str(escape(' '.join(said)))}
    return graph

@app.route("/")
def index_route():
    """
    Route to get the index page.
    """

    page = render_template("index.html", content="")
    trixd = trixd_client.Trixd()
    # a refused sign-in shows at once, as the password prompt or trixd's message
    trixd.token()
    return trixd_client.show_source(page, trixd.source)

@app.route("/graph", methods=["GET"])
def graph_route():
    """
    Route to get the graph.
    """

    graph = trixd_graph()
    graph['state'] = get_graph_state()
    
    return jsonify(graph)
    

@app.route("/graph/state", methods=["POST"])
def graph_state_save_route():
    """
    Route to save the graph.
    """
    state = request.json
    save_graph_state(state)
    response = {"message": f"Saved state to {STATE_PATH}"}
    return dumps(response)

@app.route('/perform/<string:system>/<string:action>/<string:nodename>', methods=['GET'])
def perform(system=None, action=None, nodename=None):
    """
    This is the main method of application.
    It will list all Control which is available with daemon.
    """
    response = {"status": "danger", "message": ""}
    message = ''
    if system and action and nodename:
        uri = f'control/action/{system}/{nodename}/_{action}'
        result = trixd_call('GET', f'luna/{uri}', CONFIGS['APP']['TRIXD_ACTION_TIMEOUT'])
        if result.content:
            content = result.json()
            if 'control' in content.keys():
                message = content['control'][system]
            elif 'message' in content.keys():
                message = content['message']
            else:
                message = 'NO message received'
        else:
            message = action
        if len(message) >= 150:
            message = '<br />'.join(wrap(message, width=150))
            message = f'<br />{message}'
        if result.status_code in [200, 204]:
            if 'off' in message:
                response['status'] = "danger"
                response['message'] = f'<strong>Node {nodename} {system} {action} :: {message}.</strong>'
            else:
                response['status'] = "success"
                response['message'] = f'<strong>Node {nodename} {system} {action} :: {message}.</strong>'
        else:
            response['status'] = "warning"
            response['message'] = f'<strong>{nodename} {system} {action} :: {message}.</strong>'
    return response


def slurm_node_states() -> dict:
    """
    Each node's Slurm state as the page reads it, from trixd.
    """
    answer = trixd_call('GET', 'slurm/nodes/state', CONFIGS['APP']['TRIXD_ACTION_TIMEOUT'])
    if answer.status_code >= 400:
        # the page renders the reason as HTML
        return {"status": False, "response": str(escape(trixd_said(answer)))}
    return {"status": True, "response": slurm_states(answer.json())}


def slurm_change(action: str, names: list) -> dict:
    """
    Drain or resume nodes through trixd, which checks the person's role and keeps the
    audit. Answers as slurm_node_states does.
    """
    body = {"names": names, "reason": DRAIN_REASON} if action == "drain" else {"names": names}
    answer = trixd_call('POST', f'slurm/nodes/actions/{action}', CONFIGS['APP']['TRIXD_ACTION_TIMEOUT'], body)
    if answer.status_code >= 400:
        return {"status": False, "response": str(escape(trixd_said(answer)))}
    return {"status": True, "response": answer.json()}


# AJAX route to get Slurm Info
@app.route("/slurm_info", methods=["GET"])
def slurm_info():
    """
    Route to get the Slurm Node Information.
    """
    slurm_nodes = slurm_node_states()
    return jsonify(slurm_nodes)


# AJAX route to handle Slurm actions
@app.route("/slurm_action/<string:action>", methods=["POST"])
def slurm_action(action: str):
    """
    Route to Drain or Resume the Slurm Nodes.
    """
    message = {"status": False, "data": "No action performed."}
    data = request.json or []
    slurm_nodes = slurm_node_states()
    if len(data) == 1:
        slurm_node = {}
        data_node = data[0]
        if slurm_nodes["status"] is True:
            for node in slurm_nodes["response"]:
                if "name" in node and data_node == node["name"]:
                    slurm_node = node
                    break
        else:
            message = {"status": False, "data": slurm_nodes["response"]}
        if slurm_node:
            if slurm_node["state"] == "drain":
                if action == "drain":
                    if slurm_node["reason"] == "IB Analyzer drained node":
                        message = {"status": False, "data": f"Node {data_node} is already in DRAIN state for reason: IB Analyzer drained node."}
                    else:
                        message = {"status": False, "data": f"Node {data_node} is already in DRAIN state for reason: {slurm_node['reason']}."}
                elif action == "resume":
                    if slurm_node["reason"] == "IB Analyzer drained node":
                        slurm_resume = slurm_change("resume", [data_node])
                        if slurm_resume["status"] is True:
                            message = {"status": True, "data": f"Node {data_node} has been RESUMED successfully."}
                        else:
                            message = {"status": False, "data": f"Failed to RESUME Node {data_node}. Reason: {slurm_resume['response']}"}
                    else:
                        message = {"status": False, "data": f"Node {data_node} is already in DRAIN state for reason: {slurm_node['reason']}. We cannot RESUME it."}
            elif slurm_node["state"] == "down":
                message = {"status": False, "data": f"Node {data_node} is in DOWN state. Cannot perform any action."}
            elif slurm_node["state"] == "idle":
                if action == "drain":
                    slurm_drain = slurm_change("drain", [data_node])
                    if slurm_drain["status"] is True:
                        message = {"status": True, "data": f"Node {data_node} has been DRAINED successfully."}
                    else:
                        message = {"status": False, "data": f"Failed to DRAIN Node {data_node}. Reason: {slurm_drain['response']}"}
                elif action == "resume":
                    message = {"status": False, "data": f"Node {data_node} is already in IDLE state. Cannot RESUME it."}
        elif slurm_nodes["status"] is True:
            message = {"status": False, "data": f"Node {data_node} is not found in Slurm Node List."}
    else:
        if slurm_nodes["status"] is True:
            node_info = {n["name"]: n for n in slurm_nodes["response"] if "name" in n}
            # trixd refuses the whole request for one name Slurm does not know
            names, not_slurm, drained_other = [], [], []
            for node in data:
                info = node_info.get(node)
                if info is None:
                    not_slurm.append(node)
                elif info["state"] == "drain" and info.get("reason") != DRAIN_REASON:
                    drained_other.append(node)
                else:
                    names.append(node)
            left_out = ""
            if not_slurm:
                # these names come from the fabric's device descriptions, not from Slurm
                left_out += f" Not sent, as they are not Slurm nodes: {escape(', '.join(not_slurm))}."
            if drained_other:
                left_out += f" Not sent, as they are drained for another reason: {', '.join(drained_other)}."
            if not names:
                return jsonify({"status": False, "data": f"No node to {action.upper()}.{left_out}"})
            try:
                node_list = hostlist.collect_hostlist(names, silently_discard_bad = False)
            except hostlist.BadHostlist as bad_hostlist_exception:
                message = {"status": False, "data": bad_hostlist_exception}
                return message
            if action == "drain":
                slurm_drain = slurm_change("drain", names)
                if slurm_drain["status"] is True:
                    message = {"status": True, "data": f"Node {node_list} has been DRAINED successfully.{left_out}"}
                else:
                    message = {"status": False, "data": f"Failed to DRAIN Node {node_list}. Reason: {slurm_drain['response']}{left_out}"}
            elif action == "resume":
                slurm_resume = slurm_change("resume", names)
                if slurm_resume["status"] is True:
                    message = {"status": True, "data": f"Node {node_list} has been RESUMED successfully.{left_out}"}
                else:
                    message = {"status": False, "data": f"Failed to RESUME Node {node_list}. Reason: {slurm_resume['response']}{left_out}"}
        else:
            message = {"status": False, "data": slurm_nodes["response"]}
    return jsonify(message)


@app.route('/license', methods=['GET'])
def license_info():
    """Human-readable license page (footer link opens this in a new tab)."""
    response = 'LICENSE Information is not available at this moment.'
    if os.path.isfile(LICENSE) and os.access(LICENSE, os.R_OK):
        with open(LICENSE, 'r', encoding='utf-8') as file_data:
            response = '<br />'.join(file_data.readlines())
    return response

