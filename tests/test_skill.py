"""The radget skill in skills/radget matches the command line, the Slurm wrappers and the package version."""

import json
import re

import radget
from radget import cli
from tests.test_docs import REPO, SUBPARSERS, parsers

SKILL = REPO / "skills" / "radget"
PAGES = [SKILL / "SKILL.md", *sorted((SKILL / "references").glob("*.md"))]
MARKETPLACE = REPO / ".claude-plugin" / "marketplace.json"  # guard: allow no-ai-attribution
PLUGIN = SKILL / ".claude-plugin" / "plugin.json"  # guard: allow no-ai-attribution
# The keys every host of a skill accepts in its frontmatter (some refuse any other key).
PORTABLE_KEYS = {"name", "description", "license", "compatibility", "metadata", "allowed-tools"}


def frontmatter(text):
    head = text.split("---\n", 2)[1]
    return dict(line.split(": ", 1) for line in head.strip().splitlines())


def code(text):
    """Every code span and code block of a page."""
    return re.findall(r"```[a-z]*\n(.*?)```", text, re.S) + re.findall(r"`([^`\n]+)`", text)


def commands(text):
    """(module, options) for each radget command in the page's code: options up to the end of the command."""
    for chunk in code(text):
        for line in chunk.replace("\\\n", " ").splitlines():
            line = re.sub(r"(^|\s)#(?!SBATCH).*", "", line)  # a shell comment is prose
            for m in re.finditer(
                r"(?:(?<=/bin/)|(?<![\w./-]))radget ([a-z][a-z_]*|-[-\w]+)(.*?)(?=\||&&|;|\)|$)",
                line,
            ):
                yield m.group(1), re.findall(r"(?<![\w-])(--?[a-z][\w-]*)", m.group(2))


def known(module):
    return {s for p in parsers(module) for a in p._actions for s in a.option_strings}


def test_frontmatter_is_portable_and_says_when_to_use_it():
    meta = frontmatter((SKILL / "SKILL.md").read_text(encoding="utf-8"))
    assert set(meta) <= PORTABLE_KEYS, set(meta) - PORTABLE_KEYS
    assert meta["name"] == "radget"
    assert meta["description"].startswith("Use when") and len(meta["description"]) <= 1024


def test_every_command_in_the_skill_exists():
    top = {s for a in cli.build_parser()._actions for s in a.option_strings}
    seen = set()
    for page in PAGES:
        for module, opts in commands(page.read_text(encoding="utf-8")):
            if module.startswith("-"):
                assert module in top, f"{page.name}: radget {module}"
                continue
            assert module in SUBPARSERS, f"{page.name}: radget {module} is not a module"
            missing = set(opts) - known(module)
            assert not missing, f"{page.name}: radget {module} has no {sorted(missing)}"
            seen.add(module)
    assert {"search", "info", "idc", "manifest", "download", "verify", "cite"} <= seen


def test_every_option_the_skill_names_alone_exists():
    everything = {s for m in SUBPARSERS for s in known(m)}
    text = (SKILL / "SKILL.md").read_text(encoding="utf-8")
    alone = set(re.findall(r"`(--[a-z][\w-]*)", text))
    assert alone and alone <= everything, alone - everything


def test_the_slurm_page_names_real_wrappers_and_settings():
    text = (SKILL / "references" / "slurm.md").read_text(encoding="utf-8")
    for script in set(re.findall(r"slurm/([\w.]+\.(?:sh|sbatch))", text)):
        assert (REPO / "slurm" / script).is_file(), script
    wrappers = "\n".join(
        p.read_text(encoding="utf-8") for p in [REPO / "config.sh", *(REPO / "slurm").iterdir()]
    )
    for var in set(re.findall(r"\bIDC_[A-Z0-9_]+", text)):
        assert var in wrappers, f"{var} is not read by config.sh or slurm/"


def test_the_skill_names_only_pages_it_ships():
    text = (SKILL / "SKILL.md").read_text(encoding="utf-8")
    for name in set(re.findall(r"references/[\w.-]+\.md", text)):
        assert (SKILL / name).is_file(), name


def test_plugin_and_marketplace_agree_with_the_package():
    market = json.loads(MARKETPLACE.read_text(encoding="utf-8"))
    plugin = json.loads(PLUGIN.read_text(encoding="utf-8"))
    entry = next(p for p in market["plugins"] if p["name"] == "radget")
    assert (REPO / entry["source"]).resolve() == SKILL
    assert plugin["name"] == "radget" and plugin["version"] == radget.__version__
    assert plugin["license"] == "BSD-2-Clause"
