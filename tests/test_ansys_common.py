# -*- coding: utf-8 -*-
import asyncio
import importlib
import os
import sys

import pytest

import ansys_common as ac


def test_check_jobname():
    assert ac.check_jobname("job_1") == "job_1"
    for bad in ("", "1job", "bad-name", "a b"):
        with pytest.raises(ValueError):
            ac.check_jobname(bad)


def test_parse_ansys_output(tmp_path):
    out = tmp_path / "job.out"
    out.write_text(
        "\n".join([
            " *** ANSYS RELEASE 2021 R1 ***",
            " NUMBER OF ERROR   ENCOUNTERED=   2",
            " NUMBER OF WARNING ENCOUNTERED=   5",
            "obtaining a license ... :   1.500 seconds",
            "computing solution ... :   4.250 seconds",
            " *GET UMAX FROM ... VALUE=  0.12345",
            " UMAX = 0.12345",
            " RUN COMPLETED",
        ]),
        encoding="utf-8",
    )
    rep = ac.parse_ansys_output(str(out))
    assert "Run completed: True" in rep
    assert "Errors: 2, Warnings: 5" in rep
    assert "License acquisition: 1.5 s" in rep
    assert "Solution compute: 4.25 s" in rep
    assert "UMAX=0.12345" in rep


def test_env_overrides(monkeypatch):
    try:
        monkeypatch.setenv("ANSYS_INSTALL_ROOT", r"E:\ANSYS")
        monkeypatch.setenv("ANSYS_VERSION", "v251")
        monkeypatch.delenv("ANSYS_SOLVER", raising=False)
        monkeypatch.delenv("ANSYS_WORKBENCH_EXE", raising=False)
        monkeypatch.delenv("ANSYS_LICENSE_FILE", raising=False)
        monkeypatch.setenv("LOCAL_SYSADMIN_FEA_WORKDIR", "/tmp/fea-work-test")
        importlib.reload(ac)
        assert ac.SOLVER.endswith("ansys251.exe")
        assert "v251" in ac.SOLVER
        assert "E:\\ANSYS" in ac.SOLVER
        assert ac.WORKBENCH_EXE.endswith("RunWB2.exe") and "v251" in ac.WORKBENCH_EXE
        assert ac.LICENSE_FILE.endswith("ansyslmd.lic") and "Shared Files" in ac.LICENSE_FILE
        assert ac.FEA_WORKDIR == "/tmp/fea-work-test"
    finally:
        monkeypatch.undo()
        importlib.reload(ac)


def test_solver_override(monkeypatch):
    try:
        monkeypatch.setenv("ANSYS_SOLVER", "/opt/ansys/bin/ansys")
        importlib.reload(ac)
        assert ac.SOLVER == "/opt/ansys/bin/ansys"
    finally:
        monkeypatch.undo()
        importlib.reload(ac)


def test_terminate_process_tree_stops_child():
    async def scenario():
        kwargs = {"start_new_session": True} if os.name != "nt" else {}
        proc = await asyncio.create_subprocess_exec(
            sys.executable, "-c", "import time; time.sleep(30)",
            stdout=asyncio.subprocess.DEVNULL, stderr=asyncio.subprocess.DEVNULL, **kwargs,
        )
        await ac.terminate_process_tree(proc, timeout=5)
        return proc.returncode

    rc = asyncio.run(scenario())
    assert rc is not None
