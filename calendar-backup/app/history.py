"""The Git repository that holds every version of the backed-up calendars."""
import subprocess
from pathlib import Path
from typing import NamedTuple


class BackupError(Exception):
    """A problem to show to the user without a traceback."""


class Commit(NamedTuple):
    id: str
    time: str  # "2027-01-12 09:00"


class History:
    """In the methods below, `commit` is a commit ID, and `since` and `when` are
    times as Git understands them, such as "2 days ago" or "2027-01-10 18:00".
    """

    def __init__(self, path: Path) -> None:
        self.path = path

    def git(self, *cli_args: str, check: bool = True) -> str:
        """Run Git and return its output. With check=False, failures are ignored."""
        cmd = ["git", "-C", str(self.path), "-c", "safe.directory=*", "-c", "core.quotepath=off",
               "-c", "user.name=calendar-backup", "-c", "user.email=backup@localhost", *cli_args]
        result = subprocess.run(cmd, capture_output=True)
        if check and result.returncode:
            raise BackupError(f"git {cli_args[0]} failed: {result.stderr.decode(errors='replace').strip()}")
        return result.stdout.decode("utf-8", errors="replace")

    def create(self) -> None:
        """Create the repository if it does not exist yet."""
        self.path.mkdir(parents=True, exist_ok=True)
        if not (self.path / ".git").exists():
            self.git("init", "-q", "-b", "main")
            self.git("config", "core.autocrlf", "false")

    def commit_all(self) -> int:
        """Commit every difference and return the number of changed files."""
        self.git("add", "-A")
        changed = len(self.git("diff", "--cached", "--no-renames", "--name-only").splitlines())
        if changed:
            self.git("commit", "-q", "-m", f"{changed} changed")
        return changed

    def current(self) -> dict[str, list[str]]:
        """Return the file contents by list name as of now, including empty lists."""
        folders = sorted(p for p in self.path.iterdir() if p.is_dir() and p.name != ".git")
        return {folder.name: [f.read_text("utf-8", errors="replace") for f in sorted(folder.glob("*.ics"))]
                for folder in folders}

    def commits_since(self, since: str) -> list[Commit]:
        """Return the commits, oldest first."""
        log = self.git("log", "--reverse", "--format=%H %ad", "--date=format:%Y-%m-%d %H:%M", f"--since={since}")
        return [Commit(*line.split(" ", 1)) for line in log.splitlines()]

    def commit_before(self, when: str) -> str | None:
        """Return the last commit before a time, or None."""
        return self.git("rev-list", "-1", f"--before={when}", "HEAD").strip() or None

    def time_of(self, commit: str) -> str:
        """Return when a commit was made, such as "2027-01-12 09:00"."""
        return self.git("show", "-s", "--format=%ad", "--date=format:%Y-%m-%d %H:%M", commit).strip()

    def changed_files(self, commit: str) -> list[str]:
        """Return the paths of the entries that a commit added, changed or deleted."""
        return self._ics(self.git("diff-tree", "--root", "-r", "-z", "--no-renames", "--no-commit-id", "--name-only", commit))

    def files_in(self, name: str, commit: str) -> list[str]:
        """Return the paths of one list's entries at a commit."""
        return self._ics(self.git("ls-tree", "-r", "-z", "--name-only", commit, "--", f"{name}/"))

    def read(self, path: str, commit: str) -> str:
        """Return a file's content at a commit, or '' if it did not exist."""
        return self.git("show", f"{commit}:{path}", check=False)

    @staticmethod
    def _ics(output: str) -> list[str]:
        return [path for path in output.split("\0") if path.endswith(".ics")]
