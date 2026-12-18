"""
test_error_handling.py — TRIX-1883, TRIX-2393

Regression tests for the error paths that used to kill the WSGI worker with
sys.exit() (surfacing as a bare 'error' in OnDemand) or render a non-existent
error.html. They must now raise a descriptive Exception so the global
wrap_errors handler returns {"message": ...}. A refused trixd sign-in answers
its reason with 401, never 500, and an error trixd answers a call with keeps
trixd's status.
"""

import importlib.util
import os
import sys
import types

import pytest


# ── app.validate_home_directory (before_request) ─────────────────────────

def test_before_request_asks_for_a_login_without_a_trixd_source(slurm_app, monkeypatch):
    # TRIX-2393: no peercred socket and no readable trixd ini: the password prompt
    monkeypatch.setattr(slurm_app.trixd_client, 'choose',
                        lambda where: slurm_app.trixd_client.LOGIN)
    slurm_app.HOME_ERROR = None
    with slurm_app.app.test_request_context('/json/configuration/nodes',
                                            headers={'Accept': 'application/json'}):
        response, status = slurm_app.validate_home_directory()
    assert status == 401
    assert response.get_json()['message'].startswith('You are not logged in to trixd: no peercred socket at ')


class Whoami:
    """trixd's answer to who the signed-in person is."""
    status_code = 200

    def __init__(self, role: str):
        self.held = {'principal': 'carol', 'role': role}

    def json(self) -> dict:
        return self.held


def _signed_in(slurm_app, monkeypatch, whoami, source=None):
    """Somebody is signed in to trixd, and trixd says who when asked."""
    asked = []
    monkeypatch.setattr(slurm_app.trixd_client, 'choose',
                        lambda where: source or slurm_app.trixd_client.PEERCRED)
    monkeypatch.setattr(slurm_app.trixd_client.Trixd, 'call',
                        lambda self, method, path, body=None: asked.append((method, path)) or whoami)
    slurm_app.HOME_ERROR = None
    return asked


def _gate(slurm_app, path='/json/configuration/save', method='POST'):
    """What the before_request answers: None, an answer, or the refusal it raised."""
    with slurm_app.app.test_request_context(path, method=method, headers={'Accept': 'application/json'}):
        try:
            return slurm_app.validate_home_directory()
        except slurm_app.trixd_client.Refused as refusal:
            return slurm_app.trixd_refused(refusal)


@pytest.mark.parametrize('role', ['none', 'reader', 'operator', 'manager'])
def test_before_request_leaves_who_may_change_what_to_trixd(slurm_app, monkeypatch, role):
    # TRIX-2539: the tile opens for whoever is signed in; trixd and Luna refuse the changes
    asked = _signed_in(slurm_app, monkeypatch, Whoami(role))
    for path, method in (('/', 'GET'), ('/json/configuration/save', 'POST')):
        assert _gate(slurm_app, path, method) is None, f'{role} got no {path}'
    assert asked == []


def _refuse(slurm_app, monkeypatch, reason):
    def token(self, fresh=False):
        raise slurm_app.trixd_client.Refused(reason)
    monkeypatch.setattr(slurm_app.trixd_client, 'choose',
                        lambda where: slurm_app.trixd_client.CONFIG)
    monkeypatch.setattr(slurm_app.trixd_client.Trixd, 'token', token)
    slurm_app.HOME_ERROR = None


def test_a_refused_sign_in_on_the_page_answers_its_reason(slurm_app, monkeypatch):
    _refuse(slurm_app, monkeypatch, 'the account trixd is disabled')
    with slurm_app.app.test_client() as client:
        answer = client.get('/', headers={'Accept': 'text/html'})
    assert answer.status_code == 401
    assert b'the account trixd is disabled' in answer.data


def test_a_refused_sign_in_on_a_call_answers_its_reason_not_500(slurm_app, monkeypatch):
    def refused():
        raise slurm_app.trixd_client.Refused('the account trixd is disabled')
    # an account is there, so the gate passes and the refusal comes from the call itself
    _signed_in(slurm_app, monkeypatch, Whoami('manager'), slurm_app.trixd_client.CONFIG)
    monkeypatch.setattr(slurm_app, 'get_luna_nodes', refused)
    with slurm_app.app.test_client() as client:
        answer = client.get('/json/luna/nodes', headers={'Accept': 'application/json'})
    assert answer.status_code == 401
    said = answer.get_json()['message']
    assert said.startswith('the account trixd is disabled. Tried: trixd address ')
    assert 'peercred socket ' in said


def _helpers_as_shipped(slurm_app, monkeypatch):
    """helpers.py itself; the conftest stands in for it because of its parsers."""
    for name, parser in (('trinityx_config_manager', None), ('trinityx_config_manager.parsers', None),
                         ('trinityx_config_manager.parsers.ood_slurm_partitions', 'OODSlurmPartitionsConfigParser'),
                         ('trinityx_config_manager.parsers.ood_slurm_nodes', 'OODSlurmNodesConfigParser')):
        module = types.ModuleType(name)
        if parser:
            setattr(module, parser, object)
        monkeypatch.setitem(sys.modules, name, module)
    spec = importlib.util.spec_from_file_location(
        'helpers_as_shipped', os.path.join(os.path.dirname(slurm_app.__file__), 'helpers.py'))
    helpers = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(helpers)
    return helpers


def test_an_error_trixd_answers_the_node_list_with_keeps_its_status_not_500(slurm_app, monkeypatch):
    class Answer:
        status_code = 403
        text = '{"message": "this needs reader; you hold none"}'
    monkeypatch.setattr(slurm_app.trixd_client, 'choose',
                        lambda where: slurm_app.trixd_client.CONFIG)
    monkeypatch.setattr(slurm_app.trixd_client.Trixd, 'call',
                        lambda self, method, path, body=None:
                        Whoami('manager') if path == 'auth/whoami' else Answer())
    monkeypatch.setattr(slurm_app, 'get_luna_nodes',
                        _helpers_as_shipped(slurm_app, monkeypatch).get_luna_nodes)
    with slurm_app.app.test_client() as client:
        answer = client.get('/json/luna/nodes', headers={'Accept': 'application/json'})
    assert answer.status_code == 403
    assert 'this needs reader; you hold none' in answer.get_json()['message']


def test_before_request_bad_home_raises(slurm_app):
    slurm_app.HOME_ERROR = 'the home directory is broken'
    with slurm_app.app.test_request_context('/json/configuration/nodes'):
        with pytest.raises(Exception) as exc:
            slurm_app.validate_home_directory()
    assert 'home directory is broken' in str(exc.value)


def test_wrap_errors_formats_message(slurm_app):
    with slurm_app.app.test_request_context('/'):
        response, status = slurm_app.wrap_errors(Exception('boom detail'))
    assert status == 500
    assert response.get_json()['message'] == 'boom detail'
