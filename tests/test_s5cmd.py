"""radget finds the s5cmd that idc-index installs beside Python, on every platform."""

import os
import shutil
import sys

import pytest

from radget import deps
from radget.fetching.placement import TransferFailed
from radget.sources import idc_transfers
from tests import stand_in

PROGRAM = "s5cmd.exe" if os.name == "nt" else "s5cmd"  # what idc-index's s5cmd package installs


def test_s5cmd_beside_python_is_found_when_path_does_not_have_it(tmp_path, monkeypatch):
    program = tmp_path / PROGRAM
    program.write_bytes(b"")
    program.chmod(0o755)
    monkeypatch.setattr(sys, "executable", str(tmp_path / "python"))
    monkeypatch.setattr(shutil, "which", lambda *a, **k: None)  # an environment not activated

    assert idc_transfers.find_s5cmd() == str(program)
    assert deps._idc_checks(installed=False) == {"s5cmd": True}


def test_an_error_of_s5cmd_that_names_any_folder_is_told(tmp_path, monkeypatch):
    """s5cmd writes UTF-8, which is not the code page that Windows would read it in."""
    tools, part = tmp_path / "tools", tmp_path / "part"
    tools.mkdir()
    part.mkdir()
    said = "ERROR cannot write C:/Users/\u00cdris/\u7814\u7a76"
    stand_in.program(
        tools,
        "s5cmd",
        f"import sys\nsys.stderr.buffer.write({said.encode()!r})\nsys.exit(1)\n",
    )
    monkeypatch.setenv("PATH", f"{tools}{os.pathsep}{os.environ['PATH']}")
    fetcher = idc_transfers.Fetcher("v25")
    row = {"instanceCount": "1", "series_size_MB": "0.000001", "series_aws_url": "s3://b/u/*"}
    with pytest.raises(TransferFailed, match="cannot write C:/Users/") as refused:
        fetcher.fetch(row, part)
    assert said in str(refused.value)
