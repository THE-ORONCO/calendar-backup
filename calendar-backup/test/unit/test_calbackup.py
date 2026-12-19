import configparser
import subprocess
from pathlib import Path
from types import SimpleNamespace

import pytest

import calbackup
from conftest import task
from history import BackupError, History

CONFIG = Path(calbackup.__file__).with_name("vdirsyncer.conf")


# --- safety of the configuration ---

def test_posteo_is_read_only():
    config = configparser.ConfigParser(interpolation=None)
    config.read(CONFIG)
    assert config["pair backup"]["a"] == '"posteo"'
    assert config["storage posteo"]["read_only"] == "true"  # --force-delete is only safe with this
    assert config["pair backup"]["conflict_resolution"] == '"a wins"'


# --- sync_from_posteo ---

@pytest.mark.parametrize("codes, expected", [((0, 0), True), ((1, 0), False), ((0, 1), False)])
def test_sync_runs_both_steps_and_reports_failures(codes, expected):
    calls, remaining = [], list(codes)

    def run(command, **options):
        calls.append(command[1:])
        assert options["stdin"] == subprocess.DEVNULL  # never wait for an answer
        return SimpleNamespace(returncode=remaining.pop(0))

    assert calbackup.sync_from_posteo(run) is expected
    assert calls == [["discover"], ["sync", "--force-delete"]]


# --- backup ---

@pytest.mark.parametrize("ok", [True, False])
def test_backup_commits_what_arrived_but_only_success_counts(tmp_path, capsys, ok):
    history, last_success = History(tmp_path / "calendars"), tmp_path / "last-success"

    def sync():
        (history.path / "work").mkdir()
        (history.path / "work" / "a.ics").write_text(task("a"))
        return ok

    assert calbackup.backup(history, last_success, sync) is ok
    assert history.files_in("work", "HEAD") == ["work/a.ics"]
    assert last_success.exists() is ok
    assert ("ok: 1 changed" if ok else "FAILED") in capsys.readouterr().out


# --- loop ---

class Stop(BaseException):
    """Ends the endless loop. Not an Exception, so the loop does not catch it."""


def test_loop_continues_after_an_error(capsys):
    runs, pauses = [], []

    def run_backup():
        runs.append(1)
        if len(runs) == 1:
            raise BackupError("git add failed")

    def sleep(seconds):
        pauses.append(seconds)
        if len(pauses) == 2:
            raise Stop

    with pytest.raises(Stop):
        calbackup.loop(run_backup, 15, sleep)
    assert len(runs) == 2
    assert pauses == [900, 900]
    assert "FAILED: git add failed" in capsys.readouterr().out


# --- lists, changes, extract ---

def test_lists_shows_counts_and_up_to_three_titles(backups):
    backups.save("2027-01-10T10:00", {f"work/{i}.ics": task(i, f"SUMMARY:Task {i}") for i in range(4)})
    (backups.history.path / "inbox").mkdir()
    assert calbackup.lists(backups.history) == [
        "inbox: 0 entries, e.g. -", "work: 4 entries, e.g. Task 0; Task 1; Task 2"]


def test_changes_groups_by_time_and_hides_noise(backups):
    backups.save("2027-01-10T10:00", {"work/pkg.ics": task("pkg", "SUMMARY:Save system")})
    backups.save("2027-01-10T11:00", {"work/pkg.ics": task("pkg", "SUMMARY:Save system", "SEQUENCE:2")})
    backups.save("2027-01-10T12:00", {"work/a.ics": task("a", "SUMMARY:Bug", "RELATED-TO:pkg")})
    assert calbackup.changes(backups.history, "2027-01-01") == [
        "2027-01-10 10:00", '  + [work] task "Save system"',
        "2027-01-10 12:00", '  + [work] task "Bug" (parent: Save system)']


def test_extract_writes_the_earlier_state(backups, tmp_path):
    backups.save("2027-01-10T10:00", {"work/a.ics": task("a", "SUMMARY:Grüße"), "work/b.ics": task("b")})
    backups.save("2027-01-12T10:00", {"work/a.ics": None})
    target, count, backup_time = calbackup.extract(backups.history, "work", "2027-01-11T00:00:00+0000", tmp_path / "restore")
    assert count == 2
    assert backup_time == "2027-01-10 10:00"
    assert target.parent == tmp_path / "restore"
    assert "SUMMARY:Grüße\r\n" in target.read_bytes().decode("utf-8")


@pytest.mark.parametrize("name, when, message", [
    ("work", "2027-01-09T00:00:00+0000", "No backup exists"),
    ("missing", "2027-01-11T00:00:00+0000", "had no entries"),
])
def test_extract_explains_what_is_missing(backups, tmp_path, name, when, message):
    backups.save("2027-01-10T10:00", {"work/a.ics": task("a")})
    with pytest.raises(BackupError, match=message):
        calbackup.extract(backups.history, name, when, tmp_path / "restore")
    assert not (tmp_path / "restore").exists()


def test_extract_command_shows_which_backup_it_used(backups, tmp_path, capsys):
    backups.save("2026-01-10T10:00", {"work/a.ics": task("a")})
    backups.save("2026-01-12T10:00", {"work/a.ics": task("a", "SUMMARY:Newer")})
    # Git reads the typo as "now", so only the printed time reveals the mistake
    assert calbackup.main(["extract", "work", "yesturday"], tmp_path) == 0
    assert "Wrote 1 entries from the backup of 2026-01-12 10:00 to " in capsys.readouterr().out


# --- command line ---

@pytest.mark.parametrize("argv", [[], ["help"], ["once", "extra"], ["changes", "a", "b"], ["extract", "work"]])
def test_wrong_usage_shows_the_help(argv, tmp_path):
    assert calbackup.main(argv, tmp_path) == calbackup.__doc__


@pytest.mark.parametrize("ok, code", [(True, 0), (False, 1)])
def test_once_returns_an_exit_code(monkeypatch, tmp_path, ok, code):
    monkeypatch.setattr(calbackup, "backup", lambda *_: ok)
    assert calbackup.main(["once"], tmp_path) == code
