"""Draw overview.svg, the README's figure of radget's modules.

Each module is shown with a command, its Python form and its result.

    python docs/figures/overview.py

The results are abridged by hand from real runs; rerun those commands before changing a number.
tests/test_overview_figure.py checks every command against radget and the SVG against this script.
"""

from pathlib import Path
from typing import NamedTuple
from xml.sax.saxutils import escape

RUN = "Results abridged from runs on 14 and 30 December 2026, IDC data release v25."


class Card(NamedTuple):
    """One module's cell of the figure."""

    module: str
    group: str
    summary: str
    shell: str
    python: str
    result: tuple[str, ...]


GROUPS = {
    "describe": ("find and describe", "#257de0"),
    "fetch": ("fetch and check", "#f47230"),
    "source": ("sources", "#00b894"),
    "cohort": ("build a cohort", "#8b5fd6"),
}

# Row by row; the middle cell of the second row is radget itself.
CARDS = (
    Card(
        "search",
        "describe",
        "Datasets by keyword, modality and region",
        "radget search lung --modality CT",
        'radget.search("lung", modality="CT")',
        (
            "42 datasets, registered ones first:",
            "nlst       National Lung Screening Trial",
            "tcga_luad  TCGA-LUAD radiology and pathology",
            "tcga_lusc  TCGA-LUSC radiology and pathology",
            "...",
        ),
    ),
    Card(
        "find",
        "describe",
        "Collections that annotate a structure",
        "radget find kidney tumor",
        'radget.find(["kidney", "tumor"])',
        (
            "collection   method       patients    GB",
            "tcga_kirc    automatic          65  11.3",
            "tcga_kirc    manual/semi        65   5.6",
            "cptac_ccrcc  manual             52  18.4",
            "... 16 annotation sets",
        ),
    ),
    Card(
        "info",
        "describe",
        "One dataset's card",
        "radget info nsclc_radiogenomics",
        'radget.info("nsclc_radiogenomics")',
        (
            "release     v25 (IDC)",
            "modalities  CT, PT, SEG",
            "licence     CC BY 3.0",
            "molecular   GEO GSE103584",
            "shards      2",
        ),
    ),
    Card(
        "download",
        "fetch",
        "Fetch, check each series, make it read-only",
        "radget download rider_lung_ct --limit 5",
        'radget.download("rider_lung_ct", limit=5)',
        (
            "rider_lung_ct: 936 objects, 43.0 GB",
            "[5/5] ok=5 skipped=0 failed=0 stopped=0",
            "0.2 GB: a pilot of five series",
        ),
    ),
    Card(
        "verify",
        "fetch",
        "What is on disk, against the manifest",
        "radget verify rider_lung_ct",
        'radget.verify("rider_lung_ct")',
        (
            "after the pilot:",
            "objects_expected  936",
            "complete            5",
            "missing           931",
            "mismatch            0",
        ),
    ),
    Card(
        "idc",
        "source",
        "What the Imaging Data Commons holds",
        "radget idc tcga_luad",
        'radget.idc("tcga_luad")',
        (
            "modality  series      GB",
            "CT           551    19.1",
            "PT            66     0.5",
            "SM          1608   646.3",
            "... with licence and DOI",
        ),
    ),
    Card(
        "geo",
        "source",
        "The molecular side: a GEO series' files",
        "radget geo GSE103584",
        'radget.geo("GSE103584")',
        (
            "130 samples, platform GPL16791",
            "GSE103584_series_matrix.txt.gz       7 kB",
            "GSE103584_R01_NSCLC_RNAseq.txt.gz  7.1 MB",
        ),
    ),
    Card(
        "cite",
        "describe",
        "Citations and licences, ready to paste",
        "radget cite rider_lung_ct --format bibtex",
        'radget.cite("rider_lung_ct", format="bibtex")',
        (
            "@misc{rider_lung_ct,",
            "  title = {{RIDER Lung CT}},",
            "  doi = {10.7937/k9/tcia.2015.u1x8a5nr},",
            "  note = {Licence: CC BY 4.0}",
            "}",
        ),
    ),
    Card(
        "discover",
        "describe",
        "What a whole repository holds",
        "radget discover idc kidney",
        'radget.discover("idc", "kidney")',
        (
            "9 collections, 6 of them registered:",
            "tcga_kirc  curated       537 patients",
            "eay131     discoverable  2,813 patients",
            "...",
        ),
    ),
    Card(
        "cohort",
        "cohort",
        "Patients of several datasets, counted once",
        "radget cohort report renal-cancer",
        'radget.cohort_report("renal-cancer")',
        (
            "784 people of 4 datasets, 275 in two",
            "OS from surgery    446 people   74 events",
            "OS from diagnosis  298 people   87 events",
            "682 GB of images, none downloaded yet",
        ),
    ),
    Card(
        "check",
        "fetch",
        "Try a dataset against its live source",
        "radget check colorectal_liver_metastases",
        'radget.check("colorectal_liver_metastases")',
        (
            "group  objects       MB  result",
            "ct         197   9296.9  ok",
            "ai         224    734.5  ok",
            "seg        197   1612.5  ok",
            "the smallest file of each was fetched",
        ),
    ),
)

WIDTH, HEIGHT, GAP = 390, 232, 16
INK, SOFT, PANEL, EDGE = "#191919", "#666666", "#f4f4f4", "#d9d9d9"
SANS = "system-ui, -apple-system, 'Segoe UI', Helvetica, Arial, sans-serif"
MONO = "ui-monospace, SFMono-Regular, Menlo, Consolas, 'DejaVu Sans Mono', monospace"


def rect(x, y, width, height, fill, stroke="none", radius=8):
    """An SVG rectangle with rounded corners."""
    return (
        f'<rect x="{x}" y="{y}" width="{width}" height="{height}" rx="{radius}" '
        f'fill="{fill}" stroke="{stroke}"/>'
    )


def text(x, y, words, size=13, fill=INK, font=SANS, weight=400, anchor="start"):
    """One line of SVG text, its spaces kept."""
    return (
        f'<text x="{x}" y="{y}" font-family="{font}" font-size="{size}" '
        f'font-weight="{weight}" fill="{fill}" text-anchor="{anchor}" '
        f'xml:space="preserve" style="white-space:pre">{escape(words)}</text>'
    )


def card(c, x, y):
    """A module's cell with its top left corner at x, y."""
    out = [
        rect(x, y, WIDTH, HEIGHT, "#ffffff", EDGE),
        rect(x + 12, y + 14, 5, 36, GROUPS[c.group][1], radius=2),
    ]
    out += [
        text(x + 26, y + 30, f"radget {c.module}", 17, weight=700),
        text(x + 26, y + 48, c.summary, 12.5, SOFT),
    ]
    out += [rect(x + 10, y + 62, WIDTH - 20, 48, PANEL, radius=6)]
    out += [
        text(x + 18, y + 82, f"$ {c.shell}", 12, font=MONO),
        text(x + 18, y + 101, f">>> {c.python}", 12, font=MONO),
    ]
    out += [
        text(x + 18, y + 132 + 19 * i, line, 12, "#444444", MONO) for i, line in enumerate(c.result)
    ]
    return out


def hub(x, y):
    """The middle cell: the name, the sources and the colour key."""
    middle = x + WIDTH // 2
    out = [rect(x, y, WIDTH, HEIGHT, INK)]
    out += [text(middle, y + 62, "radget", 44, "#ffffff", weight=800, anchor="middle")]
    out += [
        text(
            middle,
            y + 88,
            "public medical imaging data, one line each",
            13,
            "#d9d9d9",
            anchor="middle",
        )
    ]
    for i, sources in enumerate(("IDC · TCIA · Synapse · Zenodo · MIDRC", "GEO · GDC · PDC")):
        out += [
            text(middle, y + 114 + 20 * i, sources, 13.5, "#ffffff", weight=600, anchor="middle")
        ]
    for i, (name, color) in enumerate(GROUPS.values()):
        out += [rect(x + 130, y + 152 + 19 * i, 11, 11, color, radius=2)]
        out += [text(x + 148, y + 162 + 19 * i, name, 12, "#d9d9d9")]
    return out


def draw():
    """The whole figure as SVG."""
    total_width, total_height = 3 * WIDTH + 4 * GAP, 4 * HEIGHT + 5 * GAP + 24
    out = [
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {total_width} {total_height}" '
        f'width="{total_width}" height="{total_height}" role="img">',
        "<title>radget's modules, each with one command, "
        "its Python form and what it returns</title>",
        rect(0, 0, total_width, total_height, "#ffffff", radius=12),
    ]
    cells = [
        (GAP + col * (WIDTH + GAP), GAP + row * (HEIGHT + GAP))
        for row in range(4)
        for col in range(3)
    ]
    for c, (x, y) in zip(CARDS, cells[:4] + cells[5:], strict=True):
        out += card(c, x, y)
    out += hub(*cells[4])
    out += [text(total_width // 2, total_height - 14, RUN, 12, SOFT, anchor="middle"), "</svg>"]
    return "\n".join(out) + "\n"


if __name__ == "__main__":
    Path(__file__).with_suffix(".svg").write_text(draw(), encoding="utf-8", newline="\n")
