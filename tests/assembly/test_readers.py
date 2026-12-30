"""Published tables are read as text, whatever their format, and an odd file is an error, not a guess."""

import zipfile

import pytest

from radget.assembly import published, spreadsheet
from radget.errors import RadgetError

TYPES = '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types"/>'
MAIN = "http://schemas.openxmlformats.org/spreadsheetml/2006/main"
OFFICE = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
RELS = "http://schemas.openxmlformats.org/package/2006/relationships"


def workbook(path, sheets, strings=()):
    """A minimal .xlsx: {sheet name: its rows as XML}."""
    names = "".join(
        f'<sheet name="{name}" sheetId="{n}" r:id="rId{n}"/>' for n, name in enumerate(sheets, 1)
    )
    links = "".join(
        f'<Relationship Id="rId{n}" Type="{OFFICE}/worksheet" Target="worksheets/sheet{n}.xml"/>'
        for n in range(1, len(sheets) + 1)
    )
    shared = "".join(f"<si><t>{text}</t></si>" for text in strings)
    with zipfile.ZipFile(path, "w") as z:
        z.writestr("[Content_Types].xml", TYPES)
        z.writestr(
            "xl/workbook.xml",
            f'<workbook xmlns="{MAIN}" xmlns:r="{OFFICE}"><sheets>{names}</sheets></workbook>',
        )
        z.writestr(
            "xl/_rels/workbook.xml.rels", f'<Relationships xmlns="{RELS}">{links}</Relationships>'
        )
        z.writestr("xl/sharedStrings.xml", f'<sst xmlns="{MAIN}">{shared}</sst>')
        for n, rows in enumerate(sheets.values(), 1):
            z.writestr(
                f"xl/worksheets/sheet{n}.xml",
                f'<worksheet xmlns="{MAIN}"><sheetData>{rows}</sheetData></worksheet>',
            )
    return path


def test_a_csv_keeps_its_text_and_loses_only_outer_spaces(tmp_path):
    path = tmp_path / "t.csv"
    path.write_bytes(b'\xef\xbb\xbfid, age \n007,"1,5"\n\n8\n')
    assert published.rows(path) == [{"id": "007", "age": "1,5"}, {"id": "8", "age": ""}]


def test_a_tab_separated_table_can_skip_the_lines_under_its_header(tmp_path):
    path = tmp_path / "t.txt"
    path.write_text("id\tx\talias\tx\nCDE\t1\t\t2\np\ta\t\tb\n")
    assert published.rows(path, skip=1) == [{"id": "p", "x": "a", "alias": "", "x#2": "b"}]


def test_a_table_in_the_windows_code_page_is_read(tmp_path):
    path = tmp_path / "t.csv"
    path.write_bytes("id,note\np,≥ caf\u00e9\n".encode("cp1252", errors="replace"))
    assert published.rows(path)[0]["note"].endswith("caf\u00e9")


def test_json_and_parquet_records(tmp_path):
    import duckdb

    path = tmp_path / "t.json"
    path.write_text('[{"id": "p", "n": 3, "none": null, "list": [1, 2]}]')
    assert published.rows(path) == [{"id": "p", "n": "3", "none": "", "list": "[1, 2]"}]
    path.write_text('{"id": "p"}')
    with pytest.raises(RadgetError, match="not a list of records"):
        published.rows(path)
    duckdb.sql("SELECT 'p' AS id, 2 AS n, NULL::INT AS gone").write_parquet(
        str(tmp_path / "t.parquet")
    )
    assert published.rows(tmp_path / "t.parquet") == [{"id": "p", "n": "2", "gone": ""}]


def test_a_format_nobody_reads_is_refused(tmp_path):
    (tmp_path / "t.docx").write_bytes(b"x")
    with pytest.raises(RadgetError, match=r"does not read \.docx"):
        published.rows(tmp_path / "t.docx")


def test_a_workbook_gives_shared_inline_and_plain_cells_in_their_columns(tmp_path):
    rows = (
        '<row r="1"><c r="A1" t="s"><v>0</v></c><c r="B1" t="s"><v>1</v></c>'
        '<c r="C1" t="inlineStr"><is><t>grade</t></is></c></row>'
        '<row r="2"><c r="A2"><v>7</v></c><c r="C2" t="str"><v>high</v></c></row>'
    )
    path = workbook(tmp_path / "t.xlsx", {"Notes": "", "Data": rows}, ["id", "age"])
    assert published.rows(path, sheet="Data") == [{"id": "7", "age": "", "grade": "high"}]
    assert published.rows(path) == []  # the first sheet
    with pytest.raises(RadgetError, match="Missing"):
        published.rows(path, sheet="Missing")


def test_a_file_that_only_claims_to_be_a_workbook_is_refused(tmp_path):
    path = tmp_path / "t.xlsx"
    path.write_bytes(b"not a zip")
    with pytest.raises(RadgetError):
        spreadsheet.rows(path, "")


def test_a_cell_beyond_the_last_column_is_refused(tmp_path):
    far = '<row r="1"><c r="ZZZZZZ1"><v>1</v></c></row>'
    with pytest.raises(RadgetError, match="not a readable Excel workbook"):
        published.rows(workbook(tmp_path / "t.xlsx", {"Data": far}))


def test_a_workbook_that_declares_entities_is_refused(tmp_path):
    path = workbook(tmp_path / "t.xlsx", {"Data": ""})
    bomb = tmp_path / "bomb.xlsx"
    with zipfile.ZipFile(path) as old, zipfile.ZipFile(bomb, "w") as new:
        for name in old.namelist():
            data = old.read(name)
            if name == "xl/worksheets/sheet1.xml":
                data = b'<!DOCTYPE x [<!ENTITY a "aaaa">]>' + data
            new.writestr(name, data)
    with pytest.raises(RadgetError, match="declares a document type"):
        spreadsheet.rows(bomb, "Data")
    with zipfile.ZipFile(path) as old, zipfile.ZipFile(bomb, "w") as new:
        for name in old.namelist():
            data = old.read(name)
            if name == "xl/worksheets/sheet1.xml":  # the same in an encoding without the bytes
                data = ('<!DOCTYPE x [<!ENTITY a "aaaa">]>' + data.decode()).encode("utf-16")
            new.writestr(name, data)
    with pytest.raises(RadgetError, match="declares a document type"):
        spreadsheet.rows(bomb, "Data")


def test_a_cell_to_the_right_of_the_header_costs_nothing(tmp_path):
    far = '<row><c r="A2"><v>1</v></c><c r="XFD2"><v>9</v></c></row>'
    path = workbook(tmp_path / "t.xlsx", {"Data": f'<row><c r="A1"><v>7</v></c></row>{far * 3000}'})
    assert spreadsheet.rows(path or tmp_path / "t.xlsx")[1:3] == [["1"], ["1"]]


def test_cells_stay_in_their_column_whatever_their_order(tmp_path):
    rows = (
        '<row><c r="A1"><v>1</v></c><c r="B1"><v>2</v></c><c r="C1"><v>3</v></c></row>'
        '<row><c r="B2"><v>20</v></c><c r="A2"><v>10</v></c><c><v>21</v></c><c r="C2"><v>30</v></c></row>'
    )
    workbook(tmp_path / "t.xlsx", {"Data": rows})
    assert spreadsheet.rows(tmp_path / "t.xlsx") == [["1", "2", "3"], ["10", "21", "30"]]


def test_a_sheet_of_too_many_cells_is_refused_before_it_fills_the_memory(tmp_path, monkeypatch):
    monkeypatch.setattr(spreadsheet, "CELLS", 1000)
    row = '<row><c r="ALL1"><v>1</v></c></row>'  # 1,000 columns, all but one empty
    workbook(tmp_path / "t.xlsx", {"Data": row * 2})
    with pytest.raises(RadgetError, match="more than 1,000 cells"):
        spreadsheet.rows(tmp_path / "t.xlsx")
