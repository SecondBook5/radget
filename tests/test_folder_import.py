"""radget import for a dataset only its owner gives out: a made-up folder, filed by path."""

import os
import signal
from types import SimpleNamespace

import pytest

from radget import api, cli, registry
from radget.cohort import folder_import, manifests
from radget.cohort.layout import paths_for
from radget.errors import AccessRefused, IntegrityError, LicenceNotAccepted, RadgetError
from radget.fetching import placement
from radget.sources import authorized
from tests import registry_helpers

OWNED = """
[datasets.owned]
title = "Owned fake"
summary = "Made-up MRI that its owner gives out."
source = "authorized"
accession = "owned"
modalities = ["MR"]
body_regions = ["pelvis"]
licence = "Its owner's own terms"
confirm = "your approved use only"
citation = "Made up."
download = ["mri", "synthetic_ct", "tables"]
clinical = ["*.csv"]
obtain = { url = "https://owner.example/ask", how = "Its owner approves each user.", version = "1.0.0" }
[datasets.owned.groups]
mri = { files = ["**/MR/image.nii.gz"] }
synthetic_ct = { files = ["**/sCT/*.nii.gz"] }
tables = { files = ["*.csv", "**/*.csv"] }
[datasets.owned.subjects]
patient = '(?:^|/)(P\\d+)/'
person = "owned:{}"
"""


@pytest.fixture
def config(tmp_path):
    return registry_helpers.write(tmp_path / "datasets.toml", tmp_path / "root", OWNED)


@pytest.fixture
def folder(tmp_path):
    """Two patients, one of them without a synthetic CT, a table, and what an operating system leaves."""
    top = tmp_path / "given"
    for path, data in {
        "base/P1/MR/image.nii.gz": b"mr 1",
        "base/P1/sCT/image.nii.gz": b"sct 1",
        "base/P2/MR/image.nii.gz": b"mr 2",
        "geometry.csv": b"id,mm\n1,2\n",
        "base/.DS_Store": b"x",
    }.items():
        (top / path).parent.mkdir(parents=True, exist_ok=True)
        (top / path).write_bytes(data)
    return top


def take(config, folder, **more):
    return api.import_("owned", folder, config=config, accept_licence=True, **more)


def files_of(config):
    ds = registry.get("owned", config)
    folder = paths_for(ds).manifest_dir("authorized", "1.0.0")
    return list(manifests.rows(folder, manifests.read_summary(folder)))


def test_nothing_is_fetched_and_the_way_to_get_it_is_said_before_any_terms(config):
    for ask in (api.manifest, api.download):
        with pytest.raises(AccessRefused, match=r"owner\.example/ask.*radget import owned"):
            ask("owned", config=config)
    assert registry.get("owned", config).access == "request"


def test_a_folder_is_filed_by_group_copied_and_verified(config, folder):
    with pytest.raises(LicenceNotAccepted):
        api.import_("owned", folder, config=config)
    got = take(config, folder)
    assert {g: n["objects"] for g, n in got["by_group"].items()} == {
        "mri": 2,
        "synthetic_ct": 1,
        "tables": 1,
    }
    assert got["cases"]["mri"] == {"cases": 2, "without": {"synthetic_ct": 1}}
    assert got["verify"]["passed"] and got["system_files_passed_over"] == 1
    assert (folder / "base/P1/MR/image.nii.gz").read_bytes() == b"mr 1"  # copied, not moved
    assert api.verify("owned", deep=True, config=config)["passed"]
    clinical = paths_for(registry.get("owned", config)).clinical
    assert (clinical / "geometry.csv").read_bytes() == b"id,mm\n1,2\n"


def test_no_patient_reaches_a_path_or_what_is_printed(config, folder, capsys):
    got = take(config, folder)
    root = paths_for(registry.get("owned", config)).images
    assert not [path for path in root.rglob("*") if "P1" in path.name or "P2" in path.name]
    printed = capsys.readouterr()
    assert "P1" not in str(got) + printed.out + printed.err


def test_a_second_import_adds_what_is_new_and_repeats_nothing(config, folder):
    take(config, folder)
    assert take(config, folder)["new_files"] == 0
    late = folder / "base/P2/sCT/image.nii.gz"
    late.parent.mkdir()
    late.write_bytes(b"sct 2")
    got = take(config, folder)
    assert got["new_files"] == 1 and got["import"] == {
        "ok": 1,
        "skipped": 4,
        "failed": 0,
        "stopped": 0,
    }
    assert len(files_of(config)) == 5 and got["verify"]["objects_expected"] == 5


def test_another_file_under_a_path_already_imported_is_refused(config, folder):
    take(config, folder)
    (folder / "base/P1/MR/image.nii.gz").write_bytes(b"changed")
    with pytest.raises(IntegrityError, match=r"1 file\(s\) differ"):
        take(config, folder)


def test_a_file_that_fits_no_group_stops_the_import_without_its_name(config, folder):
    (folder / "P1_notes.pdf").write_bytes(b"x")
    with pytest.raises(RadgetError, match=r"1 file\(s\) fit no group of owned \(1 x \.pdf\)") as e:
        take(config, folder)
    assert "P1" not in str(e.value)
    assert not paths_for(registry.get("owned", config)).images.exists()


@pytest.mark.skipif(os.name == "nt" or not os.getuid(), reason="needs file permissions")
@pytest.mark.parametrize("what", ["base/P2", "base/P1/MR/image.nii.gz"])
def test_what_cannot_be_read_stops_the_import_and_is_counted_not_named(
    config, folder, what, capsys
):
    (folder / what).chmod(0)
    try:
        status = cli.main(
            ["import", "owned", str(folder), "--accept-licence", "--config", str(config)]
        )
    finally:
        (folder / what).chmod(0o700)
    said = capsys.readouterr().err
    assert status == 2 and "1 f" in said and "cannot be read (Permission denied)" in said
    assert "P1" not in said and "P2" not in said and "--root" not in said
    assert not paths_for(registry.get("owned", config)).images.exists()


@pytest.mark.skipif(os.name == "nt" or not os.getuid(), reason="needs file permissions")
def test_files_of_a_folder_that_can_only_be_listed_are_not_taken_for_links(config, folder, capsys):
    (folder / "base/P1/MR").chmod(0o400)  # its names can be read, its files cannot
    try:
        status = cli.main(
            ["import", "owned", str(folder), "--accept-licence", "--config", str(config)]
        )
    finally:
        (folder / "base/P1/MR").chmod(0o700)
    said = capsys.readouterr().err
    assert status == 2 and "1 file(s)" in said and "cannot be read (Permission denied)" in said
    assert "P1" not in said and not paths_for(registry.get("owned", config)).images.exists()


def test_a_file_that_goes_away_before_it_is_hashed_is_counted_not_named(
    config, folder, monkeypatch
):
    listed = folder_import._walk

    def walk(paths, source):
        found = listed(paths, source)
        (folder / "base/P2/MR/image.nii.gz").unlink()
        return found

    monkeypatch.setattr(folder_import, "_walk", walk)
    with pytest.raises(RadgetError, match=r"1 file\(s\).*cannot be read") as refused:
        take(config, folder)
    assert "P2" not in str(refused.value)


def test_a_file_that_goes_away_before_it_is_copied_is_named_by_its_id(
    config, folder, monkeypatch, caplog
):
    hashed = folder_import._hashed

    def hashing(files):
        got = hashed(files)
        (folder / "base/P2/MR/image.nii.gz").unlink()
        return got

    monkeypatch.setattr(folder_import, "_hashed", hashing)
    monkeypatch.setattr(placement, "LONGEST_PAUSE", 0)
    try:
        said = str(take(config, folder))
    except RadgetError as e:
        said = str(e)
    root = paths_for(registry.get("owned", config)).dataset_dir
    lists = [path.read_text() for path in root.rglob("*.failed.tsv")]
    assert len(lists) == 1 and "copying the file failed: No such file or directory" in lists[0]
    assert not any("P2" in text for text in (said, caplog.text, lists[0]))


@pytest.mark.skipif(os.name == "nt", reason="needs names that are not text")
def test_a_name_that_is_not_text_is_refused(config, folder):
    try:
        open(os.fsencode(folder) + b"/\xff.csv", "wb").close()
    except OSError:
        pytest.skip("this file system takes no such name")
    with pytest.raises(RadgetError, match="not UTF-8"):
        take(config, folder)


def test_importing_another_top_folder_says_that_files_are_now_there_twice(config, folder, caplog):
    take(config, folder)
    take(config, folder)
    assert "imported before" not in caplog.text
    take(config, folder / "base")
    assert "3 file(s) have the content of one imported before" in caplog.text


@pytest.mark.skipif(not hasattr(os, "symlink") or os.name == "nt", reason="needs symbolic links")
def test_links_are_counted_and_never_followed(config, folder, tmp_path):
    secret = tmp_path / "elsewhere"
    secret.mkdir()
    (secret / "private.csv").write_bytes(b"x")
    (folder / "linked").symlink_to(secret)
    (folder / "one.csv").symlink_to(secret / "private.csv")
    got = take(config, folder)
    assert got["links_passed_over"] == 2 and got["files"] == 4


def test_a_damaged_copy_is_replaced_by_importing_again(config, folder):
    take(config, folder)
    row = next(row for row in files_of(config) if row["group"] == "synthetic_ct")
    file = paths_for(registry.get("owned", config)).images / row["relpath"] / row["stored_name"]
    os.chmod(file, 0o644)
    file.write_bytes(b"sct ?")
    assert not api.verify("owned", deep=True, config=config)["passed"]
    assert take(config, folder)["verify"]["passed"]


def test_one_file_can_be_imported_and_a_missing_or_empty_folder_is_refused(
    config, folder, tmp_path
):
    assert take(config, folder / "geometry.csv")["files"] == 1
    with pytest.raises(RadgetError, match="neither a file nor a folder"):
        take(config, tmp_path / "nowhere")
    (tmp_path / "empty").mkdir()
    with pytest.raises(RadgetError, match="holds no file"):
        take(config, tmp_path / "empty")


def test_a_disk_too_small_is_found_before_anything_is_written(config, folder, monkeypatch):
    monkeypatch.setattr(placement.shutil, "disk_usage", lambda path: SimpleNamespace(free=3))
    with pytest.raises(RadgetError, match="GB free"):
        take(config, folder)
    assert not paths_for(registry.get("owned", config)).images.exists()


def test_the_command_line_imports_a_folder(config, folder, capsys):
    line = ["import", "owned", str(folder), "--accept-licence", "--config", str(config), "-q"]
    assert cli.main(line) == 0
    assert '"new_files": 4' in capsys.readouterr().out


def test_an_authorized_entry_needs_its_terms_and_how_to_get_it(tmp_path):
    for old, why in (
        ('confirm = "your approved use only"\n', "needs confirm"),
        (', version = "1.0.0"', "obtain must be"),
    ):
        config = registry_helpers.write(tmp_path / "r.toml", tmp_path, OWNED.replace(old, ""))
        with pytest.raises(RadgetError, match=why):
            registry.load(config)


@pytest.mark.skipif(os.name == "nt", reason="Windows ends a program at once on SIGTERM")
def test_a_stop_during_an_import_starts_no_further_shard(config, folder, monkeypatch):
    config.write_text(
        config.read_text().replace('source = "authorized"', 'source = "authorized"\nshards = 2')
    )
    copy = authorized.place_copy

    def stopping(row, source, part):
        os.kill(os.getpid(), signal.SIGTERM)  # as Slurm does at the time limit
        return copy(row, source, part)

    monkeypatch.setattr(authorized, "place_copy", stopping)
    take(config, folder)
    ledgers = paths_for(registry.get("owned", config)).dataset_dir.rglob("ledger/shard_*.tsv")
    assert [path.name for path in ledgers] == ["shard_000.tsv"]
    monkeypatch.undo()
    assert take(config, folder)["verify"]["passed"]
