"""
test_shipped.py

What the app reads at run time is shipped with it: every setting it indexes and every
template it renders.
"""


def test_every_app_setting_the_code_uses_is_shipped(app_module, settings, settings_path):
    import re
    source = open(app_module.__file__.replace('.pyc', '.py'), encoding='utf-8').read()
    used = set(re.findall(r"CONFIGS\['APP'\]\['(\w+)'\]", source))
    assert used, "no APP settings found — the pattern this test scans for has changed"
    assert used <= set(settings), f"missing from {settings_path}: {used - set(settings)}"


# ── every template the app renders must be shipped with it ───────────────

def test_every_rendered_template_exists(app_module):
    import os
    import re
    source = open(app_module.__file__.replace('.pyc', '.py'), encoding='utf-8').read()
    rendered = set(re.findall(r'render_template\(\s*["\'](.+?)["\']', source))
    assert rendered, "no rendered templates found — the pattern this test scans for has changed"
    template_dir = os.path.join(os.path.dirname(app_module.__file__), 'templates')
    missing = [name for name in rendered if not os.path.isfile(os.path.join(template_dir, name))]
    assert not missing, f"rendered but not shipped: {missing}"


SWITCH_AND_HOST = """
Switch\t36 "S-0000000000000001"\t\t# "switch01" base port 0
[1]\t"H-0000000000000002"[1]\t\t# "node001 HCA-1"

Ca\t1 "H-0000000000000002"\t\t# "node001 HCA-1"
[1]\t"S-0000000000000001"[1]\t\t# "switch01"
"""
