import os
from pathlib import Path

import pytest

from history import History


@pytest.hookimpl(tryfirst=True)
def pytest_configure(config):
    """Keep temporary files in test/.tmp, wherever the tests are started from."""
    config.option.basetemp = str(Path(__file__).parents[1] / ".tmp")


def calendar(*components):
    return "\r\n".join(["BEGIN:VCALENDAR", "VERSION:2.0", *components, "END:VCALENDAR", ""])


def task(uid, *lines, kind="VTODO"):
    return calendar(f"BEGIN:{kind}", f"UID:{uid}", *lines, f"END:{kind}")


@pytest.fixture(autouse=True)
def ignore_personal_git_settings(monkeypatch):
    monkeypatch.setenv("GIT_CONFIG_GLOBAL", os.devnull)
    monkeypatch.setenv("GIT_CONFIG_NOSYSTEM", "1")


class Backups:
    """A real Git repository in a temporary folder, with commits at chosen times."""

    def __init__(self, path, monkeypatch):
        self.history = History(path)
        self.history.create()
        self.monkeypatch = monkeypatch

    def save(self, when, files):
        """Write {path: text}, where None deletes the file, and commit at `when`."""
        for name, text in files.items():
            path = self.history.path / name
            if text is None:
                path.unlink()
            else:
                path.parent.mkdir(exist_ok=True)
                path.write_bytes(text.encode("utf-8"))
        self.monkeypatch.setenv("GIT_AUTHOR_DATE", f"{when}:00+0000")
        self.monkeypatch.setenv("GIT_COMMITTER_DATE", f"{when}:00+0000")
        return self.history.commit_all()


@pytest.fixture
def backups(tmp_path, monkeypatch):
    return Backups(tmp_path / "calendars", monkeypatch)
