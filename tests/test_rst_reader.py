# -*- coding: utf-8 -*-
import pytest

import rst_reader as rr


def _records(
    u_min_m=-3.7091e-5, u_max_m=-3.7091e-5, mid_nn=20,
    mid_lo_m=-3.7091e-5, mid_hi_m=0.0,
    uz_mean_m=-4.5251e-5, uz_std_m=7.6e-8,
    us_max_m=5.8846e-5,
):
    return {
        "UDIR": ["1000", "8000", str(u_min_m), "10", "0.06", "0", "0",
                 str(u_max_m), "10", "0.06", "0", "0"],
        "STRSTAT": [str(45.8345e6), "10", "0.06", "0", "0",
                    str(-59.0704e6), "11", "0.06", "0.01", "0"],
        "UXSTAT": ["0.0", "0.0", "1"],
        "UYSTAT": [str(u_min_m), "0.0", "10"],
        "UZSTAT": [str(uz_mean_m - 1e-7), str(uz_mean_m + 1e-7), "1"],
        "USUM": [str(us_max_m), "0.0", "12", "0.06", "0", "0",
                 "0.0", str(u_min_m), str(uz_mean_m)],
        "UMEAN": ["0.0", "1e-7", "-1.8e-5", "1.2e-5",
                  str(uz_mean_m), str(uz_std_m), "1000"],
        "MIDS": [str(mid_nn), str(mid_lo_m), str(mid_hi_m), "-1.8e-5", "0.06", "0.0012"],
    }


def test_build_post_inp_defaults():
    inp = rr._build_post_inp(0, 120, 0, 10, -5, 5, "Y")
    assert "SET,LAST" in inp
    assert "NSORT,U,Y,0,0" in inp
    assert "NSORT,S,X,0,0" in inp
    assert "CM,SPEC_NODES,NODE" in inp
    assert "*IF,SPEC_NN,EQ,0,THEN" in inp
    assert "'MIDS'" in inp
    assert "LOC,X,0.0588,0.0612" in inp
    # division by SPEC_NN only happens after the zero-node guard
    assert inp.index("*ELSE") < inp.index("QUX/SPEC_NN")
    assert "LOC,X,0.0588,0.0612" in inp
    assert rr._build_post_inp(0, 120, 0, 10, -5, 5, "Y", stress_component="SY",
                              load_step=3, midspan_tol_mm=2.0).count("SET,3,LAST") == 1
    inp2 = rr._build_post_inp(0, 120, 0, 10, -5, 5, "Y", stress_component="SY",
                              load_step=3, midspan_tol_mm=2.0)
    assert "NSORT,S,Y,0,0" in inp2
    assert "LOC,X,0.058,0.062" in inp2


@pytest.mark.parametrize("kwargs", [
    {"axis": "Q"},
    {"axis": "Y", "stress_component": "SXX"},
    {"axis": "Y", "load_step": 0},
    {"axis": "Y", "midspan_tol_mm": 0},
])
def test_build_post_inp_invalid(kwargs):
    axis = kwargs.pop("axis", "Y")
    with pytest.raises(ValueError):
        rr._build_post_inp(0, 120, 0, 10, -5, 5, axis, **kwargs)


def test_parse_res_reads_all_records(tmp_path):
    p = tmp_path / "res.txt"
    p.write_text(
        "NONODES 0.00000000E+00 0.00000000E+00\n"
        "UDIR 1 2 3\n"
        "garbage line\n",
        encoding="utf-8",
    )
    data = rr._parse_res(str(p))
    assert data["NONODES"] == ["0.00000000E+00", "0.00000000E+00"]
    assert data["UDIR"] == ["1", "2", "3"]
    assert "garbage" not in data


def test_summary_uses_midspan_deflection_and_detects_rigid_drift():
    out = rr._summarise_records(_records(), "file.rst", "Y", (0, 120, 0, 10, -5, 5))
    assert "reported deflection (max |mid-span Y displacement|) = 0.0370910 mm" in out
    assert "UZ displacement is an almost constant rigid translation" in out
    assert "Total Deformation" in out and "arbitrary rigid translation" in out
    assert "UX displacement is an almost constant" not in out
    assert "Normal stress SX" in out
    assert "Mean" not in out or out.count("mean =") >= 3


def test_summary_falls_back_when_midspan_band_empty():
    rec = _records(mid_nn=0, mid_lo_m=0.0, mid_hi_m=0.0, u_min_m=-4e-5, u_max_m=-4e-5)
    out = rr._summarise_records(rec, "file.rst", "Y")
    assert "No specimen nodes fall inside the mid-span band" in out
    assert "falling back to global max |Y displacement| = 0.0400000 mm" in out


def test_summary_no_warning_when_consistent():
    rec = _records(mid_lo_m=-3.7091e-5, uz_mean_m=0.0, uz_std_m=1e-6, us_max_m=3.8e-5)
    rec["USUM"][0] = "3.8e-5"
    out = rr._summarise_records(rec, "file.rst", "Y")
    assert "Interpretation: total deformation is consistent" in out
    assert "rigid translation" not in out.split("Interpretation")[0].split("Displacement statistics")[1]


def test_summary_zero_nodes_raises():
    with pytest.raises(RuntimeError, match="no specimen nodes"):
        rr._summarise_records({"NONODES": ["0", "0"]}, "file.rst", "Y")


def test_summary_invalid_axis_and_component():
    rec = _records()
    with pytest.raises(ValueError):
        rr._summarise_records(rec, "f", "W")
    with pytest.raises(ValueError):
        rr._summarise_records(rec, "f", "Y", stress_component="BAD")
