from __future__ import annotations

import os
import subprocess
import sys
import time

import pytest

from contracts.errors import MissingDependencyError
from infrastructure.execution.job_object import (
    JobObject,
    job_objects_available,
    taskkill_tree_argv,
)

def test_taskkill_tree_argv() -> None:
    """Process-tree termination uses an argument vector."""
    assert taskkill_tree_argv(1234) == [
        "taskkill",
        "/T",
        "/F",
        "/PID",
        "1234",
    ]

def test_taskkill_rejects_invalid_pid() -> None:
    """Invalid process IDs are rejected."""
    with pytest.raises(ValueError):
        taskkill_tree_argv(0)

    with pytest.raises(ValueError):
        taskkill_tree_argv(-1)

@pytest.mark.skipif(
    os.name == "nt",
    reason="Off-Windows behaviour only.",
)
def test_job_objects_unavailable_off_windows() -> None:
    """Windows Job Objects cannot be constructed on other platforms."""
    assert job_objects_available() is False

    with pytest.raises(MissingDependencyError) as error:
        JobObject()

    assert error.value.info.code == "JOB_OBJECTS_UNAVAILABLE"

@pytest.mark.skipif(
    os.name != "nt",
    reason="Windows-only Job Object structure verification.",
)
def test_extended_limit_structure_size() -> None:
    """The extended information structure has the expected x64 size."""
    job = JobObject(kill_on_close=False)

    try:
        assert (
            job._ctypes.sizeof(job._EXTENDED_LIMIT_INFORMATION)
            == 144
        )
    finally:
        job.close()

@pytest.mark.skipif(
    os.name != "nt",
    reason="Windows-only process-tree integration test.",
)
def test_assign_and_terminate_process() -> None:
    """Assigning and terminating a child process stops it."""
    job = JobObject(kill_on_close=True)

    process = subprocess.Popen(
        [
            sys.executable,
            "-c",
            "import time; time.sleep(30)",
        ],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )

    try:
        job.assign_pid(process.pid)
        job.terminate()

        process.wait(timeout=10)

        assert process.poll() is not None
    finally:
        job.close()

        if process.poll() is None:
            process.kill()
            process.wait(timeout=5)

@pytest.mark.skipif(
    os.name != "nt",
    reason="Windows-only idempotent close test.",
)
def test_close_is_idempotent() -> None:
    """Closing a Job Object repeatedly is safe."""
    job = JobObject(kill_on_close=False)

    job.close()
    job.close()

    assert job._closed is True

@pytest.mark.skipif(
    os.name != "nt",
    reason="Windows-only context manager test.",
)
def test_job_object_context_manager() -> None:
    """Context exit closes the underlying job handle."""
    with JobObject(kill_on_close=False) as job:
        assert job._closed is False

    assert job._closed is True
