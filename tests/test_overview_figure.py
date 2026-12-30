"""The overview figure of the README: every command it shows is one radget accepts, and the SVG is up to date."""

import ast
import inspect
import runpy
import shlex
from pathlib import Path

import pytest

import radget
from radget import cli

FIGURES = Path(__file__).resolve().parent.parent / "docs" / "figures"
figure = runpy.run_path(str(FIGURES / "overview.py"))
CARDS = figure["CARDS"]


@pytest.mark.parametrize("card", CARDS, ids=lambda card: card.module)
def test_the_command_line_shown_parses(card):
    words = shlex.split(card.shell)
    assert words[:2] == ["radget", card.module]
    cli.build_parser().parse_args(words[1:])


@pytest.mark.parametrize("card", CARDS, ids=lambda card: card.module)
def test_the_python_line_shown_fits_the_function(card):
    call = ast.parse(card.python, mode="eval").body
    name = ast.unparse(call.func).removeprefix("radget.")
    assert name == card.module or name.startswith(f"{card.module}_")  # an action of the module
    args = [ast.literal_eval(a) for a in call.args]
    kwargs = {k.arg: ast.literal_eval(k.value) for k in call.keywords}
    inspect.signature(getattr(radget, name)).bind(*args, **kwargs)


def test_the_svg_is_what_the_script_draws():
    assert (FIGURES / "overview.svg").read_text(encoding="utf-8") == figure["draw"]()


def test_the_readme_shows_the_figure():
    assert "docs/figures/overview.svg" in (FIGURES.parent.parent / "README.md").read_text(
        encoding="utf-8"
    )
