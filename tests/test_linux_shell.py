from pathlib import Path

import pytest

import linux.agent_grange_viz_linux as linux_host
from linux.agent_grange_viz_linux import ViewerSession, core_command


def started_spawn(argv, callback):
    callback(1234, None)


def executable(tmp_path):
    core = tmp_path / "agent-grange-viz-core"
    core.write_text("#!/bin/sh\nexit 0\n")
    core.chmod(0o755)
    return core


def test_vte_spawn_callback_passes_pid_and_error_from_vte_signature():
    results = []
    error = RuntimeError("exec format error")

    linux_host._vte_spawned(object(), 4321, None, lambda pid, failure: results.append((pid, failure)))
    linux_host._vte_spawned(object(), 0, error, lambda pid, failure: results.append((pid, failure)))

    assert results == [(4321, None), (None, error)]


def test_core_command_selects_demo_mode(tmp_path):
    core = executable(tmp_path)
    assert core_command(core, demo=True) == [str(core), "--demo"]


def test_core_command_rejects_missing_executable(tmp_path):
    missing = tmp_path / "missing-core"
    try:
        core_command(missing)
    except FileNotFoundError as error:
        assert str(missing) in str(error)
    else:
        raise AssertionError("missing core should be rejected")


def test_core_command_rejects_non_executable_core(tmp_path):
    core = tmp_path / "agent-grange-viz-core"
    core.write_text("not executable")
    core.chmod(0o644)
    with pytest.raises(PermissionError, match="not executable"):
        core_command(core)


def test_session_shows_actionable_error_when_core_is_missing(tmp_path):
    session = ViewerSession(tmp_path / "missing-core", started_spawn, lambda pid: None)
    assert not session.start()
    assert "missing-core" in session.error


def test_session_reports_nonzero_child_exit(tmp_path):
    session = ViewerSession(executable(tmp_path), started_spawn, lambda pid: None)
    assert session.start()
    session.child_exited(2)
    assert not session.running
    assert "2" in session.error


def test_quit_waits_for_child_exit_before_closing(tmp_path):
    stops = []
    closed = []
    session = ViewerSession(executable(tmp_path), started_spawn, lambda pid: stops.append(pid), on_quit=lambda: closed.append(True))

    assert session.start()
    assert session.request_quit()
    assert stops == [1234]
    assert closed == []

    session.child_exited(0)
    assert closed == [True]
    assert not session.running


def test_restart_waits_for_child_exit_before_starting_one_new_process(tmp_path):
    starts = []
    stops = []

    def spawn(argv, callback):
        starts.append(list(argv))
        callback(1234 + len(starts) - 1, None)

    session = ViewerSession(executable(tmp_path), spawn, lambda pid: stops.append(pid))

    assert session.start()
    assert starts == [[str(executable(tmp_path))]]
    session.restart(demo=True)
    assert stops == [1234]
    assert len(starts) == 1

    session.child_exited(0)
    assert starts == [[str(executable(tmp_path))], [str(executable(tmp_path)), "--demo"]]
    assert session.running


def test_restart_while_spawn_is_pending_waits_for_pid_then_restarts_once(tmp_path):
    starts = []
    callbacks = []
    stops = []

    def spawn(argv, callback):
        starts.append(list(argv))
        callbacks.append(callback)

    session = ViewerSession(executable(tmp_path), spawn, lambda pid: stops.append(pid))
    assert session.start()
    assert session.starting
    assert not session.running

    session.restart(demo=True)
    session.restart(demo=False)
    assert starts == [[str(executable(tmp_path))]]
    assert stops == []

    callbacks[0](4321, None)
    assert stops == [4321]
    assert session.running
    assert session.restart_pending

    session.child_exited(0)
    assert starts == [[str(executable(tmp_path))], [str(executable(tmp_path))]]
    assert session.starting
    callbacks[1](4322, None)
    assert session.running
    assert session.child_pid == 4322


def test_quit_while_spawn_is_pending_waits_for_child_to_exit(tmp_path):
    callbacks = []
    stops = []
    closed = []
    session = ViewerSession(
        executable(tmp_path), lambda argv, callback: callbacks.append(callback),
        lambda pid: stops.append(pid), on_quit=lambda: closed.append(True),
    )

    assert session.start()
    assert session.request_quit()
    assert closed == []
    assert stops == []

    callbacks[0](5678, None)
    assert stops == [5678]
    assert closed == []
    session.child_exited(0)
    assert closed == [True]


def test_spawn_error_during_pending_quit_closes_without_leaving_a_process(tmp_path):
    callbacks = []
    closed = []
    session = ViewerSession(
        executable(tmp_path), lambda argv, callback: callbacks.append(callback),
        lambda pid: None, on_quit=lambda: closed.append(True),
    )

    assert session.start()
    assert session.request_quit()
    callbacks[0](None, RuntimeError("exec format error"))
    assert not session.starting
    assert not session.running
    assert closed == [True]


def test_failed_termination_keeps_window_open_and_reports_error(tmp_path):
    session = ViewerSession(
        executable(tmp_path), started_spawn,
        lambda pid: (_ for _ in ()).throw(OSError("permission denied")),
    )
    assert session.start()
    assert session.request_quit()
    assert "permission denied" in session.error
    assert not session.quit_pending
