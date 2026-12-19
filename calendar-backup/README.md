# Calendar backup

Copies all Posteo calendars and task lists to your server every 15 minutes and keeps every version in Git. It only reads from Posteo.

## Install on TrueNAS SCALE

1. **Create a dataset** called `calendar-backup` with the **Generic** preset. Git needs to set file permissions, which may fail with the **Apps** preset (NFSv4 permissions).
2. **Copy the `app` folder** into it and create two more folders, `secrets` and `data`.
3. **Create an app password** at Posteo just for this backup. It also opens your email, so keep it on the server only.
4. **Save the login** in the TrueNAS shell. Using `nano` keeps the password out of the shell history:
   ```sh
   cd /mnt/POOL/calendar-backup
   sudo nano secrets/username     # your full Posteo address
   sudo nano secrets/password     # the app password
   sudo chown -R 568:568 .
   sudo chmod 700 secrets data
   sudo chmod 600 secrets/username secrets/password
   ```
5. **Replace `POOL`** in `compose.yaml` (three times).
6. **Install it:** Apps > Discover Apps > three-dot menu > Install via YAML, then paste `compose.yaml`.
7. **Check the log** after a minute or two. It should end with a line like `ok: 120 changed`. The first start also downloads vdirsyncer.

The app shows as unhealthy if no backup has succeeded for an hour. TrueNAS won't necessarily notify you about that.

## Use

In the TrueNAS shell, define a shortcut first:

```sh
calbackup() { sudo docker exec calendar-backup /data/venv/bin/python /app/calbackup.py "$@"; }
```

| Command | What it does |
|---|---|
| `calbackup lists` | Shows all lists with a few titles (folder names may not match the names in your apps) |
| `calbackup changes "2 days ago"` | Shows what changed since then |
| `calbackup once` | Backs up right now |
| `calbackup extract LIST "2027-01-10 18:00"` | Saves a list as it was at that time to `data/restore/` |

Example of `changes`:

```
2026-12-19 10:25
  ~ [projects] task "Fix save corruption" due: 2027-01-12 -> 2027-01-15
  + [projects] task "Added by agent" (parent: Save system)
  - [projects] task "Old task"
```

## Restore

The backup never writes to Posteo, so you restore by hand:

1. Use `changes` to find out when things went wrong.
2. Use `extract` with a time just before that.
3. Check the backup time that `extract` prints. Git reads a time it does not understand as "now", so a typo gives you the latest version.
4. Import the file into a **new, empty list** (cfait: `cfait import FILE --collection LIST`) and check it before replacing the damaged one.

## How it works

```
Posteo --(vdirsyncer, read-only)--> data/calendars/*.ics --(git commit)--> history
                                                                             |
                                                      changes, extract <-----+
```

### Program files

| Path | Purpose |
|---|---|
| `compose.yaml` | Runs a standard Python container as TrueNAS's `apps` user (568) |
| `app/vdirsyncer.conf` | What to copy, from where, and the read-only rule |
| `app/calbackup.py` | Commands, schedule and the backup run |
| `app/history.py` | Everything that talks to Git |
| `app/ics.py` | Reads, compares and merges calendar files; no file, Git or network access |

### Folders on the server

```
/mnt/POOL/calendar-backup/
├── app/                  the program, read-only for the container
├── secrets/              Posteo login, read-only for the container
└── data/
    ├── calendars/        the backup, a Git repository
    │   ├── projects/     one folder per list or calendar
    │   │   ├── a1b2.ics  one file per task or event, current version
    │   │   └── c3d4.ics
    │   ├── private/
    │   └── .git/         all earlier versions, including deleted entries
    ├── status/           vdirsyncer's notes on what it has already copied
    ├── restore/          files created by "extract"
    ├── venv/             vdirsyncer itself, installed on the first start
    └── last-success      time of the last complete backup, used by the health check
```

- **Folder names** come from Posteo and may be IDs instead of your list names. `calbackup lists` shows which is which.
- **Worth copying elsewhere:** only `data/calendars`, including `.git`. Everything else in `data` is recreated or can be deleted.
- **Nothing is encrypted here.** `data/calendars` contains your calendar in plain text and `secrets` your Posteo app password, so encrypt any copy that leaves the server.

### One backup run

1. `vdirsyncer discover` looks for lists at Posteo. New ones are added automatically.
2. `vdirsyncer sync` downloads whatever was added, changed or deleted.
3. Git commits the result if anything is different.
4. `last-success` is updated, but only if steps 1 and 2 worked.

If a step fails, whatever did arrive is still committed, and the next run tries again.

### Design decisions

- **Posteo is never changed.** `read_only = true` in `vdirsyncer.conf` enforces this. If the local copy is damaged, it is repaired from Posteo, not the other way round.
- **`--force-delete` is safe here.** vdirsyncer normally stops when a list is suddenly empty, which would happen every time you clear your Inbox. The flag allows it. Posteo is read-only, and Git keeps the old entries. **Don't use this flag in a two-way sync.**
- **Diffs compare fields, not text.** `changes` reads both versions of a file and compares title, dates, tags and so on. It skips fields that apps update by themselves (`NOISE` in `app/ics.py`) and shows parent tasks by title.
- **No custom image.** TrueNAS only needs the pasted YAML. vdirsyncer is pinned to 0.21.0, but the packages it depends on are not.

## Good to know

- Changes made and undone between two runs are not recorded.
- A list deleted at Posteo stays in `data/calendars` and in `lists`.
- `changes` hides app-specific fields (`X-...`) and changes that affect only the time zone. They are still in Git: `git log -p` shows everything.
- `extract` covers one list at a time.
- Sharing settings, list names and colours are not backed up.
- `data/calendars` is a normal Git repository. Copy it somewhere else too, in case the server fails.

## If something goes wrong

| Log or symptom | Likely cause |
|---|---|
| `401` or `Unauthorized` | Wrong login in `secrets/`, or the app password was deleted |
| `Cannot connect to host` | No internet, or Posteo is down; the next run tries again |
| `Operation not permitted`, `Permission denied` | Dataset preset or owner, see install steps 1 and 4 |
| `index.lock` | A Git run was interrupted. If the message persists, stop the app, delete `data/calendars/.git/index.lock` and start it again |

To update vdirsyncer, change the version in `compose.yaml`, rename `data/venv` and restart the app. Delete the old folder once the new one works.

## Test

Run both from this folder. Neither contacts Posteo.

**Unit tests** take a few seconds and need `uv` and Git. `uv` creates the Python environment in `.venv` by itself. They test each module separately, using real Git repositories in `test/.tmp`:

```powershell
uv run pytest
```

| File | Covers |
|---|---|
| `test/unit/test_ics.py` | Reading fields, comparing versions, merging files |
| `test/unit/test_history.py` | Commits, finding versions by time, reading old files |
| `test/unit/test_calbackup.py` | Failed syncs, the loop, commands, and that Posteo stays read-only |

**In Rider** (needs the Python Community Edition plugin): run `uv sync` once in this folder, open the parent folder as the project, then pick **calendar-backup unit tests** in the run menu.

**The end-to-end test** runs the real vdirsyncer against a temporary calendar server in a container:

```powershell
podman run --rm -v "${PWD}/app:/app:ro" -v "${PWD}/test:/test:ro" docker.io/library/python:3.13 sh -c "python -m venv /tmp/venv && /tmp/venv/bin/pip install -q vdirsyncer==0.21.0 radicale && /tmp/venv/bin/python /test/e2e.py"
```
