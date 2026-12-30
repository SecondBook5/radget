"""The documentation matches the command line: every option documented and shown in a worked example."""

import argparse
import ast
import re
import shlex
import shutil
import subprocess
from pathlib import Path

import pytest

from radget import cli
from radget.discovery import vocabulary, words
from radget.errors import RadgetError

REPO = Path(__file__).resolve().parent.parent
DOCS = REPO / "docs"
SHARED = {
    "--out",
    "--csv",
    "--quiet",
    "--root",
    "--data-root",
    "--manifest-root",
    "--config",
    "--release",
}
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
    page = (DOCS / f"{module}.md").read_text(encoding="utf-8")
    examples = bash_blocks(page)
    for strings in options(module):
        long = next(s for s in strings if s.startswith("--"))
        assert f"`{long}`" in page, f"docs/{module}.md does not document {long}"
        if long not in SHARED:
            assert any(
                re.search(rf"(?<![\w-]){re.escape(s)}(?![\w-])", examples) for s in strings
            ), f"docs/{module}.md has no example using {long}"
    assert "(options.md)" in page, f"docs/{module}.md does not link the common options"


def test_shared_options_have_examples_on_one_page():
    examples = bash_blocks((DOCS / "options.md").read_text(encoding="utf-8"))
    for long in SHARED:
        short = {"--out": "-o", "--quiet": "-q"}.get(long)
        assert long in examples or (
            short and re.search(rf"(?<![\w-]){short}(?![\w-])", examples)
        ), long


def test_every_page_is_in_the_navigation():
    nav = (REPO / "mkdocs.yml").read_text(encoding="utf-8").split("nav:", 1)[1]
    for page in DOCS.glob("*.md"):
        assert page.name in nav, f"{page.name} is not in mkdocs.yml's nav"


# Folders and hosts of the cluster radget grew up on, spelled in pieces so that this file does not name them.
SITE_STRINGS = ("/data" + "1/", "chaun" + "zt1", "isx" + "fer", "msk" + "cc.org")


def test_public_pages_name_no_site_paths():
    for path in [REPO / "README.md", *DOCS.glob("*.md")]:
        text = path.read_text(encoding="utf-8")
        for site in SITE_STRINGS:
            assert site not in text, f"{path.name} names a site path ({site})"


@pytest.mark.skipif(
    not shutil.which("git") or not (REPO / ".git").exists(), reason="not a git checkout"
)
def test_no_tracked_file_names_a_site_path():
    """A site's folders belong in its own local/ folder, which is not part of radget: nothing else names them."""
    tracked = subprocess.run(
        ["git", "ls-files"], cwd=REPO, capture_output=True, text=True, check=True
    ).stdout.split()
    found = []
    for name in tracked:
        if name.startswith("local/"):
            continue
        try:
            text = (REPO / name).read_text(encoding="utf-8")
        except (UnicodeDecodeError, FileNotFoundError):
            continue  # a binary file, or one removed and not yet committed
        found += [f"{name}: {site}" for site in SITE_STRINGS if site in text]
    assert not found, found


def test_the_tcga_and_cptac_guide_lists_every_cohort_and_what_it_leaves_out():
    from radget import registry

    page = (DOCS / "tcga_cptac.md").read_text(encoding="utf-8")
    cohorts = [d for d in registry.load().values() if d.dataset_id.startswith(("tcga_", "cptac_"))]
    assert len(cohorts) == 46
    for d in cohorts:
        assert f"`{d.dataset_id}`" in page, d.dataset_id
        for c in d.companions:
            assert c.accession in page, (d.dataset_id, c.accession)
        for sentence in d.not_fetched:
            assert sentence in page, d.dataset_id


def dataset_row(d):
    """A registered dataset's row of docs/datasets.md."""
    source = d.source if d.accession == d.dataset_id else f"{d.source} {d.accession}"
    asks = (["yes"] if d.confirm else []) + [
        f"its {c.source} companion" for c in d.companions if c.confirm
    ]
    return (
        f"| `{d.dataset_id}` | {d.title} | {source} | {d.licence} | {', and '.join(asks) or 'no'} |"
    )


def test_the_list_of_datasets_is_the_registrys():
    from radget import registry

    datasets = registry.load().values()
    page = (DOCS / "datasets.md").read_text(encoding="utf-8")
    assert [line for line in page.splitlines() if line.startswith("| `")] == [
        dataset_row(d) for d in datasets
    ]
    assert f"The {len(datasets)} datasets" in page
    readme = (REPO / "README.md").read_text(encoding="utf-8")
    assert "(docs/datasets.md)" in readme and f"{len(datasets)} datasets" in readme


def test_the_page_of_selected_datasets_names_every_one_that_asks_for_a_confirmation():
    from radget import registry

    (bullet,) = re.findall(
        r"^- \*\*Non-commercial:\*\*.*$",
        (DOCS / "selected_datasets.md").read_text(encoding="utf-8"),
        re.M,
    )
    asking = {d.dataset_id for d in registry.load().values() if d.confirm}
    assert set(re.findall(r"`([a-z0-9_]+)`", bullet)) == asking


# What words.read takes of radget find's options; the others (limit, out, collection...) do not change the reading.
READ_OPTIONS = (
    "exact",
    "andor",
    "modality",
    "method",
    "age_min",
    "age_max",
    "sex",
    "contrast",
    "registered",
)


def find_examples(page):
    """The (example, words, options) of every radget find example of a page: commands in its bash blocks and in its
    text, and radget.find calls in its Python blocks."""
    text = (DOCS / page).read_text(encoding="utf-8")
    parser = cli.build_parser()
    commands = [
        (line, True) for line in bash_blocks(text).splitlines() if line.startswith("radget find")
    ]
    commands += [(command, False) for command in re.findall(r"`(radget find [^`]+)`", text)]
    for command, block in commands:
        a = parser.parse_args(shlex.split(command, comments=True)[1:])
        if (
            block or a.words
        ):  # the text also names the command alone ("radget find --exact"), which is no example
            yield command, a.words, {name: getattr(a, name) for name in READ_OPTIONS}
    for block in re.findall(r"```python\n(.*?)```", text, re.S):
        for node in ast.walk(ast.parse(block)):
            if isinstance(node, ast.Call) and ast.unparse(node.func) == "radget.find":
                typed = ast.literal_eval(node.args[0]) if node.args else []
                options = {
                    k.arg: ast.literal_eval(k.value) for k in node.keywords if k.arg in READ_OPTIONS
                }
                yield ast.unparse(node), [typed] if isinstance(typed, str) else typed, options


@pytest.mark.parametrize("page", ["find.md", "terms.md"])
def test_every_find_example_reads_on_the_bundled_term_table(page):
    examples = list(find_examples(page))
    assert examples
    for example, typed, options in examples:
        try:
            words.read(typed, **options)
        except RadgetError as e:
            pytest.fail(f"docs/{page}: {example}: {e}")


def _reached(query):
    out = set()
    for clause in query.clauses:
        out |= {term for _, term in clause.terms}
        if clause.seg_pairs:
            out |= set(clause.seg_pairs[0]) | set(clause.seg_pairs[1])
    return out


def test_find_md_shows_what_its_first_example_prints():
    page = (DOCS / "find.md").read_text(encoding="utf-8")
    _, typed, options = next(find_examples("find.md"))
    (shown,) = re.findall(r"^understood: .*$", page, re.M)
    assert shown == "understood: " + " · ".join(words.read(typed, **options).understood)


def test_the_words_and_terms_find_md_cites_are_those_of_the_bundled_table():
    """Each word in "How words are read" is one radget find knows, each near miss is as it prints, each IDC term is in
    the table, and a term a structure's bullet cites is reached by that bullet's words; so is each `--exact` finding."""
    page = (DOCS / "find.md").read_text(encoding="utf-8")
    known = {t.term for t in vocabulary.table()}
    for typed, found in re.findall(r"`--exact (\w+)` finds ([^.]+)\.", page):
        reached = _reached(words.read([typed], exact=True))
        assert set(re.findall(r"`([^`]+)`", found)) <= reached, typed
    section = page.split("\n# How words are read\n", 1)[1].split("\n# ", 1)[0]
    for line in (line for line in section.splitlines() if line.lstrip().startswith("- ")):
        cited, reached = set(), set()
        for item in re.findall(r"`([^`]+)`", line):
            if item.startswith("--exact "):
                assert words.read([item.removeprefix("--exact ").strip('"')], exact=True).clauses, (
                    item
                )
            elif item.startswith("-"):
                continue  # another option
            elif " → " in item:
                assert item in words.read([item.split(" → ")[0]]).understood, item
            elif item.startswith("..."):
                assert any(term.endswith(item.removeprefix("...")) for term in known), item
            elif item in known and item != item.lower():
                cited.add(item)
            else:
                try:
                    reached |= _reached(words.read([item]))
                except (
                    RadgetError
                ) as e:  # some words stop the search on purpose (neck, carcinoma); none is unknown
                    assert "does not know" not in str(e), (item, str(e))
        if line.startswith("  - "):  # a structure's bullet: its words reach the terms it cites
            assert cited <= reached, (line[:40], cited - reached)


@pytest.mark.parametrize("page", ["README.md", "docs/index.md"])
def test_a_quick_start_downloads_only_pilots(page):
    """A visitor pastes the whole block: a download with no limit can be gigabytes."""
    text = (REPO / page).read_text(encoding="utf-8")
    quick = re.split(r"(?m)^## ", text[text.index("\n## Quick start\n") + 1 :])[1]
    downloads = [
        line
        for line in quick.splitlines()
        if line.startswith(("radget download", "radget.download"))
    ]
    assert downloads and all("limit" in line for line in downloads), downloads


def test_the_generated_pages_are_what_the_script_writes():
    """Run python docs/tables.py after changing the registry, harmonization.toml or a recipe."""
    import runpy

    for name, text in runpy.run_path(str(DOCS / "tables.py"))["pages"]().items():
        assert (DOCS / name).read_text(encoding="utf-8") == text, f"run docs/tables.py for {name}"
