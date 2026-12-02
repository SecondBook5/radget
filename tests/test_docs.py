"""The documentation matches the command line: every option documented and shown in a worked example."""

import argparse
import re
import shutil
import subprocess
from pathlib import Path

import pytest

from radget import cli

REPO = Path(__file__).resolve().parent.parent
DOCS = REPO / "docs"
SHARED = {"--out", "--csv", "--quiet", "--root", "--data-root", "--manifest-root", "--config", "--release"}
SUBPARSERS = next(a for a in cli.build_parser()._actions if a.dest == "module").choices


def bash_blocks(text):
    return "\n".join(re.findall(r"```bash\n(.*?)```", text, re.S))


def parsers(module):
    """A module's parser, and those of its actions (radget catalog update, ...)."""
    yield SUBPARSERS[module]
    for action in SUBPARSERS[module]._actions:
        if isinstance(action, argparse._SubParsersAction):
            yield from action.choices.values()


def options(module):
    for parser in parsers(module):
        for action in parser._actions:
            if action.option_strings and action.dest != "help":
                yield action.option_strings


@pytest.mark.parametrize("module", sorted(SUBPARSERS))
def test_every_option_is_documented_and_shown(module):
    page = (DOCS / f"{module}.md").read_text()
    examples = bash_blocks(page)
    for strings in options(module):
        long = next(s for s in strings if s.startswith("--"))
        assert f"`{long}`" in page, f"docs/{module}.md does not document {long}"
        if long not in SHARED:
            assert any(re.search(rf"(?<![\w-]){re.escape(s)}(?![\w-])", examples) for s in strings), (
                f"docs/{module}.md has no example using {long}"
            )
    assert "(options.md)" in page, f"docs/{module}.md does not link the common options"


def test_shared_options_have_examples_on_one_page():
    examples = bash_blocks((DOCS / "options.md").read_text())
    for long in SHARED:
        short = {"--out": "-o", "--quiet": "-q"}.get(long)
        assert long in examples or (short and re.search(rf"(?<![\w-]){short}(?![\w-])", examples)), long


def test_every_page_is_in_the_navigation():
    nav = (REPO / "mkdocs.yml").read_text().split("nav:", 1)[1]
    for page in DOCS.glob("*.md"):
        assert page.name in nav, f"{page.name} is not in mkdocs.yml's nav"


# Folders and hosts of the cluster radget grew up on, spelled in pieces so that this file does not name them.
SITE_STRINGS = ("/data" + "1/", "chaun" + "zt1", "isx" + "fer", "msk" + "cc.org")


def test_public_pages_name_no_site_paths():
    for path in [REPO / "README.md", *DOCS.glob("*.md")]:
        text = path.read_text()
        for site in SITE_STRINGS:
            assert site not in text, f"{path.name} names a site path ({site})"


@pytest.mark.skipif(not shutil.which("git") or not (REPO / ".git").exists(), reason="not a git checkout")
def test_no_tracked_file_names_a_site_path():
    """A site's folders belong in its own local/ folder, which is not part of radget: nothing else names them."""
    tracked = subprocess.run(["git", "ls-files"], cwd=REPO, capture_output=True, text=True, check=True).stdout.split()
    found = []
    for name in tracked:
        if name.startswith("local/"):
            continue
        try:
            text = (REPO / name).read_text()
        except (UnicodeDecodeError, FileNotFoundError):
            continue  # a binary file, or one removed and not yet committed
        found += [f"{name}: {site}" for site in SITE_STRINGS if site in text]
    assert not found, found


def test_the_tcga_and_cptac_guide_lists_every_cohort_and_what_it_leaves_out():
    from radget import registry

    page = (DOCS / "tcga_cptac.md").read_text()
    cohorts = [d for d in registry.load().values() if d.dataset_id.startswith(("tcga_", "cptac_"))]
    assert len(cohorts) == 46
    for d in cohorts:
        assert f"`{d.dataset_id}`" in page, d.dataset_id
        for c in d.companions:
            assert c.accession in page, (d.dataset_id, c.accession)
        for sentence in d.not_fetched:
            assert sentence in page, d.dataset_id
