import re
import os
import glob
import socket
import subprocess
from urllib.parse import urlsplit
import requests
import hostlist
from json import loads, dumps, JSONDecodeError
from textwrap import wrap
from flask import Flask, render_template, request, jsonify, g
from markupsafe import escape

from base.config import get_configs
from rest import Rest
from helper import Helper, slurm_states
import trixd_client
from constant import INI_FILE, HOME_ERROR, LICENSE, DRAIN_REASON, TRIXD_REACH_TIMEOUT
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

@app.before_request
def validate_home_directory():
    """
    Validate the $HOME directory of the user before proceeding further.
    """
    if request.path.startswith('/static/'):
        return
    if HOME_ERROR:
        raise Exception(HOME_ERROR)
    file_check = os.path.isfile(INI_FILE)
    if file_check is False:
        raise Exception(f'Luna Configuration File: <strong>{INI_FILE}</strong> Not Found')
    read_check = os.access(INI_FILE, os.R_OK)
    if read_check is False:
        raise Exception(f'Luna Configuration File: <strong>{INI_FILE}</strong> is not readable.')
    return None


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
    trixd is the path whenever it can be reached; only without it does the app scan, read
    Prometheus, drain and power by itself, as it did before trixd. Asked once per request,
    so one request never uses both.
    """
    if 'trixd_here' not in g:
        g.trixd_here = trixd_answers()
        if not g.trixd_here:
            LOGGER.warning(f"trixd cannot be reached, so the app works without it. "
                           f"Tried: {trixd_client.tried(trixd_client.place())}")
    return g.trixd_here


@app.before_request
def sign_in_gate():
    """
    Nobody to sign in to trixd as yet: trixd's password prompt, or for the page's own calls
    the reason. Without trixd nothing is asked, as before trixd. Drain, resume and power
    answer it themselves, in the shape the page shows.
    """
    if request.endpoint in ('static', 'perform', 'slurm_action') or not trixd_here():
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


def _parse_severity(metric_name):
    if metric_name.startswith("delta_1h"):
        return "danger"
    return "warning"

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


def _parse_graph(graph_data, prometheus_data):
    """
    This method will parse the ibnetdiscover output into a graph.
    """

    node_regex = r"(Switch|Ca)\s+([0-9]+)\s+\"([SH]-[0-9a-z]+)\".*#.*\"(.*)\".*\n?(\[[0-9]+\].*\n)*"
    link_regex = r"\[([0-9]+)\].*\"([SH]-[0-9a-z]+)\".*\[([0-9]+)\].*#.*\"(.*)\""

    nodes_map = {}
    links_map = {}

    for switch_match in re.finditer(node_regex, graph_data, re.MULTILINE):
        type, uid  = switch_match.group(3).split("-")
        name = switch_match.group(4)
        n_ports = switch_match.group(2)

        node_id = uid
        node = {
            "uid": uid,
            "name": name,
            "n_ports": n_ports,
            "type": type
        }

        nodes_map[node_id] = node

        for link_match in re.finditer(link_regex, switch_match.group(0)):
            port_id = link_match.group(1)
            other_type, other_uid = link_match.group(2).split("-")
            other_name = link_match.group(4)
            other_port_id = link_match.group(3)
            
            
            if uid > other_uid:
                link_id = (uid, port_id, other_uid, other_port_id)
                link_type = type + other_type
                link =  {
                    "source_uid": uid,
                    "source_port_id": port_id,
                    "target_uid": other_uid,
                    "target_port_id": other_port_id,
                    "type": link_type,
                }
            else:
                link_id = (other_uid, other_port_id, uid, port_id)
                link_type = other_type + type
                link =  {
                    "source_uid": other_uid,
                    "source_port_id": other_port_id,
                    "target_uid": uid,
                    "target_port_id": port_id,
                    "type": link_type,
                }
            
            links_map[link_id] = link
            

    nodes = list(nodes_map.values())
    links = list(links_map.values())
    
    for link in links:
        source_uid = link['source_uid']
        source_port_id = link['source_port_id']
        target_uid = link['target_uid']
        target_port_id = link['target_port_id']
        
        source_errors = prometheus_data.get(source_uid, {}).get(source_port_id, {})
        target_errors = prometheus_data.get(target_uid, {}).get(target_port_id, {})
        
        source_errors_list = [(_parse_severity(k), f"{nodes_map[target_uid].get('name')} {source_uid}", k, v) for k, v in source_errors.items()]
        target_errors_list = [(_parse_severity(k), f"{nodes_map[target_uid].get('name')} {target_uid}", k, v) for k, v in target_errors.items()]
        
        merged_errors = source_errors_list + target_errors_list
        
        link['errors'] = merged_errors
        
    
    graph = {"nodes": nodes, "links": links} 
    return graph

def get_prometheus_data():
    try:
        series = [
            "infiniband_hca_port_symbol_error_total",
            "infiniband_hca_port_receive_errors_total",
            "infiniband_hca_port_local_link_integrity_errors_total",
            "infiniband_hca_port_receive_constraint_errors_total",
            "infiniband_hca_port_transmit_constraint_errors_total" ]
        
        queries = {
            "":{ "query": "max by (metric_name, guid, port) (label_replace({__name__=~'" + "|".join(series) + "'}, 'metric_name', '$1', '__name__', '(.+)'))"},
            "delta_1h_": {"query": "max by (metric_name, guid, port) ((label_replace({__name__=~'" + "|".join(series) + "'}, 'metric_name', '$1', '__name__', '(.+)')- label_replace({__name__=~'" + "|".join(series) + "'} offset 1h, 'metric_name', '$1', '__name__', '(.+)')))"},
        }
        data = {}
        for query_type, params in queries.items():

            response = requests.get(f"{CONFIGS['APP']['PROMETHEUS_ENDPOINT']}/api/v1/query", params=params, verify=False)

            for result in response.json()['data']['result']:
                guid = result['metric']['guid'][2:]
                port_id = result['metric']['port']
                metric = query_type + result['metric']['metric_name'].replace("infiniband_hca_port_", "", 1)
                value = result['value'][1]
                
                if guid not in data:
                    data[guid] = {}
                if port_id not in data[guid]:
                    data[guid][port_id] = {}
                if int(value) > 0:
                    data[guid][port_id][metric] = value
        
        return data
    except Exception as e:
        return {}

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

def infiniband_devices(devices):
    """
    The devices with a port on an InfiniBand link layer. The kernel registers every RDMA
    adapter under /sys/class/infiniband, so iWARP and RoCE Ethernet cards sit there too;
    only a port whose link layer is InfiniBand has a subnet manager to ask.
    """
    found = []
    for device in devices:
        for port in glob.glob(f"{device}/ports/*/link_layer"):
            try:
                with open(port) as handle:
                    if handle.read().strip() == "InfiniBand":
                        found.append(device)
                        break
            except OSError:
                continue
    return found

def fabric_unavailable():
    """
    This method tells why this machine cannot scan the fabric, or None when it can.

    Both signals are the ones ibnetdiscover itself depends on: an entry under
    /sys/class/infiniband means an HCA is present, and a umad character device means
    ib_umad is loaded. The sysfs directory exists even on a machine that has no
    InfiniBand at all, so it is the entries that decide and not the directory.
    """
    devices = glob.glob("/sys/class/infiniband/*")
    if not infiniband_devices(devices):
        message = "No InfiniBand hardware was found on this machine, so there is no fabric to display."
        if devices:
            names = ", ".join(sorted(os.path.basename(device) for device in devices))
            message += f" The RDMA devices {names} are Ethernet adapters, which carry no fabric."
        return {"level": "info", "message": message}
    umad_ports = glob.glob("/dev/infiniband/umad*")
    if not umad_ports:
        return {
            "level": "warning",
            "message": "InfiniBand hardware is present, but the <strong>ib_umad</strong> module is not loaded, "
                       "so the fabric cannot be scanned."
        }
    if not any(os.access(port, os.R_OK | os.W_OK) for port in umad_ports):
        return {
            "level": "warning",
            "message": "The InfiniBand MAD ports are not readable and writable by this user, so the fabric "
                       "cannot be scanned."
        }
    return None

def trixd_graph():
    """
    The graph as _parse_graph draws it, from trixd's fabric plugin; None where this trixd
    has no fabric plugin, so the app scans by itself.
    """
    answer = trixd_call('GET', 'fabric/topology', CONFIGS['APP']['TRIXD_FABRIC_TIMEOUT'])
    if answer.status_code == 404:
        LOGGER.warning("trixd answers fabric/topology with 404, so it has no fabric plugin; "
                       "the app scans the fabric by itself")
        return None
    if answer.status_code >= 400:
        raise trixd_client.Declined(trixd_said(answer), answer.status_code)
    topology = answer.json()
    ports = trixd_read('fabric/ports', CONFIGS['APP']['TRIXD_FABRIC_TIMEOUT'])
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

def get_graph_data():
    timeout = CONFIGS['APP']['IBNETDISCOVER_TIMEOUT']
    try:
        process = subprocess.run(
            CONFIGS['APP']['IBNETDISCOVER_CMD'] , stdout=subprocess.PIPE, stderr=subprocess.PIPE, shell=True,
            timeout=timeout
        )
    except subprocess.TimeoutExpired:
        LOGGER.error(f"ibnetdiscover did not finish within {timeout} seconds")
        raise Exception(
            f"The InfiniBand fabric scan did not finish within {timeout} seconds. The fabric may be very "
            "large, or the subnet manager may not be responding."
        )
    if process.returncode != 0:
        stderr = process.stderr.decode("utf-8").strip()
        LOGGER.error(f"ibnetdiscover exited {process.returncode}: {stderr}")
        if process.returncode == 127:
            raise Exception(
                "The <strong>ibnetdiscover</strong> command is not available on this machine. "
                "It ships in the <strong>infiniband-diags</strong> package."
            )
        raise Exception(
            f"The InfiniBand fabric scan failed (exit code {process.returncode})."
            f"<details><summary>Details</summary><pre>{escape(stderr)}</pre></details>"
        )

    ibnetdiscover_output = process.stdout.decode("utf-8")    
    return ibnetdiscover_output





@app.route("/")
def index_route():
    """
    Route to get the index page.
    """

    page = render_template("index.html", content="")
    if not trixd_here():
        return page
    trixd = trixd_client.Trixd()
    # a refused sign-in shows at once, as the password prompt or trixd's message
    trixd.token()
    return trixd_client.show_source(page, trixd.source)

@app.route("/graph", methods=["GET"])
def graph_route():
    """
    Route to get the graph.
    """

    graph = trixd_graph() if trixd_here() else None
    if graph is None:
        notice = fabric_unavailable()
        if notice:
            LOGGER.info(f"Fabric not scanned: {notice['message']}")
            return jsonify({"nodes": [], "links": [], "state": get_graph_state(), "notice": notice})

        graph_data = get_graph_data()
        prometheus_data = get_prometheus_data()
        graph = _parse_graph(graph_data, prometheus_data)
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
        result = (trixd_call('GET', f'luna/{uri}', CONFIGS['APP']['TRIXD_ACTION_TIMEOUT']) if trixd_here()
                  else Rest().get_raw(uri))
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
    Each node's Slurm state as the page reads it: from trixd, else from scontrol here.
    """
    if not trixd_here():
        return Helper().slurm_info()
    answer = trixd_call('GET', 'slurm/nodes/state', CONFIGS['APP']['TRIXD_ACTION_TIMEOUT'])
    if answer.status_code >= 400:
        return {"status": False, "response": trixd_said(answer)}
    return {"status": True, "response": slurm_states(answer.json())}


def slurm_change(action: str, names: list, node_list: str) -> dict:
    """
    Drain or resume nodes through trixd, which checks the person's role and keeps the
    audit; else with sudo scontrol here. Answers as Helper does.
    """
    if not trixd_here():
        helper = Helper()
        change = helper.slurm_drain if action == "drain" else helper.slurm_resume
        return change(node_list=node_list)
    body = {"names": names, "reason": DRAIN_REASON} if action == "drain" else {"names": names}
    answer = trixd_call('POST', f'slurm/nodes/actions/{action}', CONFIGS['APP']['TRIXD_ACTION_TIMEOUT'], body)
    if answer.status_code >= 400:
        return {"status": False, "response": trixd_said(answer)}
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
                        slurm_resume = slurm_change("resume", [data_node], data_node)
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
                    slurm_drain = slurm_change("drain", [data_node], data_node)
                    if slurm_drain["status"] is True:
                        message = {"status": True, "data": f"Node {data_node} has been DRAINED successfully."}
                    else:
                        message = {"status": False, "data": f"Failed to DRAIN Node {data_node}. Reason: {slurm_drain['response']}"}
                elif action == "resume":
                    message = {"status": False, "data": f"Node {data_node} is already in IDLE state. Cannot RESUME it."}
        else:
            message = {"status": False, "data": f"Node {data_node} is not found in Slurm Node List."}
    else:
        if slurm_nodes["status"] is True:
            node_info = {n["name"]: n for n in slurm_nodes["response"] if "name" in n}
            node_list = []
            for node in data:
                info = node_info.get(node, {})
                state = info.get("state")
                reason = info.get("reason")
                if state == "drain" and reason != "IB Analyzer drained node":
                    continue
                node_list.append(node)
            try:
                node_list = hostlist.collect_hostlist(data, silently_discard_bad = False)
            except hostlist.BadHostlist as bad_hostlist_exception:
                message = {"status": False, "data": bad_hostlist_exception}
                return message
            if action == "drain":
                slurm_drain = slurm_change("drain", data, node_list)
                if slurm_drain["status"] is True:
                    message = {"status": True, "data": f"Node {node_list} has been DRAINED successfully."}
                else:
                    message = {"status": False, "data": f"Failed to DRAIN Node {node_list}. Reason: {slurm_drain['response']}"}
            elif action == "resume":
                slurm_resume = slurm_change("resume", data, node_list)
                if slurm_resume["status"] is True:
                    message = {"status": True, "data": f"Node {node_list} has been RESUMED successfully."}
                else:
                    message = {"status": False, "data": f"Failed to RESUME Node {node_list}. Reason: {slurm_resume['response']}"}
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


if __name__ == "__main__":
    from pprint import pprint
    
    pprint(get_prometheus_data())
    # app.run(host='0.0.0.0', port=7755, debug=True)
