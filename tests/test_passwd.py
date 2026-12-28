"""
test_passwd.py - TRIX-2572

The Change Password app runs passwd as the person and asks nothing of Luna: its page opens
for a person who cannot read the apps' luna.ini, and none of its files names that file. A
HOME that is missing is still told to the person.
"""

import os
import sys
import types

from conftest import ROOT, load

FORM = 'id="CurrentPassword"'


def page(home, monkeypatch) -> str:
    """The app's first page for a person with this HOME; passwd itself is never run."""
    monkeypatch.setenv('HOME', str(home))
    monkeypatch.setitem(sys.modules, 'pexpect', types.ModuleType('pexpect'))
    app, = load('passwd', 'app')
    return app.app.test_client().get('/').get_data(as_text=True)


def test_the_form_opens_without_luna_ini(tmp_path, monkeypatch):
    body = page(tmp_path, monkeypatch)
    assert FORM in body
    assert 'Luna Configuration File' not in body


def test_no_file_of_the_app_names_luna_ini():
    folder = os.path.join(ROOT, 'passwd')
    named = []
    for name in sorted(os.listdir(folder)):
        if name.endswith('.py'):
            with open(os.path.join(folder, name), encoding='utf-8') as source:
                if 'luna.ini' in source.read():
                    named.append(name)
    assert named == []


def test_a_missing_home_is_still_told(tmp_path, monkeypatch):
    body = page(tmp_path / 'gone', monkeypatch)
    assert FORM not in body
    assert 'home directory' in body
