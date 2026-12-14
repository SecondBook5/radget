"""IBM Aspera packages through ascli (radget/fetching/aspera.py), against a stand-in for ascli (tests/fake_ascli.py)."""

import errno
import os
import sys
import threading

import pytest

from radget.errors import ConfigError, SourceError, Stopped
from radget.fetching import aspera
from tests import stand_in
from tests.fake_ascli import FakeAscli, link


@pytest.fixture
def ascli(tmp_path, monkeypatch):
    return FakeAscli(tmp_path, monkeypatch)


def test_without_ascli_the_error_says_where_to_get_it(tmp_path, monkeypatch):
    monkeypatch.setenv("PATH", str(tmp_path))
    with pytest.raises(
        ConfigError, match=r"ascli.*https://ibm\.github\.io/aspera-cli/installation/"
    ):
        aspera.package_files(link())


def test_a_package_lists_its_files_and_not_its_folders(ascli):
    ascli.install()
    assert aspera.package_files(link()) == [
        aspera.PackageFile("/slides/made-up one.svs", 11),
        aspera.PackageFile("/slides/two.svs", 16),
    ]


def test_files_are_received_into_a_new_private_folder_in_one_run(ascli, tmp_path):
    ascli.install()
    folder = tmp_path / "new"
    got = aspera.receive(link(), ["/slides/two.svs", "/slides/made-up one.svs"], folder)
    assert {name: f.read_text() for name, f in got.items()} == {
        "two.svs": "the second slide",
        "made-up one.svs": "first slide",
    }
    assert all(folder in f.parents for f in got.values()) and stand_in.kept_from_others(folder)
    assert len(ascli.calls("receive")) == 1


def test_file_names_reach_ascli_as_data_and_never_in_its_arguments(ascli, tmp_path):
    """Every user of a machine can read a program's arguments, and ascli evaluates one that starts with @."""
    ascli.files = {"@ruby:name.svs": "text", "--to-folder=x.svs": "text", "a&b%c%.svs": "text"}
    ascli.install()
    aspera.receive(link(), list(ascli.files), tmp_path / "new")
    ((args, paths),) = ascli.runs("receive")
    assert paths == list(ascli.files)
    assert not any(name in a for a in args for name in ("name.svs", "x.svs", "a&b"))


def test_ascps_log_which_names_the_files_stays_in_the_private_folder(ascli, tmp_path):
    """Without a folder of its own, ascp writes to the system's log."""
    ascli.install()
    got = aspera.receive(link(), ["/slides/two.svs"], tmp_path / "new")
    (log,) = (tmp_path / "new").rglob("*.log")
    assert list(got) == ["two.svs"] and "two.svs" in log.read_text()
    assert stand_in.kept_from_others(tmp_path / "new")


def test_a_run_that_is_stopping_starts_no_transfer(ascli, tmp_path):
    ascli.install()
    stop = threading.Event()
    stop.set()
    with pytest.raises(Stopped):
        aspera.receive(link(), ["/slides/two.svs"], tmp_path / "new", stop)
    assert not ascli.calls("receive") and not (tmp_path / "new").exists()


def test_only_the_links_context_is_passed_on(ascli):
    ascli.install()
    aspera.package_files(link())
    (args,) = ascli.calls("browse")
    assert [a for a in args if a.startswith("--url=")] == [
        "--url=" + link().removesuffix("&redirected=true")
    ]


@pytest.mark.parametrize(
    "bad",
    [
        link().replace("https:", "http:"),
        link().split("?")[0],
        link().replace("context=", "context=a b;"),
        link().replace("context=", "context=%22%26"),
        link().replace("/public/", "/a&calc.exe&/"),
        link().replace("cancerimagingarchive.net", "cancerimagingarchive.net:443@example.invalid"),
    ],
)
def test_a_link_that_is_no_public_package_is_refused(ascli, bad):
    ascli.install()
    with pytest.raises(SourceError, match="not a link to a public Aspera package"):
        aspera.package_files(bad)
    assert not ascli.calls("browse")


def test_the_package_id_is_read_from_the_link(ascli):
    assert aspera.package_id(link("1046")) == "1046"


@pytest.mark.parametrize("fetch", [False, True])
def test_an_error_is_told_in_known_words_only(ascli, tmp_path, fetch):
    """What ascli says can name files, their folders and the link."""
    ascli.error = f"Connection refused: cannot open directory /FAKE-0001 (two.svs) of {link()}"
    ascli.install()
    with pytest.raises(SourceError) as e:
        aspera.receive(
            link(), ["/slides/two.svs"], tmp_path / "new"
        ) if fetch else aspera.package_files(link())
    assert str(e.value) == "ascli failed (exit status 1): connection refused"


def test_an_error_in_unknown_words_says_that_they_are_not_shown(ascli):
    ascli.error = "something about /FAKE-0001"
    ascli.install()
    with pytest.raises(SourceError, match=r"exit status 1\); what it said is not shown") as e:
        aspera.package_files(link())
    assert "FAKE" not in str(e.value)


@pytest.mark.parametrize(
    ("code", "error"),
    [(errno.EACCES, ConfigError), (errno.ENOEXEC, ConfigError), (errno.EAGAIN, SourceError)],
)
def test_only_a_passing_failure_to_start_is_worth_another_attempt(ascli, monkeypatch, code, error):
    def run(*args, **kwargs):
        raise OSError(code, os.strerror(code))

    ascli.install()
    monkeypatch.setattr(aspera.subprocess, "run", run)
    with pytest.raises(error, match="does not start"):
        aspera.package_files(link())


@pytest.mark.parametrize(
    "said",
    [
        "No Aspera transfer module or SDK found.\nRefer to the manual or install SDK with command:\nx",
        "Other(Errno::ENOENT): No such file or directory - ascp not found (sdk/ascp)\nINFO Location: y",
    ],
)
def test_ascli_without_ibms_transfer_program_says_what_to_run(ascli, said):
    ascli.error = said
    ascli.install()
    with pytest.raises(ConfigError, match="ascli config ascp install"):
        aspera.package_files(link())


@pytest.mark.parametrize(
    "said", ["Faspex says hello", '{"path": "x"}', '[{"path": "x", "type": "file"}]']
)
def test_a_listing_that_cannot_be_read_is_an_error(ascli, monkeypatch, said):
    monkeypatch.setattr(aspera, "_run", lambda *a, **k: said)
    with pytest.raises(SourceError, match="listing"):
        aspera.package_files(link())


@pytest.mark.parametrize("folder", ["R&D", "50% done", "a^b"])
def test_a_folder_that_windows_would_read_as_a_command_is_never_given_to_ascli(
    ascli, tmp_path, folder
):
    """There `gem install` leaves ascli as a batch file, and cmd.exe acts on & | < > ^ and %."""
    ascli.install()
    new = tmp_path / folder / "new"
    if sys.platform != "win32":
        assert list(aspera.receive(link(), ["/slides/two.svs"], new)) == ["two.svs"]
        return
    with pytest.raises(ConfigError, match=r"batch file.*cannot be given a folder with"):
        aspera.receive(link(), ["/slides/two.svs"], new)
    assert not ascli.calls("receive") and not (tmp_path / folder).exists()
