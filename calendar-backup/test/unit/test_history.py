import pytest

from conftest import task
from history import BackupError, History


def test_create_twice_keeps_the_history(backups):
    backups.save("2027-01-10T10:00", {"work/a.ics": task("a")})
    backups.history.create()
    assert len(backups.history.commits_since("2027-01-01")) == 1


def test_commit_all_counts_added_changed_and_deleted_files(backups):
    assert backups.save("2027-01-10T10:00", {"work/a.ics": "1", "work/b.ics": "1"}) == 2
    assert backups.save("2027-01-10T11:00", {"work/a.ics": "2", "work/b.ics": None, "work/c.ics": "1"}) == 3


def test_commit_all_without_changes_creates_no_commit(backups):
    backups.save("2027-01-10T10:00", {"work/a.ics": "1"})
    assert backups.save("2027-01-10T11:00", {}) == 0
    assert len(backups.history.commits_since("2027-01-01")) == 1


def test_current_includes_empty_lists_but_not_git(backups):
    backups.save("2027-01-10T10:00", {"work/b.ics": "B", "work/a.ics": "A", "work/notes.txt": "x"})
    (backups.history.path / "empty").mkdir()
    assert backups.history.current() == {"empty": [], "work": ["A", "B"]}


def test_commits_since_is_oldest_first_and_filtered(backups):
    for day in (10, 11, 12):
        backups.save(f"2027-01-{day}T10:00", {"work/a.ics": str(day)})
    assert [when for _, when in backups.history.commits_since("2027-01-11T00:00:00+0000")] == [
        "2027-01-11 10:00", "2027-01-12 10:00"]


def test_commit_before_finds_the_latest_earlier_commit(backups):
    backups.save("2027-01-10T10:00", {"work/a.ics": "old"})
    backups.save("2027-01-12T10:00", {"work/a.ics": "new"})
    commit = backups.history.commit_before("2027-01-11T00:00:00+0000")
    assert backups.history.read("work/a.ics", commit) == "old"
    assert backups.history.commit_before("2027-01-09T00:00:00+0000") is None


def test_changed_files_works_for_first_and_later_commits(backups):
    backups.save("2027-01-10T10:00", {"work/a.ics": "1", "work/b.ics": "1", "readme.txt": "x"})
    backups.save("2027-01-11T10:00", {"work/a.ics": "2"})
    first, second = [commit for commit, _ in backups.history.commits_since("2027-01-01")]
    assert backups.history.changed_files(first) == ["work/a.ics", "work/b.ics"]
    assert backups.history.changed_files(second) == ["work/a.ics"]


def test_files_in_returns_only_the_named_list(backups):
    backups.save("2027-01-10T10:00", {"work/a.ics": "1", "work2/b.ics": "1"})
    assert backups.history.files_in("work", "HEAD") == ["work/a.ics"]
    assert backups.history.files_in("missing", "HEAD") == []


def test_read_returns_exact_content_or_nothing(backups):
    backups.save("2027-01-10T10:00", {"work/Grüße.ics": "Umläute\r\n"})
    assert backups.history.changed_files("HEAD") == ["work/Grüße.ics"]
    assert backups.history.read("work/Grüße.ics", "HEAD") == "Umläute\r\n"
    assert backups.history.read("work/Grüße.ics", "HEAD^") == ""


def test_git_problems_are_reported(tmp_path):
    with pytest.raises(BackupError, match="git log failed"):
        History(tmp_path / "missing").commits_since("2027-01-01")
