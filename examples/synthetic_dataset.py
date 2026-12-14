"""radget end to end on synthetic data, offline.

Covers search, info, a pinned download, verification and citation.

Run from the repository root (no network, no real data; everything happens in a temporary folder):

    python examples/synthetic_dataset.py

It makes a small ZIP archive and fetches it with `radget direct`, pinned by sha256 and size like the
Coltea archive. It then shows the standard on-disk layout, verifies the download deeply and prints
the dataset card.
"""

import hashlib
import json
import tempfile
import zipfile
from pathlib import Path

import radget


def tree(root: Path) -> str:
    lines = []
    for p in sorted(root.rglob("*")):
        depth = len(p.relative_to(root).parts) - 1
        lines.append("    " * depth + p.name + ("/" if p.is_dir() else ""))
    return "\n".join(lines)


def main() -> None:
    hits = radget.search("lung", modality="CT", limit=5, json=True, verbose=False)
    print("radget search lung -m CT -l 5:")
    for h in hits:
        print(f"  {h['name']}  [{h['origin']}: {h['radget_dataset'] or h['radget_source'] or '-'}]")

    card = radget.info("nsclc_radiogenomics", json=True, verbose=False)[0]
    print(
        f"\nradget info nsclc_radiogenomics: {card['title']}, {card['licence']}, companions "
        f"{[c['accession'] for c in card['companions']]}"
    )

    with tempfile.TemporaryDirectory(prefix="radget_example_") as tmp:
        tmp = Path(tmp)
        archive = tmp / "toy_scans.zip"
        with zipfile.ZipFile(archive, "w") as z:
            for k in range(3):
                z.writestr(f"scan_{k:02d}/image.raw", bytes(range(256)) * (k + 1))
        sha = hashlib.sha256(archive.read_bytes()).hexdigest()

        result = radget.direct(
            archive.as_uri(),
            download=True,
            sha256=sha,
            size=archive.stat().st_size,
            file_name=archive.name,
            dataset_id="toy_scans",
            root=tmp / "cohorts",
            verbose=False,
        )
        print(f"\nradget direct ... --download: verified = {result['verify']['passed']}")
        print("\n<root>/toy_scans/ (manifests hold the private mapping; no identifiers in paths):")
        print(tree(tmp / "cohorts" / "toy_scans"))

        dataset_card = json.loads((tmp / "cohorts" / "toy_scans" / "DATASET.json").read_text())
        print(
            f"\nDATASET.json: source={dataset_card['source']} release={dataset_card['release']} "
            f"retrieved_utc={dataset_card['retrieved_utc']} groups={dataset_card['groups']}"
        )

    print("\nradget cite coltea:")
    print(radget.cite("coltea"))


if __name__ == "__main__":
    main()
