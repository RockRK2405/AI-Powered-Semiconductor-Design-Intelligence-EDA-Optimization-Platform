import pytest

from siliconai.rtl_intelligence.inputs import (
    MAX_FILE_BYTES,
    Limits,
    RtlInputError,
    check_top,
    stage_files,
)

OK = b"module m(input a, output b); assign b = a; endmodule\n"


def stage(tmp_path, files, top=None):
    return stage_files(files, tmp_path / "in", top)


def test_valid_input_is_copied_into_a_private_directory(tmp_path):
    s = stage(tmp_path, {"m.v": OK, "defs.vh": b"`define W 8\n"}, "m")
    assert s.sources == ("m.v",) and s.headers == ("defs.vh",) and s.top == "m"
    assert sorted(p.name for p in s.root.iterdir()) == ["defs.vh", "m.v"]
    assert (s.root.stat().st_mode & 0o777) == 0o700
    assert len(s.digest) == 64


def test_digest_depends_on_content_not_order(tmp_path):
    a = stage_files({"x.v": OK, "y.v": OK}, tmp_path / "a")
    b = stage_files({"y.v": OK, "x.v": OK}, tmp_path / "b")
    c = stage_files({"x.v": OK, "y.v": OK + b"\n"}, tmp_path / "c")
    assert a.digest == b.digest != c.digest


@pytest.mark.parametrize(
    "name",
    ["../x.v", "/etc/x.v", "a/b.v", "x.py", "x.v.sh", "", ".hidden.v", "x y.v", "x.v\0"],
)
def test_file_names_are_restricted(tmp_path, name):
    with pytest.raises(RtlInputError):
        stage(tmp_path, {name: OK})


@pytest.mark.parametrize(
    "line",
    [
        b'`include "/etc/passwd"',
        b'`include "../secret.vh"',
        b"`include `FILE",
        b"`include <defs.vh>",
        b'initial $readmemh("/etc/shadow", mem);',
        b'initial $readmemb("x.hex", mem);',
        b'integer f = $fopen("out.txt");',
        b'initial $system("rm -rf /");',
    ],
)
def test_constructs_that_reach_outside_the_input_are_refused(tmp_path, line):
    with pytest.raises(RtlInputError):
        stage(tmp_path, {"m.v": OK + line + b"\n"})


def test_forbidden_names_in_comments_and_licence_backquotes_are_not_refused(tmp_path):
    text = b"// THIS SOFTWARE IS PROVIDED ``AS IS''; see $readmemh docs\n/* $fopen */\n" + OK
    assert stage(tmp_path, {"m.v": text}).sources == ("m.v",)


def test_include_of_an_uploaded_header_is_accepted(tmp_path):
    s = stage(tmp_path, {"m.v": b'`include "defs.vh"\n' + OK, "defs.vh": b"`define W 8\n"})
    assert s.headers == ("defs.vh",)


def test_bare_include_of_a_missing_file_is_allowed_and_include_only_is_respected(tmp_path):
    # often inside an `ifdef that is never taken; tools only search the staged directory
    files = {"m.sv": b'`ifdef FORMAL\n`include "tb.svh"\n`endif\n' + OK, "pa.sv": b"// macros\n"}
    s = stage_files(files, tmp_path / "in", include_only={"pa.sv"})
    assert s.sources == ("m.sv",) and s.headers == ("pa.sv",)
    with pytest.raises(RtlInputError):
        stage_files(files, tmp_path / "in2", include_only={"nope.sv"})


@pytest.mark.parametrize(
    "files",
    [
        {},
        {"defs.vh": b"`define W 8\n"},  # headers only
        {"m.v": b"\0binary"},
        {"m.v": b"\xff\xfe not utf8"},
        {"m.v": b"x" * (MAX_FILE_BYTES + 1)},
        {"m.v": OK, "M.v": OK},  # case-insensitive duplicate
    ],
)
def test_bad_inputs_are_refused(tmp_path, files):
    with pytest.raises(RtlInputError):
        stage(tmp_path, files)


@pytest.mark.parametrize("top", ["1top", "a-b", "a;b", "a b", "x" * 200, "$top"])
def test_top_name_is_restricted(top):
    with pytest.raises(RtlInputError):
        check_top(top)


def test_staging_refuses_a_non_empty_directory(tmp_path):
    (tmp_path / "in").mkdir()
    (tmp_path / "in" / "old.v").write_bytes(OK)
    with pytest.raises(RtlInputError):
        stage(tmp_path, {"m.v": OK})


def test_limits_can_be_raised_for_trusted_internal_inputs(tmp_path):
    big = {"m.v": OK + b"//" + b"x" * MAX_FILE_BYTES + b"\n"}
    with pytest.raises(RtlInputError):
        stage(tmp_path, big)
    limits = Limits(file_bytes=4 * MAX_FILE_BYTES, total_bytes=4 * MAX_FILE_BYTES)
    assert stage_files(big, tmp_path / "big", limits=limits).sources == ("m.v",)
