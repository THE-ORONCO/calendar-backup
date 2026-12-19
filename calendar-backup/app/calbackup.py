#!/usr/bin/env python3
"""Versioned, one-way backup of CalDAV calendars and task lists.

  loop                 back up every INTERVAL_MINUTES (default 15)
  once                 back up now
  lists                show the backed-up lists
  changes [SINCE]      show what changed, e.g. changes "2 days ago"
  extract LIST WHEN    write one list as it was at WHEN to an .ics file

Posteo is configured as read-only in vdirsyncer.conf. Nothing here writes to it.
"""
import os
import subprocess
import sys
import time
from collections.abc import Callable
from datetime import datetime
from pathlib import Path
from typing import Any, NamedTuple

import ics
from history import BackupError, History

VDIRSYNCER = str(Path(sys.executable).with_name("vdirsyncer"))


class Extracted(NamedTuple):
    path: Path  # the file that was written
    entries: int
    backup_time: str  # of the backup that was used: "2027-01-12 09:00"


def log(message: str) -> None:
    print(f"{datetime.now():%Y-%m-%d %H:%M:%S} {message}", flush=True)


# --- backup -----------------------------------------------------------------

def sync_from_posteo(run: Callable[..., subprocess.CompletedProcess[Any]] = subprocess.run) -> bool:
    """Update the local copy. Returns False if anything failed."""
    # --force-delete only lets an emptied list become empty in the local copy too.
    # Posteo is read-only, and Git keeps the old entries.
    commands = (["discover"], ["sync", "--force-delete"])
    codes = [run([VDIRSYNCER, *command], stdin=subprocess.DEVNULL).returncode for command in commands]
    return not any(codes)


def backup(history: History, last_success: Path, sync: Callable[[], bool] = sync_from_posteo) -> bool:
    """Run one backup. Returns False if the sync failed.

    `last_success` is the file that stores the time of the last complete backup.
    """
    history.create()
    ok = sync()
    changed = history.commit_all()  # also after a failure, to keep what did arrive
    if ok:
        last_success.write_text(datetime.now().isoformat())
    log(f"{'ok' if ok else 'FAILED, see the messages above'}: {changed} changed")
    return ok


def loop(run_backup: Callable[[], object], minutes: float, sleep: Callable[[float], object] = time.sleep) -> None:
    """Run backups forever."""
    while True:
        try:
            run_backup()
        except Exception as error:  # keep running, the next try may work
            log(f"FAILED: {error}")
        sleep(minutes * 60)


# --- looking back -----------------------------------------------------------

def lists(history: History) -> list[str]:
    """Return one line per list."""
    lines: list[str] = []
    for name, texts in history.current().items():
        names = [entry.get("title", "(no title)") for text in texts for entry in ics.parse(text).values()]
        lines.append(f"{name}: {len(names)} entries, e.g. {'; '.join(names[:3]) or '-'}")
    return lines


def changes(history: History, since: str = "1 day ago") -> list[str]:
    """Return readable lines: a time, followed by what changed then."""
    found = (ics.uid_and_title(text) for texts in history.current().values() for text in texts)
    names: ics.Titles = {uid: title for uid, title in found if uid and title}
    lines: list[str] = []
    for commit, when in history.commits_since(since):
        details: list[str] = []
        for path in history.changed_files(commit):
            old, new = history.read(path, f"{commit}^"), history.read(path, commit)
            details += ics.describe_changes(path.split("/")[0], old, new, names)
        if details:
            lines += [when, *(f"  {detail}" for detail in details)]
    return lines


def extract(history: History, name: str, when: str, folder: Path) -> Extracted:
    """Write a list as it was at a time to a new file in `folder`.

    Git reads a time it does not understand as "now", so the caller should show `backup_time`.
    Raises BackupError if there is nothing to extract.
    """
    commit = history.commit_before(when)
    if not commit:
        raise BackupError(f"No backup exists from before '{when}'.")
    paths = history.files_in(name, commit)
    if not paths:
        raise BackupError(f"'{name}' had no entries at that time. Run 'lists' to see the names.")
    folder.mkdir(exist_ok=True)
    target = folder / f"{name}-{commit[:8]}.ics"
    target.write_bytes(ics.merge(history.read(path, commit) for path in paths).encode("utf-8"))
    return Extracted(target, len(paths), history.time_of(commit))


# --- command line -----------------------------------------------------------

def main(argv: list[str], data: Path) -> int | str | None:
    """Run a command. Returns an exit code, or the help text if the command is wrong."""
    history = History(data / "calendars")
    command, *args = argv or ["help"]
    if command == "loop" and not args:
        loop(lambda: backup(history, data / "last-success"), float(os.environ.get("INTERVAL_MINUTES", "15")))
    elif command == "once" and not args:
        return 0 if backup(history, data / "last-success") else 1
    elif command == "lists" and not args:
        print(*lists(history), sep="\n")
    elif command == "changes" and len(args) <= 1:
        for line in changes(history, *args):
            print(line)
    elif command == "extract" and len(args) == 2:
        target, count, backup_time = extract(history, args[0], args[1], data / "restore")
        print(f"Wrote {count} entries from the backup of {backup_time} to {target}")
    else:
        return __doc__
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main(sys.argv[1:], Path(os.environ.get("DATA", "/data"))))
    except BackupError as error:
        sys.exit(str(error))
