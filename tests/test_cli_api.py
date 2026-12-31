"""The command line and the Python API mirror each other; setup and migrate."""

import errno
import importlib
import inspect
import json
import os
import re
import shlex
import shutil
import stat
import subprocess
import sys
import tomllib
from pathlib import Path

import pytest

import radget
from radget import api, cli, deps, output
from radget.cohort import pipeline
from radget.discovery.annotation_search import METHOD_NOTE, RTSTRUCT_NOTE
from radget.errors import RadgetError
from tests import fake_index, registry_helpers, site_helpers, stand_in
from tests.fake_index import FakeClient, FakeIndex, contoured

MODULES = [
    "search",
    "discover",
    "capabilities",
    "check",
    "find",
    "info",
    "list",
    "manifest",
    "download",
    "verify",
    "cite",
    "setup",
    "migrate",
    "idc",
    "tcia",
    "synapse",
    "geo",
    "gdc",
    "pdc",
    "direct",
    "zenodo",
    "midrc",
    "import",
    "unpack",
    "clinical",
    "cohort",
    "catalog",
    "terms",
]
ACTIONS = {  # radget catalog <action> is radget.catalog_<action>
    "catalog": ["update", "mine", "promote"],
    "cohort": ["list", "show", "create", "report", "download", "verify", "export", "query"],
    "terms": ["draft", "promote"],
}
CLI_ONLY = {
    "out",
    "csv",
    "quiet",
    "shell",
    "help",
    "module",
    "action",
    "no_images",
    "no_companions",
    "download",
}
RENAMED = {"no_images": "images", "no_companions": "companions", "no_check_links": "check_links"}
REPO = Path(__file__).resolve().parent.parent


def subparsers():
    parser = cli.build_parser()
    action = next(a for a in parser._actions if a.dest == "module")
    return action.choices


def commands():
    """Every command as (its name, its parser, its Python function): a module, or catalog <action>."""
    for name, parser in subparsers().items():
        nested = next((a.choices for a in parser._actions if a.dest == "action"), None)
        if nested is None:
            yield name, parser, getattr(radget, name)
        else:
            for action, sub in nested.items():
                yield f"{name} {action}", sub, getattr(radget, f"{name}_{action}")


def test_every_module_is_a_function_with_the_same_name():
    assert sorted(subparsers()) == sorted(MODULES)
    names = [name for name, _, _ in commands()]
    nested = [f"{m} {a}" for m, actions in ACTIONS.items() for a in actions]
    assert sorted(names) == sorted([m for m in MODULES if m not in ACTIONS] + nested)
    for name, _, fn in commands():
        assert callable(fn), name


@pytest.mark.parametrize("command", [name for name, _, _ in commands()])
def test_options_are_function_arguments(command):
    _, parser, fn = next(c for c in commands() if c[0] == command)
    params = set(inspect.signature(fn).parameters)
    for action in parser._actions:
        dest = action.dest
        if dest in ("help",):
            continue
        name = RENAMED.get(dest, dest)
        if dest in CLI_ONLY and name not in params:
            continue
        assert name in params, (
            f"radget {command} --{dest} has no argument {name!r} in {fn.__name__}()"
        )


def test_tcia_takes_no_name_and_an_optional_value_for_files():
    parse = cli.build_parser().parse_args
    assert (parse(["tcia"]).collection, parse(["tcia"]).files) == (None, None)
    assert parse(["tcia", "x", "--files"]).files == "*"
    narrowed = parse(["tcia", "x", "--files", "*.csv", "--accept-licence", "-d"])
    assert (narrowed.files, narrowed.accept_licence, narrowed.download) == ("*.csv", True, True)


def run(*args):
    return subprocess.run([sys.executable, "-m", "radget", *args], capture_output=True, text=True)


def test_list_info_shell_and_cite_from_the_command_line(
    site,
):  # the site file reaches the command through the environment
    r = run("list", "--csv", "-q")
    assert r.returncode == 0 and r.stdout.splitlines()[1].startswith("nlst,")
    r = run("info", "tcga_luad", "-q")
    info = json.loads(r.stdout)[0]
    assert info["companions"][0]["accession"] == "TCGA-LUAD"
    assert Path(info["paths"]["images"]).as_posix().endswith("tcga_luad/images")
    r = run("info", "nlst", "--shell")
    images = shlex.quote(str(Path(f"{site_helpers.NLST}/inputs/dicom")))
    assert f"COLL_DATA={images}" in r.stdout and "COLL_LAYOUT=legacy_nlst" in r.stdout
    r = run("cite", "coltea", "--format", "bibtex")
    assert "@article{ristea2023cytran" in r.stdout


def test_errors_exit_2_with_a_message():
    r = run("info", "no_such_dataset")
    assert r.returncode == 2 and "'no_such_dataset' is not in" in r.stderr and r.stdout == ""


def test_version_gives_radgets_citation_and_names_the_inspiration():
    r = run("--version")
    assert r.stdout.startswith(f"radget {radget.__version__}") and "gget" in r.stdout
    assert "Book AJ. radget: efficient retrieval of public medical imaging datasets" in r.stdout


def test_cite_without_datasets_cites_radget_and_gget():
    for args in ((), ("radget",)):
        r = run("cite", *args)
        assert r.returncode == 0
        assert f"(version {radget.__version__})" in r.stdout and "PMID: 36610989" in r.stdout
    bib = run("cite", "--format", "bibtex").stdout
    assert "@software{radget," in bib and "@article{luebbert2023gget" in bib
    with_data = run("cite", "coltea").stdout
    assert (
        with_data.index("Coltea") < with_data.index("radget (the software)")
        and "luebbert" not in with_data.lower()
    )


def test_radgets_citation_matches_citation_cff():
    cite = importlib.import_module("radget.citations")

    cff = (REPO / "CITATION.cff").read_text(encoding="utf-8")

    def field(name):
        line = next(line for line in cff.splitlines() if line.strip().startswith(name))
        return line.split(":", 1)[1].strip().strip('"')

    assert field("title:") == cite.TITLE
    assert field("version:") == radget.__version__
    assert field("date-released:")[:4] == cite.YEAR
    assert (field("- family-names:"), field("given-names:")) == cite.AUTHOR[:2]
    assert field("affiliation:") == cite.AFFILIATION
    assert field("repository-code:") == cite.URL
    assert f"year = {{{cite.YEAR}}}" in cite.software("bibtex")
    for page in ("README.md", "docs/index.md"):
        assert f"\n{cite.software_text()}\n" in (REPO / page).read_text(encoding="utf-8"), page


def test_the_changelog_opens_with_the_release_citation_cff_dates():
    text = (REPO / "CHANGELOG.md").read_text(encoding="utf-8")
    released = re.search(
        r"^date-released: (\S+)$", (REPO / "CITATION.cff").read_text(encoding="utf-8"), re.M
    ).group(1)
    assert re.findall(r"^## (.*)$", text, re.M)[:2] == [
        "[Unreleased]",
        f"[{radget.__version__}] - {released}",
    ]
    for link in re.findall(r"^## \[(.*?)\]", text, re.M):
        assert f"\n[{link}]: https://github.com/SecondBook5/radget/" in text, link


def test_the_version_is_pyprojects():
    project = tomllib.loads((REPO / "pyproject.toml").read_text(encoding="utf-8"))["project"]
    assert project["name"] == "radget" and project["version"] == radget.__version__


def test_install_lines_name_the_release_and_only_github():
    """radget is not on PyPI, where its name is free: anyone could publish something there under it."""
    installs = 0
    for path in [
        *REPO.glob("*.md"),
        *REPO.glob("docs/*.md"),
        *REPO.glob("skills/**/*.md"),
        *REPO.glob("src/**/*.py"),
    ]:
        text = path.read_text()
        if path.name == "CHANGELOG.md":
            continue
        assert not re.search(r"pip install (-U )?\"?radget", text), path
        for ref in re.findall(r"git\+https://github\.com/SecondBook5/radget(\S*?)\"", text):
            assert ref == f"@v{radget.__version__}", path
            installs += 1
    assert installs >= 3


@pytest.mark.skipif(
    sys.platform == "win32", reason="Windows folders have no mode that takes write access away"
)
def test_a_folder_that_cannot_be_written_is_one_line_and_exit_2(tmp_path):
    locked = tmp_path / "locked"
    locked.mkdir(mode=0o500)
    try:
        r = subprocess.run(
            [
                sys.executable,
                "-m",
                "radget",
                "manifest",
                "coltea",
                "--root",
                str(locked / "cohorts"),
            ],
            capture_output=True,
            text=True,
        )
    finally:
        locked.chmod(0o700)
    if os.geteuid() == 0:
        pytest.skip("root can write anywhere")
    assert r.returncode == 2 and r.stdout == ""
    assert len(r.stderr.strip().splitlines()) == 1, r.stderr
    assert (
        "Permission denied" in r.stderr
        and "RADGET_ROOT" in r.stderr
        and "Traceback" not in r.stderr
    )


@pytest.mark.skipif(sys.platform != "win32", reason="a drive letter with nothing behind it")
def test_a_data_root_on_a_missing_drive_is_one_line_and_exit_2():
    drive = next(d for d in "QRSTUVWXYZ" if not os.path.exists(f"{d}:/"))
    r = run("manifest", "coltea", "--root", f"{drive}:\\cohorts")
    assert r.returncode == 2 and r.stdout == ""
    assert len(r.stderr.strip().splitlines()) == 1, r.stderr
    assert "RADGET_ROOT" in r.stderr and "Traceback" not in r.stderr


def test_run_modules_also_write_their_result_with_out(tmp_path, site):
    out = tmp_path / "plan.json"
    result = api.migrate("nlst", root=tmp_path / "cohorts", out=out, verbose=False)
    assert json.loads(out.read_text()) == json.loads(json.dumps(result))


def test_search_writes_csv_to_a_file(tmp_path):
    out = tmp_path / "hits.csv"
    r = run("search", "lung", "-m", "CT", "-l", "5", "--csv", "-o", str(out), "-q")
    assert r.returncode == 0 and r.stdout == ""
    assert out.read_text().splitlines()[0].startswith("name,radget_dataset,radget_source")


@pytest.mark.parametrize(
    "write", [lambda out: api.cite(["nlst"], out=out), lambda out: api.info("nlst", out=out)]
)
def test_out_replaces_a_file_whole_or_not_at_all(tmp_path, monkeypatch, write):
    out, link = tmp_path / "r.json", tmp_path / "link.json"
    out.write_text("old")
    out.chmod(0o600)
    link.symlink_to(out)
    with monkeypatch.context() as m:
        m.setattr(Path, "write_text", lambda *args, **kwargs: pytest.fail("written in place"))
        m.setattr(os, "replace", lambda *args: (_ for _ in ()).throw(OSError("full")))
        with pytest.raises(OSError, match="full"):
            write(out)
    assert out.read_text() == "old"
    write(link)
    assert "nlst" in out.read_text().lower() and link.is_symlink()
    assert (
        stand_in.has_mode(out, 0o600) and len(list(tmp_path.iterdir())) == 2
    )  # a private file stays so


def test_out_never_replaces_a_read_only_file(tmp_path):
    """radget makes what it downloads read-only: a mistyped -o must not replace a scan."""
    scan = tmp_path / "scan.dcm"
    scan.write_text("pixels")
    scan.chmod(0o444)
    r = run("cite", "nlst", "-q", "-o", str(scan))
    assert r.returncode == 2 and r.stderr.startswith(f"radget cite: cannot write {scan}: ")
    assert scan.read_text() == "pixels" and scan.stat().st_mode & 0o777 == 0o444


def test_out_keeps_the_mode_of_the_file_it_replaces(tmp_path):
    out = tmp_path / "shared.json"
    out.write_text("old")
    out.chmod(0o664)
    output.save("new", out)
    assert out.read_text() == "new" and stand_in.has_mode(out, 0o664)


def test_out_replaces_a_file_in_a_folder_it_cannot_write_to(tmp_path):
    out = tmp_path / "shared.json"
    out.write_text("old")
    tmp_path.chmod(0o555)
    try:
        output.save("new", out)
    finally:
        tmp_path.chmod(0o755)
    assert out.read_text() == "new"


def test_an_out_that_cannot_be_written_is_one_line_and_exit_2(tmp_path):
    (tmp_path / "file").write_text("")
    out = tmp_path / "file" / "r.txt"
    r = run("cite", "nlst", "-q", "-o", str(out))
    assert r.returncode == 2 and r.stderr.startswith(f"radget cite: cannot write {out}: ")
    assert len(r.stderr.splitlines()) == 1


@pytest.mark.skipif(sys.platform != "win32", reason="NUL is a device of Windows")
def test_out_may_be_a_windows_device():
    r = run("cite", "nlst", "-q", "-o", "NUL")
    assert r.returncode == 0 and r.stdout == "" and r.stderr == ""


@pytest.mark.skipif(sys.platform == "win32", reason="Windows has no /dev/stdout")
def test_out_may_be_a_pipe(tmp_path):
    r = run("cite", "nlst", "-q", "-o", "/dev/stdout")
    assert r.returncode == 0 and "NLST" in r.stdout
    with open(tmp_path / "r.txt", "w", encoding="utf-8") as fh:
        subprocess.run(
            [sys.executable, "-m", "radget", "cite", "nlst", "-q", "-o", "/dev/stdout"], stdout=fh
        )
    assert "NLST" in (tmp_path / "r.txt").read_text()


def test_python_api_returns_dataframes_or_records():
    df = radget.list()
    assert "dataset_id" in df.columns and len(df) == len(radget.list(json=True))
    assert (
        radget.search("lidc", limit=1, json=True, verbose=False)[0]["radget_dataset"] == "lidc_idri"
    )


def test_status_codes():
    assert cli._status({"passed": False}) == 1
    assert cli._status({"images": {"shards": [{"failed": 1, "stopped": 0}]}}) == 1
    assert cli._status({"images": {"shards": [{"failed": 0, "stopped": 0}]}}) == 0
    assert cli._status("text") == 0
    assert cli._status([{"result": "ok"}, {"result": "failed"}]) == 1
    assert cli._status([{"result": "ok"}, {"result": "not tried"}]) == 0  # --max-mb asks for it


def test_setup_check_reports_without_installing(monkeypatch):
    called = []
    monkeypatch.setattr(deps.subprocess, "run", lambda *a, **k: called.append(a))
    monkeypatch.setattr(
        deps.importlib.util, "find_spec", lambda name: None if name == "gdown" else object()
    )
    out = deps.setup("direct", check=True)
    assert out["missing_modules"] == ["gdown"] and out["ready"] is False and not called
    monkeypatch.setattr(
        deps.subprocess,
        "run",
        lambda cmd, **kw: called.append(cmd) or type("R", (), {"returncode": 0}),
    )
    deps.setup("direct")
    assert called[0][-1] == "gdown==6.5.1"
    monkeypatch.setenv("SYNAPSE_AUTH_TOKEN", "secret-value")
    syn = deps.setup("synapse", check=True)
    assert syn["token_set"] is True and "secret-value" not in json.dumps(syn)
    with pytest.raises(RadgetError):
        deps.setup("ftp")


def test_setup_tcia_says_whether_ascli_is_installed(tmp_path, monkeypatch):
    monkeypatch.setenv("PATH", str(tmp_path))
    got = deps.setup("tcia", check=True)
    assert got["ascli"] is False and got["ready"]  # only IBM Aspera packages need it
    stand_in.program(tmp_path, "ascli", "")
    assert deps.setup("tcia", check=True)["ascli"] is True


def test_setup_runs_no_pip_py_planted_in_the_current_folder(tmp_path, monkeypatch):
    (tmp_path / "pip.py").write_text("print('planted')")
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(deps.importlib.util, "find_spec", lambda name: None)
    real, ran = subprocess.run, []

    def run(
        cmd, **kw
    ):  # the interpreter as radget starts it, with --version in place of what it would install
        ran.append(
            real([*cmd[: cmd.index("install")], "--version"], capture_output=True, text=True, **kw)
        )
        return ran[-1]

    monkeypatch.setattr(deps.subprocess, "run", run)
    deps.setup("direct")
    assert ran and "planted" not in ran[0].stdout


def test_setup_pins_match_requirements():
    req = {}
    for line in (REPO / "requirements.txt").read_text(encoding="utf-8").splitlines():
        if "==" in line and not line.startswith("#"):
            name, version = line.split("==")
            req[name.strip()] = version.strip()
    for pins in deps.PACKAGES.values():
        for pin in pins:
            name, version = pin.split("==")
            assert req.get(name) == version, pin


LEGACY = """
[datasets.oldtoy]
title = "Old toy"
summary = "A legacy-layout dataset."
source = "idc"
accession = "tinyfake"
modalities = ["CT"]
body_regions = ["chest"]
licence = "CC BY 4.0"
citation = "Made up."
layout = "legacy_nlst"
download = ["ct", "seg"]
[datasets.oldtoy.legacy]
data_root = "{base}/inputs/dicom"
manifest_root = "{base}/manifest"
logs = "{base}/logs"
[datasets.oldtoy.groups]
ct = {{ modalities = ["CT"] }}
seg = {{ modalities = ["SEG"] }}
expert = {{ analysis_results = ["tiny_expert_masks"] }}
"""


@pytest.mark.skipif(fake_index.duckdb is None, reason="duckdb (an idc-index dependency) is missing")
def test_migrate_plans_then_moves_with_verification(tmp_path, monkeypatch):
    from tests.test_idc_golden import tiny_index

    base = tmp_path / "old"
    config = registry_helpers.write(
        tmp_path / "d.toml", tmp_path / "cohorts", LEGACY.format(base=base.as_posix())
    )
    monkeypatch.setenv("RADGET_CONFIG", str(config))
    client = fake_index.FakeClient(tiny_index())
    fake_index.build("oldtoy", client)
    mdir = base / "manifest" / "idc_v25"
    for shard in sorted(
        mdir.glob("shard_*.csv")
    ):  # put every series in place, as a finished download would
        for row in __import__("csv").DictReader(shard.open()):
            folder = base / "inputs" / "dicom" / row["relpath"]
            folder.mkdir(parents=True)
            (folder / "1.dcm").write_bytes(b"x" * round(float(row["series_size_MB"]) * 1e6))
    plan = api.migrate("oldtoy", verbose=False)
    assert plan["execute"] is False and not (tmp_path / "cohorts").exists()
    assert plan["moves"][0]["to"] == str(tmp_path / "cohorts" / "oldtoy" / "images")
    with fake_index.fixed_provenance():
        done = api.migrate("oldtoy", execute=True, verbose=False)
    assert done["verified_before"] and done["verified_after"] and done["passed"]
    new = tmp_path / "cohorts" / "oldtoy"
    assert (new / "manifests" / "idc" / "v25" / "summary.json").exists() and not mdir.exists()
    assert list((new / "manifests" / "idc" / "v25").glob("migration_*.json"))
    assert "layout = 'standard'" in done["next_step"]
    with pytest.raises(RadgetError, match="exists already"):
        api.migrate("oldtoy", execute=True, verbose=False)


@pytest.mark.skipif(fake_index.duckdb is None, reason="duckdb (an idc-index dependency) is missing")
def test_a_migration_whose_files_fail_the_verification_after_it_exits_1(tmp_path, monkeypatch):
    from tests.test_idc_golden import tiny_index

    migrate = importlib.import_module("radget.cohort.migration")
    base = tmp_path / "old"
    config = registry_helpers.write(
        tmp_path / "d.toml", tmp_path / "cohorts", LEGACY.format(base=base.as_posix())
    )
    fake_index.build("oldtoy", fake_index.FakeClient(tiny_index()), config=config)
    for shard in sorted((base / "manifest" / "idc_v25").glob("shard_*.csv")):
        for row in __import__("csv").DictReader(shard.open()):
            (base / "inputs" / "dicom" / row["relpath"]).mkdir(parents=True)
            (base / "inputs" / "dicom" / row["relpath"] / "1.dcm").write_bytes(b"x")
    real = migrate.move

    def losing_one(pairs):  # a series folder vanishes during the move
        real(pairs)
        shutil.rmtree(next((tmp_path / "cohorts" / "oldtoy" / "images").glob("*/*/*")))

    monkeypatch.setattr(migrate, "move", losing_one)
    out = tmp_path / "result.json"
    assert (
        cli.main(["migrate", "oldtoy", "--execute", "--config", str(config), "-q", "-o", str(out)])
        == 1
    )
    done = json.loads(out.read_text())
    assert done["passed"] is done["verified_after"] is False and done["verified_before"] is True
    assert "did not pass" in done["next_step"] and "incomplete.csv" in done["next_step"]


@pytest.mark.skipif(fake_index.duckdb is None, reason="duckdb (an idc-index dependency) is missing")
@pytest.mark.parametrize(
    "when", ["verify_manifest", "check"]
)  # during the verification, or after the checks
@pytest.mark.parametrize(
    "target", ["images", "DATASET.json"]
)  # rename replaces an empty folder, or any file
def test_a_target_that_appears_during_a_migration_is_never_replaced(
    tmp_path, monkeypatch, when, target
):
    from tests.test_idc_golden import tiny_index

    migrate = importlib.import_module("radget.cohort.migration")
    base, new = tmp_path / "old", tmp_path / "cohorts" / "oldtoy"
    config = registry_helpers.write(
        tmp_path / "d.toml", tmp_path / "cohorts", LEGACY.format(base=base.as_posix())
    )
    monkeypatch.setenv("RADGET_CONFIG", str(config))
    fake_index.build("oldtoy", fake_index.FakeClient(tiny_index()))
    for shard in sorted((base / "manifest" / "idc_v25").glob("shard_*.csv")):
        for row in __import__("csv").DictReader(shard.open()):
            (base / "inputs" / "dicom" / row["relpath"]).mkdir(parents=True)
            (base / "inputs" / "dicom" / row["relpath"] / "1.dcm").write_bytes(b"x")
    card = base / "manifest" / "DATASET.json"
    card.write_text("the dataset's card")
    before = sorted(base.rglob("*"))
    real, calls = getattr(migrate, when), []

    def and_then(*args, **kwargs):
        result = real(*args, **kwargs)
        calls.append(when)
        if len(calls) == (2 if when == "check" else 1):
            new.mkdir(parents=True)
            (new / target).write_text("theirs") if target == "DATASET.json" else (
                new / target
            ).mkdir()
        return result

    monkeypatch.setattr(migrate, when, and_then)
    with pytest.raises(RadgetError, match="nothing was moved"):
        api.migrate("oldtoy", execute=True, verbose=False)
    assert [p.name for p in new.iterdir() if p.is_file() or not list(p.iterdir())] == [target]
    assert target == "images" or (new / target).read_text() == "theirs"
    assert set(before) <= set(base.rglob("*")) and card.read_text() == "the dataset's card"


def test_migrate_refuses_a_standard_dataset(tmp_path):
    with pytest.raises(RadgetError, match="already uses the standard layout"):
        api.migrate("tcga_luad", root=tmp_path, verbose=False)


STANDARD = LEGACY.replace('layout = "legacy_nlst"\n', "").replace(
    '[datasets.oldtoy.legacy]\ndata_root = "{base}/inputs/dicom"\nmanifest_root = "{base}/manifest"\n'
    'logs = "{base}/logs"\n',
    "",
)


@pytest.mark.skipif(fake_index.duckdb is None, reason="duckdb (an idc-index dependency) is missing")
def test_migrate_moves_a_collection_from_the_previous_layout(tmp_path, monkeypatch):
    # nlst_download put IDC collections in <root>/source_dicom/<id>, <root>/manifests/idc/<id>/idc_<release>
    # and <root>/logs/idc/<id>; the manifests are byte-identical, so a rename is all a move needs.
    from tests.test_idc_golden import tiny_index

    root = tmp_path / "cohorts"
    config = registry_helpers.write(tmp_path / "d.toml", root, STANDARD.format(base=""))
    monkeypatch.setenv("RADGET_CONFIG", str(config))
    fake_index.build("oldtoy", fake_index.FakeClient(tiny_index()))
    new_mdir = root / "oldtoy" / "manifests" / "idc" / "v25"
    old_mdir = root / "manifests" / "idc" / "oldtoy" / "idc_v25"
    old_mdir.parent.mkdir(parents=True)
    new_mdir.rename(old_mdir)
    for shard in sorted(old_mdir.glob("shard_*.csv")):
        for row in __import__("csv").DictReader(shard.open()):
            folder = root / "source_dicom" / "oldtoy" / row["relpath"]
            folder.mkdir(parents=True)
            (folder / "1.dcm").write_bytes(b"x" * round(float(row["series_size_MB"]) * 1e6))
    (root / "logs" / "idc" / "oldtoy").mkdir(parents=True)
    plan = api.migrate("oldtoy", verbose=False)
    assert plan["from_layout"] == "previous.nlst_download"
    assert [m["to"] for m in plan["moves"]] == [
        str(root / "oldtoy" / "images"),
        str(new_mdir),
        str(root / "oldtoy" / "logs"),
    ]
    with fake_index.fixed_provenance():
        done = api.migrate("oldtoy", execute=True, verbose=False)
    assert done["verified_before"] and done["verified_after"] and "--force" in done["next_step"]
    assert not (root / "source_dicom" / "oldtoy").exists() and (new_mdir / "summary.json").exists()
    assert api.verify("oldtoy", verbose=False)["passed"]
    with pytest.raises(RadgetError, match="nothing to move"):
        api.migrate("oldtoy", verbose=False)


def test_migrate_checks_every_pair_first_and_undoes_a_failed_move(tmp_path, monkeypatch):
    migrate = importlib.import_module("radget.cohort.migration")

    a1, a2, a3 = (tmp_path / "old" / n for n in ("one", "two", "three"))
    for a in (a1, a3):
        a.mkdir(parents=True)
    a2.symlink_to(a1)  # a folder kept elsewhere
    pairs = [
        (a1, tmp_path / "new" / "x" / "one"),
        (a2, tmp_path / "new" / "two"),
        (a3, tmp_path / "new" / "three"),
    ]
    migrate.check(
        pairs
    )  # targets whose parents do not exist yet are checked against their nearest parent
    devices = {a3: -1}
    monkeypatch.setattr(migrate, "_device", lambda p: devices.get(p, 0))
    with pytest.raises(RadgetError, match="different file systems"):
        migrate.check(pairs)
    monkeypatch.undo()
    real = os.rename

    def rename(a, b):
        if Path(a) == a3:
            raise OSError("simulated")
        real(a, b)

    monkeypatch.setattr(os, "rename", rename)
    with pytest.raises(RadgetError, match="undone"):
        migrate.move(pairs)
    assert a1.is_dir() and a2.is_dir() and a3.is_dir()
    assert not (tmp_path / "new" / "x" / "one").exists() and not (tmp_path / "new" / "two").exists()


@pytest.mark.skipif(not shutil.which("bash"), reason="bash not found")
def test_python_m_radget_help_lists_every_module():
    r = run("--help")
    for m in MODULES:
        assert m in r.stdout


def test_status_of_a_manifest_result_whose_shards_is_a_count():
    """A manifest result reports how many shards it wrote (an int), not shard runs (IRIS, 2026-11-16)."""
    from radget.cli import _status

    assert _status({"dataset": "x", "images": {"manifest_dir": "m", "shards": 2}}) == 0
    assert _status({"dataset": "x", "images": {"shards": [{"failed": 1}]}}) == 1
    assert (
        _status({"dataset": "x", "download": {"images": {"shards": [{"stopped": 0, "failed": 0}]}}})
        == 0
    )


def test_import_is_reachable_by_its_command_name():
    assert getattr(radget, "import") is radget.import_ is api.import_


def test_terms_are_asked_for_on_a_terminal_only(monkeypatch, tmp_path):
    from radget.errors import LicenceNotAccepted

    seen = []

    def download(dataset, *args, accept_licence=False, **kw):
        seen.append(accept_licence)
        if not accept_licence:
            raise LicenceNotAccepted(dataset, "non-commercial use only")
        return {"dataset": dataset}

    monkeypatch.setattr(api, "download", download)

    class Terminal:
        def __init__(self, answer, tty=True):
            self.answer, self.tty = answer, tty

        def isatty(self):
            return self.tty

        def readline(self):
            return self.answer

    monkeypatch.setattr(sys, "stdin", Terminal("yes\n"))
    assert cli.main(["download", "x", "-q", "-o", str(tmp_path / "r.json")]) == 0 and seen == [
        False,
        True,
    ]
    seen.clear()
    monkeypatch.setattr(sys, "stdin", Terminal("no\n"))
    assert cli.main(["download", "x", "-q"]) == 2 and seen == [False]
    seen.clear()
    monkeypatch.setattr(
        sys, "stdin", Terminal("yes\n", tty=False)
    )  # a Slurm job: no question, the error stands
    assert cli.main(["download", "x", "-q"]) == 2 and seen == [False]
    assert (
        cli.main(["download", "x", "-q", "--accept-licence", "-o", str(tmp_path / "r.json")]) == 0
    )


def test_status_of_an_import():
    assert (
        cli._status({"import": {"ok": 1, "failed": 0, "stopped": 0}, "verify": {"passed": True}})
        == 0
    )
    assert (
        cli._status({"import": {"ok": 0, "failed": 1, "stopped": 0}, "verify": {"passed": False}})
        == 1
    )


@pytest.fixture
def pedfake(tmp_path, monkeypatch, idc_terms, capsys):
    """The made-up pediatric collection: a registry that registers it, and the IDC tables behind radget find.

    A thymus is contoured on two 7-year-olds (the second contour made by hand) and a 45-year-old; a third child's
    contours name only the heart and a fourth's the left lobe of the liver. Yields the registry's path.
    """
    if fake_index.duckdb is None:
        pytest.skip("duckdb (an idc-index dependency) is missing")
    fx = FakeIndex()
    contoured(fx, patient=1, age="007Y")
    contoured(fx, patient=2, age="007Y", roi_algorithms=["MANUAL"])
    contoured(fx, patient=3, age="045Y")
    contoured(fx, patient=4, age="007Y", roi_names=["Heart"])
    contoured(fx, patient=5, age="007Y", roi_names=["Left lobe of liver"])
    monkeypatch.setattr(output.logger, "handlers", [])
    output.configure()  # the log goes to the stderr capsys holds, not to the one of the first test that logged
    config = registry_helpers.write(
        tmp_path / "d.toml", tmp_path / "cohorts", registry_helpers.PEDFAKE
    )
    with fake_index.installed(FakeClient(fx)):
        yield config


def patients(rows):
    """The patients of rows that share none (the rows of one collection differ by method)."""
    return sum(r["patients"] for r in rows)


def test_find_cli_and_python_give_the_same_rows(pedfake, capsys):
    assert cli.main(["find", "thymus", "-m", "CT", "--config", str(pedfake), "-q"]) == 0
    printed = json.loads(capsys.readouterr().out)

    rows = api.find("thymus", modality="CT", config=pedfake, json=True, verbose=False)

    assert printed == json.loads(json.dumps(rows))
    assert [(r["method"], r["patients"], r["radget_dataset"]) for r in printed] == [
        ("unknown", 2, "pedfake"),
        ("manual", 1, "pedfake"),
    ]
    assert radget.find is api.find
    frame = radget.find("thymus", config=pedfake, verbose=False)
    assert frame.columns[0] == "collection_id" and frame["patients"].tolist() == [2, 1]


def test_find_prints_how_it_read_the_words_on_stderr(pedfake, capsys):
    assert cli.main(["find", "thymus", "-m", "CT", "--config", str(pedfake)]) == 0
    printed = capsys.readouterr()

    assert "understood: image modality CT · structure thymus" in printed.err
    assert f"note: {RTSTRUCT_NOTE}" in printed.err and "2 matches" in printed.err
    assert (
        printed.err.index("understood:")
        < printed.err.index(RTSTRUCT_NOTE)
        < printed.err.index("2 matches")
    )
    assert patients(json.loads(printed.out)) == 3  # stdout holds only the rows
    assert "understood" not in printed.out and "matches" not in printed.out


def test_find_reads_plain_english_and_says_what_it_made_of_it(pedfake, capsys):
    assert (
        cli.main(["find", "pediatric CT with hand-drawn thymus contours", "--config", str(pedfake)])
        == 0
    )
    printed = capsys.readouterr()

    assert (
        "understood: age <= 17 · image modality CT · method manual · structure thymus"
        in printed.err
    )
    assert METHOD_NOTE in printed.err and "1 matches" in printed.err
    [row] = json.loads(printed.out)
    assert (row["method"], row["patients"], row["age_unknown"]) == ("manual", 1, 0)


def test_find_quiet_hides_the_count_but_not_how_the_words_were_read_or_the_caveats(pedfake, capsys):
    assert (
        cli.main(
            [
                "find",
                "pediatric thymus",
                "-m",
                "CT",
                "--method",
                "manual",
                "--config",
                str(pedfake),
                "-q",
            ]
        )
        == 0
    )
    printed = capsys.readouterr()

    assert (
        "understood: age <= 17 · image modality CT · method manual · structure thymus"
        in printed.err
    )
    assert f"note: {RTSTRUCT_NOTE}" in printed.err and f"note: {METHOD_NOTE}" in printed.err
    assert "matches" not in printed.err
    assert [r["patients"] for r in json.loads(printed.out)] == [1]  # stdout holds only the rows

    api.find("thymus", modality="CT", config=pedfake, verbose=False)  # the same in Python
    quiet = capsys.readouterr()
    assert "understood: image modality CT · structure thymus" in quiet.err
    assert f"note: {RTSTRUCT_NOTE}" in quiet.err and "matches" not in quiet.err and quiet.out == ""


def test_a_quoted_phrase_is_one_exact_word(pedfake, capsys):
    assert cli.main(["find", "--exact", "left lobe", "--config", str(pedfake), "-q"]) == 0
    printed = capsys.readouterr()

    assert 'understood: text "left lobe"' in printed.err
    assert [r["matched_terms"] for r in json.loads(printed.out)] == [["Left lobe of liver"]]


def test_find_options_reach_the_search(pedfake):
    def find(*words, **kwargs):
        return api.find(list(words) or None, config=pedfake, json=True, verbose=False, **kwargs)

    assert patients(find("thymus", collection="pedfake")) == 3
    assert patients(find("thymus", collection=["PedFake", "PEDFAKE"])) == 3
    with pytest.raises(RadgetError, match=r"^IDC has no collection 'other'"):
        find("thymus", collection="other")
    assert {r["radget_dataset"] for r in find("thymus", registered=True)} == {"pedfake"}
    assert patients(find("thymus", age_max=10)) == 2 and patients(find("thymus", age_min=10)) == 1
    assert find("thymus", sex="F") == [] and find("thymus", contrast=True) == []
    assert patients(find("thymus", method="manual")) == 1
    assert len(find("thymus", limit=1)) == 1
    assert patients(find(modality="CT", age_max=10)) == 4  # filters alone search every annotation
    assert [r["patients"] for r in find("liver", "thymus")] == [3, 1]
    assert find("liver", "thymus", andor="and") == []  # no structure set names both


def test_a_word_after_collection_is_named_in_the_error(pedfake, capsys):
    assert cli.main(["find", "--collection", "pedfake", "thymus", "--config", str(pedfake)]) == 2
    printed = capsys.readouterr()

    assert (
        "IDC has no collection 'thymus'" in printed.err
        and "give the words before --collection" in printed.err
    )
    assert printed.out == ""


def test_find_parser_takes_what_the_synopsis_gives():
    args = [
        "find",
        "liver",
        "tumour",
        "-m",
        "CT",
        "--method",
        "manual",
        "--age-min",
        "1.5",
        "--age-max",
        "17",
    ]
    args += [
        "--sex",
        "F",
        "--contrast",
        "--collection",
        "a",
        "b",
        "--registered",
        "--exact",
        "-ao",
        "and",
        "-l",
        "5",
    ]
    args += ["--config", "r.toml", "-o", "rows.csv", "--csv", "-q"]

    a = cli.build_parser().parse_args(args)

    assert a.words == ["liver", "tumour"] and (a.modality, a.method, a.sex) == ("CT", "manual", "F")
    assert (a.age_min, a.age_max, a.collection) == (1.5, 17.0, ["a", "b"])
    assert (a.contrast, a.registered, a.exact, a.andor, a.limit) == (True, True, True, "and", 5)
    assert cli.build_parser().parse_args(["find"]).words == []


def test_find_unknown_word_exits_with_the_error(idc_terms, capsys):
    assert cli.main(["find", "zzzz"]) == 2
    printed = capsys.readouterr()

    assert "zzzz" in printed.err and printed.err.startswith("radget find: ") and printed.out == ""
    with pytest.raises(RadgetError, match="zzzz"):
        api.find("zzzz", verbose=False)


def numbers():
    """Every option of every command that takes a whole number, as (the command's words, the option, its least)."""
    least = {"--shard": 0, "--min-citations": 0, "--grace-years": 0}
    for name, parser, _ in commands():
        for action in parser._actions:
            if action.type is not None and action.type is not float:
                yield (
                    name.split(),
                    action.option_strings[-1],
                    least.get(action.option_strings[-1], 1),
                )


@pytest.mark.parametrize(
    ("command", "option", "least"), [pytest.param(*n, id=f"{n[0]} {n[1]}") for n in numbers()]
)
def test_a_count_below_its_least_is_refused_on_the_command_line(command, option, least, capsys):
    """--limit 0 was once no limit at all (a pilot that fetched everything), and -w 0 a traceback."""
    for value in (str(least - 1), "-5", "1.5"):
        with pytest.raises(SystemExit) as e:
            cli.build_parser().parse_args([*command, "x", option, value])
        assert e.value.code == 2
        err = capsys.readouterr().err
        assert option in err and ("less than" in err or "not a whole number" in err)


def test_the_options_that_take_a_number_are_found():
    found = {option for _, option, _ in numbers()}
    assert {
        "--workers",
        "--limit",
        "--shards",
        "--shard",
        "--retries",
        "--s5-workers",
        "--timeout",
        "--size",
    } <= found


@pytest.mark.parametrize(
    ("call", "name"),
    [
        (lambda: api.search("lung", limit=0), "limit"),
        (lambda: api.find("thymus", limit=0), "limit"),
        (lambda: api.manifest("tcga_luad", shards=0, verbose=False), "shards"),
        (lambda: api.download("tcga_luad", limit=0, verbose=False), "limit"),
        (lambda: api.download("tcga_luad", limit=-1, verbose=False), "limit"),
        (lambda: api.download("tcga_luad", workers=0, verbose=False), "workers"),
        (lambda: api.download("tcga_luad", retries=0, verbose=False), "retries"),
        (lambda: api.download("tcga_luad", s5_workers=0, verbose=False), "s5_workers"),
        (lambda: api.download("tcga_luad", timeout=0, verbose=False), "timeout"),
        (lambda: api.download("tcga_luad", shard=-1, verbose=False), "shard"),
        (lambda: api.verify("tcga_luad", workers=0, verbose=False), "workers"),
        (lambda: api.migrate("nlst", workers=0, verbose=False), "workers"),
        (
            lambda: radget.direct(
                "https://example.invalid/f",
                download=True,
                sha256="0" * 64,
                size=-1,
                file_name="f",
                verbose=False,
            ),
            "size",
        ),
        (
            lambda: pipeline.Options(workers=8, limit=0),
            "limit",
        ),  # what the source modules pass theirs to
    ],
)
def test_a_count_below_its_least_is_refused_in_python(call, name, tmp_path, monkeypatch):
    monkeypatch.setenv("RADGET_ROOT", str(tmp_path))
    with pytest.raises(RadgetError, match=rf"^{name} must be \d or more"):
        call()
    assert not list(tmp_path.iterdir())


@pytest.mark.parametrize("command", [["list", "--csv"], ["cite", "lungfake"]])
def test_output_redirected_to_a_file_is_utf8(tmp_path, command):
    """Windows would write a redirected output in its own code page, which lacks most scripts."""
    words = "Łódź Δ 研究"
    table = registry_helpers.LUNGFAKE.replace("Lung fake", words).replace("Made up.", words)
    config = registry_helpers.write(tmp_path / "d.toml", tmp_path / "cohorts", table)
    env = {k: v for k, v in os.environ.items() if k not in ("PYTHONUTF8", "PYTHONIOENCODING")}
    with open(tmp_path / "out.txt", "wb") as fh:
        r = subprocess.run(
            [sys.executable, "-m", "radget", *command, "--config", str(config), "-q"],
            stdout=fh,
            stderr=subprocess.PIPE,
            env=env,
        )
    assert r.returncode == 0, r.stderr
    assert words in (tmp_path / "out.txt").read_text(encoding="utf-8")


def test_a_command_that_meets_a_path_too_long_for_windows_says_so(monkeypatch, capsys):
    def cannot(args):
        raise FileNotFoundError(errno.ENOENT, "No such file or directory", "C:/" + "x" * 300)

    monkeypatch.setattr(cli, "run_confirming", cannot)
    assert cli.main(["list"]) == 2
    said = capsys.readouterr().err
    assert len(said.splitlines()) == 1
    assert ("use a shorter data root" in said) is (sys.platform == "win32")


@pytest.mark.skipif(sys.platform == "win32", reason="Windows has no /dev/stdout")
@pytest.mark.parametrize("stream", ["/dev/stdout", "/dev/fd/1", "/proc/self/fd/1"])
def test_writing_to_an_open_stream_adds_to_what_the_shell_redirected(tmp_path, stream):
    if not Path(stream).exists():
        pytest.skip(f"no {stream} here")
    kept = tmp_path / "log.txt"
    kept.write_text("earlier\n")
    kept.chmod(0o640)
    code = f"from radget import output; output.save('result\\n', '{stream}', private=True)"
    with open(kept, "a", encoding="utf-8") as fh:
        print("before", file=fh, flush=True)
        subprocess.run([sys.executable, "-c", code], stdout=fh, check=True)
        print("after", file=fh)
    assert kept.read_text() == "earlier\nbefore\nresult\nafter\n"
    assert stat.S_IMODE(kept.stat().st_mode) == 0o640
