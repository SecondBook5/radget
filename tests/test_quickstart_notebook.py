"""examples/quickstart.ipynb: it installs this release, its calls fit radget, and it holds no outputs."""

import ast
import inspect
import json
from pathlib import Path

import radget

REPO = Path(__file__).resolve().parent.parent
NOTEBOOK = REPO / "examples" / "quickstart.ipynb"


def code_cells():
    return [
        cell for cell in json.loads(NOTEBOOK.read_text())["cells"] if cell["cell_type"] == "code"
    ]


def test_it_installs_the_release():
    first = "".join(code_cells()[0]["source"])
    assert first.startswith("%pip install ")
    assert f'"radget @ git+https://github.com/SecondBook5/radget@v{radget.__version__}"' in first


def test_every_radget_call_fits_its_function():
    calls = []
    for cell in code_cells()[1:]:
        for node in ast.walk(ast.parse("".join(cell["source"]))):
            function = node.func if isinstance(node, ast.Call) else None
            if isinstance(function, ast.Attribute) and ast.unparse(function.value) == "radget":
                args = [None] * len(node.args)
                inspect.signature(getattr(radget, function.attr)).bind(
                    *args, **{k.arg: None for k in node.keywords}
                )
                calls.append(function.attr)
    assert {"search", "info", "download", "verify", "cite"} <= set(calls)


def test_it_is_committed_without_outputs():
    """Outputs would put images and local paths into the repository."""
    assert all(cell["outputs"] == [] and cell["execution_count"] is None for cell in code_cells())


def test_the_readme_links_it():
    assert (
        "colab.research.google.com/github/SecondBook5/radget/blob/main/examples/quickstart.ipynb"
        in (REPO / "README.md").read_text(encoding="utf-8")
    )
