"""
test_trixd_writes.py — TRIX-2539

The tile writes none of the Slurm files: a save, a restore and the manager switch go
through trixd, which is stood in for at requests.Session.request (conftest), and the six
files must be byte-equal afterwards. trixd's refusals reach the page in its own words.
"""

import json
from urllib.parse import parse_qs, urlsplit

import pytest

PAGE_STAMP = {'nodes': '1' * 64, 'partitions': '2' * 64, 'gres': '3' * 64}
PAGE_RULES = '4' * 64
OUTSIDE = '# a line of the site, outside the blocks\n'


def _blocks(manager):
    return ("#### Defaults Managed block start ####\n"
            "#### Defaults Managed block end   ####\n\n"
            f"#### {manager} Managed block start ####\n"
            f"#### {manager} Managed block end   ####\n")


@pytest.fixture
def files(slurm_files):
    """The six files as a test starts: the site's line in each, the backups older."""
    def write(manager='TrinityX'):
        for name, path in slurm_files.items():
            with open(path, 'w') as handle:
                handle.write(OUTSIDE + _blocks(manager) + ('# older\n' if name.endswith('_bkp') else ''))
        return {path: open(path, 'rb').read() for path in slurm_files.values()}
    return write


def _unchanged(slurm_files, before):
    return {path: open(path, 'rb').read() for path in slurm_files.values()} == before


def _save(client, body=None):
    configuration = {'hw_presets': [], 'gres_presets': [], 'nodes': [], 'partitions': [],
                     'stamp': PAGE_STAMP, 'rules': PAGE_RULES}
    return client.post('/json/configuration/save', data=json.dumps({**configuration, **(body or {})}),
                       content_type='application/json')


def _message(answer):
    return parse_qs(urlsplit(answer.get_json()['redirect']).query)['message'][0]


def _paths(trixd):
    return [path for _method, path, _body in trixd.asked]


def test_a_save_is_previewed_saved_and_applied_through_trixd(client, trixd, files, slurm_files):
    before = files()
    trixd.answers['slurm/files/actions/preview'] = (200, {'states': ['node001', 'node002'], 'refused': ''})
    answer = _save(client)
    assert _unchanged(slurm_files, before)
    assert _paths(trixd) == ['slurm/files/actions/preview', 'slurm/files/actions/save',
                             'slurm/files/actions/apply']
    preview, save, _apply = (body for _method, _path, body in trixd.asked)
    assert (preview['mode'], preview['stamp']) == ('save', PAGE_STAMP)
    assert save['texts'] == preview['texts']
    assert (save['stamp'], save['rules'], save['judged']) == (PAGE_STAMP, PAGE_RULES, ['node001', 'node002'])
    assert sorted(save['texts']) == ['gres', 'nodes', 'partitions']
    assert all(text.startswith(OUTSIDE) for text in save['texts'].values())
    assert answer.status_code == 200
    assert _message(answer) == 'Configuration saved and applied. Nodes whose State changed: node001, node002.'


def test_a_refusal_in_the_preview_is_answered_409_in_trixds_words(client, trixd, files, slurm_files):
    before = files()
    trixd.answers['slurm/files/actions/preview'] = (200, {'states': [], 'refused': '<b>stale</b>: reload'})
    answer = _save(client)
    assert _unchanged(slurm_files, before)
    assert _paths(trixd) == ['slurm/files/actions/preview']
    assert (answer.status_code, answer.get_json()['message']) == (409, '&lt;b&gt;stale&lt;/b&gt;: reload')


@pytest.mark.parametrize('status, said', [(403, 'this needs manager; carol holds reader'),
                                          (502, 'writing gres.conf failed; what the helper wrote is put back')])
def test_a_refused_save_keeps_trixds_status_and_words_and_is_not_applied(client, trixd, files, slurm_files,
                                                                          status, said):
    before = files()
    trixd.answers['slurm/files/actions/save'] = (status, {'message': said})
    answer = _save(client)
    assert _unchanged(slurm_files, before)
    assert _paths(trixd) == ['slurm/files/actions/preview', 'slurm/files/actions/save']
    assert (answer.status_code, answer.get_json()['message']) == (status, said)


def test_a_reader_gets_trixds_refusal_of_the_save(client, trixd, files, slurm_files):
    before = files()
    trixd.answers['slurm/files/actions/preview'] = (403, {'message': 'this needs manager; carol holds reader'})
    answer = _save(client)
    assert _unchanged(slurm_files, before)
    assert (answer.status_code, answer.get_json()['message']) == (403, 'this needs manager; carol holds reader')


def test_a_saved_configuration_whose_apply_is_refused_is_answered_as_saved(client, trixd, files, slurm_files):
    before = files()
    trixd.answers['slurm/files/actions/apply'] = (502, {'message': 'scontrol refused: <line 3>'})
    answer = _save(client)
    assert _unchanged(slurm_files, before)
    assert answer.status_code == 502
    said = answer.get_json()
    assert said.get('saved') is True
    assert said.get('stamp') == trixd.NEW_STAMP
    assert said['message'] == ('The Slurm files are written, but slurmctld has not read them: '
                               'scontrol refused: &lt;line 3&gt;')


def test_an_apply_trixd_does_not_answer_is_answered_as_saved(client, trixd, files, slurm_files):
    import requests
    files()
    trixd.answers['slurm/files/actions/apply'] = requests.exceptions.ReadTimeout('read timed out')
    answer = _save(client)
    assert answer.status_code == 503
    said = answer.get_json()
    assert said.get('saved') is True
    assert said['message'].startswith('The Slurm files are written, but whether slurmctld has read '
                                      'them is not known: trixd did not answer: read timed out')


def test_a_save_trixd_does_not_answer_writes_nothing(client, trixd, files, slurm_files):
    import requests
    before = files()
    trixd.answers['slurm/files/actions/preview'] = requests.exceptions.ConnectionError('refused')
    answer = _save(client)
    assert _unchanged(slurm_files, before)
    assert answer.status_code == 503
    assert answer.get_json()['message'].startswith('trixd did not answer: refused')


def test_a_generator_failure_sends_nothing(client, trixd, files, slurm_files, slurm_app, monkeypatch):
    before = files()
    monkeypatch.setattr(slurm_app.Generate, 'all_configs', lambda self, nodes, configs, manager: False)
    answer = _save(client)
    assert _unchanged(slurm_files, before)
    assert trixd.asked == []
    assert answer.status_code == 500
    assert answer.get_json()['message'].startswith('Problem encountered during saving configuration')


def test_in_configurator_mode_the_texts_carry_the_configurators_block(client, trixd, files, slurm_files,
                                                                     slurm_app, monkeypatch):
    before = files('TrinityX-OOD')
    generated = []
    monkeypatch.setattr(slurm_app.Generate, 'all_configs',
                        lambda self, nodes, configs, manager: generated.append((manager, configs)) or True)
    _save(client)
    assert _unchanged(slurm_files, before)
    assert [manager for manager, _configs in generated] == ['TrinityX-OOD']
    assert not set(generated[0][1].values()) & set(slurm_files.values())
    texts = trixd.asked[0][2]['texts']
    assert all('#### TrinityX-OOD Managed block start ####' in text for text in texts.values())


def test_a_restore_is_previewed_restored_and_applied_through_trixd(client, trixd, files, slurm_files):
    before = files()
    trixd.answers['slurm/files/actions/preview'] = (200, {'states': ['node003'], 'refused': ''})
    answer = client.post('/json/configuration/restore', data=json.dumps({'stamp': PAGE_STAMP, 'rules': PAGE_RULES}),
                         content_type='application/json')
    assert _unchanged(slurm_files, before)
    assert trixd.asked == [
        ('POST', 'slurm/files/actions/preview', {'mode': 'restore', 'stamp': PAGE_STAMP}),
        ('POST', 'slurm/files/actions/restore', {'stamp': PAGE_STAMP, 'rules': PAGE_RULES, 'judged': ['node003']}),
        ('POST', 'slurm/files/actions/apply', None),
    ]
    assert _message(answer) == 'Configuration backup restored and applied. Nodes whose State changed: node003.'


@pytest.mark.parametrize('manager, to', [('OOD', 'configurator'), ('default', 'luna')])
def test_the_manager_switch_is_trixds_handover(client, trixd, files, slurm_files, manager, to):
    before = files()
    answer = client.post('/set_manager', data=json.dumps({'manager': manager, 'stamp': PAGE_STAMP}),
                         content_type='application/json')
    assert _unchanged(slurm_files, before)
    assert trixd.asked == [('POST', 'slurm/files/actions/handover', {'to': to, 'stamp': PAGE_STAMP})]
    assert (answer.status_code, answer.get_json()) == (200, {'stamp': trixd.NEW_STAMP})


def test_a_handover_to_luna_says_whether_trixds_render_wrote(client, trixd, files):
    files()
    trixd.answers['slurm/files/actions/handover'] = (200, {'owner': 'luna', 'rendered': False,
                                                           'stamp': trixd.NEW_STAMP})
    answer = client.post('/set_manager', data=json.dumps({'manager': 'default', 'stamp': PAGE_STAMP}),
                         content_type='application/json')
    assert answer.get_json() == {'stamp': trixd.NEW_STAMP, 'rendered': False}
    page = client.get('/?unrendered=1').get_data(as_text=True)
    assert 'trixd&#39;s render has not written Luna&#39;s nodes into the Slurm files yet' in page


def test_a_refused_handover_keeps_trixds_status_and_words(client, trixd, files, slurm_files):
    before = files()
    trixd.answers['slurm/files/actions/handover'] = (409, {'message': 'the slurm files are the configurator\'s already'})
    answer = client.post('/set_manager', data=json.dumps({'manager': 'OOD', 'stamp': PAGE_STAMP}),
                         content_type='application/json')
    assert _unchanged(slurm_files, before)
    assert (answer.status_code, answer.get_json()['message']) == (409, 'the slurm files are the configurator&#39;s already')


def test_the_page_carries_trixds_stamp_and_rules_and_says_why(client, trixd, files):
    files()
    trixd.answers['slurm/files'] = (200, {'why': ['the helper <is> not installed'], 'granted': '',
                                          'stamp': PAGE_STAMP, 'rules': PAGE_RULES})
    page = client.get('/').get_data(as_text=True)
    assert 'const slurmLoaded = ' in page
    loaded = page.split('const slurmLoaded = ', 1)[1].split(';</script>', 1)[0]
    assert json.loads(loaded) == {'stamp': PAGE_STAMP, 'rules': PAGE_RULES}
    assert 'the helper &lt;is&gt; not installed' in page


def test_the_page_loads_when_trixd_refuses_the_files(client, trixd, files):
    files()
    trixd.answers['slurm/files'] = (403, {'message': 'this needs reader; carol holds none'})
    answer = client.get('/')
    assert answer.status_code == 200
    assert 'this needs reader; carol holds none' in answer.get_data(as_text=True)


def test_no_route_writes_the_slurm_files(client, trixd, files, slurm_files, slurm_app, monkeypatch, tmp_path):
    # the preview and the test render into the person's home: not this test's to touch
    monkeypatch.setenv('HOME', str(tmp_path))
    before = files()
    body = json.dumps({'hw_presets': [], 'gres_presets': [], 'nodes': [], 'partitions': [],
                       'manager': 'OOD', 'stamp': PAGE_STAMP, 'rules': PAGE_RULES})
    called = []
    for rule in slurm_app.app.url_map.iter_rules():
        if rule.arguments:
            continue
        method = 'GET' if 'GET' in rule.methods else 'POST'
        client.open(rule.rule, method=method, data=body, content_type='application/json')
        called.append(rule.rule)
    assert '/json/configuration/save' in called and '/set_manager' in called
    assert _unchanged(slurm_files, before)
