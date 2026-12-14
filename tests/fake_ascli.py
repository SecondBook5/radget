"""A stand-in for IBM's ascli: an executable on the PATH that serves the files of one made-up Aspera package."""

import base64
import json
import os

from tests import stand_in

SCRIPT = """
import json, os, pathlib, sys, time
spec = json.loads(pathlib.Path({spec!r}).read_text())
args = sys.argv[1:]
paths = json.load(sys.stdin) if "--sources=@json:@stdin:" in args else []
# One run at a time writes the log: appends made at the same moment are lost on Windows.
lock = {log!r} + ".lock"
for attempt in range(4000):
    try:
        held = os.open(lock, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
        break
    except OSError:  # another run holds it (Windows may say "denied" while its lock goes away)
        time.sleep(0.005)
else:
    sys.exit("stand-in ascli: the log stayed locked")
with open({log!r}, "a+") as fh:
    fh.write(json.dumps([args, paths]) + "\\n")
    fh.seek(0)
    run = sum(json.loads(line)[0][2] == args[2] for line in fh)
os.close(held)
os.unlink(lock)
if spec["error"] and args[2] in spec["fails"] and run <= spec["times"]:
    sys.exit(spec["error"])
files = spec["files"]
if args[2] == "browse":
    rows = [{{"path": "/slides", "type": "directory", "size": 0}}]
    rows += [{{"path": p, "type": "symbolic_link", "size": spec["sizes"].get(p, len(t))}} for p, t in files.items()]
    print(json.dumps(rows))
else:
    folder = pathlib.Path(next(a for a in args if a.startswith("--to-folder=")).split("=", 1)[1])
    transfer = next(a for a in args if a.startswith("--transfer=@json:")).split(":", 1)[1]
    flag, logs = json.loads(transfer)["ascp_args"]
    assert flag == "-L" and folder.is_dir()
    (pathlib.Path(logs) / "aspera-scp-transfer.log").write_text("\\n".join(paths))  # as ascp does: it names the files
    for path in paths:
        if path not in spec["lost"] + spec["broken"]:
            (folder / path.rsplit("/", 1)[-1]).write_text(files[path])
    if set(paths) & set(spec["broken"]):
        sys.exit("ERRR FILEERROR Source: No such file or directory\\nERRR ascp failed (pid 1 exit 1)")
"""


def link(package="7", passcode="made-up"):
    """A public package link as TCIA writes them, to a made-up package."""
    context = {
        "resource": "packages",
        "type": "external_download_package",
        "id": package,
        "passcode": passcode,
        "package_id": package,
        "email": "",
    }
    encoded = base64.b64encode(json.dumps(context).encode()).decode()
    return f"https://faspex.cancerimagingarchive.net/aspera/faspex/public/package?context={encoded}&redirected=true"


class FakeAscli:
    """Change what it serves, then install() it.

    files: path to text; sizes: what a listing misstates; lost: paths it never places; broken: paths its
    server cannot send, which it says after placing the others; error: what it fails with, in the actions that
    fails names, the first times runs of each.
    """

    def __init__(self, folder, monkeypatch):
        self.bin, self.monkeypatch = folder / "bin", monkeypatch
        self.log = self.bin / "calls.jsonl"
        self.files = {
            "/slides/made-up one.svs": "first slide",
            "/slides/two.svs": "the second slide",
        }
        self.sizes, self.lost, self.broken = {}, [], []
        self.error, self.fails, self.times = "", ["browse", "receive"], 1000

    def install(self):
        self.bin.mkdir(exist_ok=True)
        spec = self.bin / "spec.json"
        keys = ("files", "sizes", "lost", "broken", "error", "fails", "times")
        spec.write_text(json.dumps({k: getattr(self, k) for k in keys}))
        stand_in.program(self.bin, "ascli", SCRIPT.format(spec=str(spec), log=str(self.log)))
        self.monkeypatch.setenv("PATH", f"{self.bin}{os.pathsep}{os.defpath}")
        return self

    def runs(self, action):
        lines = self.log.read_text().splitlines() if self.log.exists() else []
        return [run for run in map(json.loads, lines) if run[0][2] == action]

    def calls(self, action):
        """The arguments of each run of ascli for an action."""
        return [args for args, _ in self.runs(action)]

    def asked(self):
        """The files that each run of ascli was told to fetch."""
        return [paths for _, paths in self.runs("receive")]
