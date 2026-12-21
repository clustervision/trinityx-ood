"""
What the app imports is on the controller: its requirements.txt, and the two packages the
ood-apps role installs for it (trinity/config-slurm tasks/wheels.yml). The tile fails to
start on any other.
"""

import ast
import os
import re
import sys

APP = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
INSTALLED_FOR_IT = {"trinityx_config_blocks", "trinityx_config_slurm"}
# Where a requirement is imported under another name, or comes with one.
IMPORTED_AS = {"pyjwt": {"jwt"}, "flask": {"flask", "markupsafe"}}


def _imported() -> dict:
    found = {}
    for folder, dirs, files in os.walk(APP):
        dirs[:] = [d for d in dirs if d not in ("tests", "static", "templates", "assets")]
        for name in (f for f in files if f.endswith(".py")):
            path = os.path.join(folder, name)
            with open(path, encoding="utf-8") as handle:
                tree = ast.parse(handle.read())
            for node in ast.walk(tree):
                names = ([alias.name for alias in node.names] if isinstance(node, ast.Import)
                         else [node.module] if isinstance(node, ast.ImportFrom) and not node.level
                         else [])
                for module in names:
                    found.setdefault(module.split(".")[0], os.path.relpath(path, APP))
    return found


def test_every_import_is_one_the_installer_provides():
    with open(os.path.join(APP, "requirements.txt"), encoding="utf-8") as handle:
        required = {re.split(r"[\s=<>~!\[;]", line.strip(), maxsplit=1)[0].lower()
                    for line in handle if line.strip() and not line.startswith("#")}
    provided = set(INSTALLED_FOR_IT) | set(sys.stdlib_module_names)
    provided |= {name for req in required for name in IMPORTED_AS.get(req, {req})}
    provided |= {os.path.splitext(entry)[0] for entry in os.listdir(APP)}
    missing = {module: where for module, where in _imported().items() if module not in provided}
    assert not missing, f"imported but not installed on the controller: {missing}"
