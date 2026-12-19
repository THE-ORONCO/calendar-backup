"""End-to-end test against a throwaway Radicale server inside the container.

Never contacts Posteo: the server address in the config is replaced.
"""
import base64
import os
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

BIN = Path(sys.executable).parent
WORK = Path("/tmp/work")  # gone when the container exits
DATA = WORK / "data"
URL = "http://127.0.0.1:5232/"
AUTH = "Basic " + base64.b64encode(b"tester:secret").decode()


def dav(method, path, body=None):
    request = urllib.request.Request(URL + path, method=method, data=body.encode() if body else None,
                                     headers={"Authorization": AUTH, "Content-Type": "text/calendar; charset=utf-8"})
    with urllib.request.urlopen(request) as response:
        return response.read().decode()


def entry(kind, uid, *lines, stamp="20260101T000000Z"):
    return "\r\n".join(["BEGIN:VCALENDAR", "VERSION:2.0", "PRODID:test", f"BEGIN:{kind}", f"UID:{uid}",
                        f"DTSTAMP:{stamp}", *lines, f"END:{kind}", "END:VCALENDAR", ""])


def tool(*args, expect=0):
    env = {**os.environ, "DATA": str(DATA), "VDIRSYNCER_CONFIG": str(WORK / "vdirsyncer.conf")}
    result = subprocess.run([sys.executable, "/app/calbackup.py", *args], env=env, capture_output=True, text=True)
    output = result.stdout + result.stderr
    assert result.returncode == expect, f"{args}: exit {result.returncode}\n{output}"
    return output


def check(name, condition, details=""):
    print(("PASS  " if condition else "FAIL  ") + name)
    if not condition:
        print(details)
        sys.exit(1)


def start_server():
    process = subprocess.Popen(
        [str(BIN / "radicale"), "--auth-type", "htpasswd", "--auth-htpasswd-filename", str(WORK / "users"),
         "--auth-htpasswd-encryption", "plain", "--storage-filesystem-folder", "/tmp/radicale",
         "--server-hosts", "127.0.0.1:5232"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    for _ in range(50):
        try:
            urllib.request.urlopen(URL + ".web/")
            return process
        except OSError:
            time.sleep(0.2)
    sys.exit("The test server did not start.")


WORK.mkdir(exist_ok=True)
(WORK / "users").write_text("tester:secret\n")
(WORK / "username").write_text("tester\n")
(WORK / "password").write_text("secret\n")
config = Path("/app/vdirsyncer.conf").read_text()
for old, new in (("https://posteo.de:8443/", URL), ("/data/", f"{DATA}/"), ("/secrets/", f"{WORK}/")):
    assert old in config
    config = config.replace(old, new)
(WORK / "vdirsyncer.conf").write_text(config)

server = start_server()
for name in ("projects", "inbox", "private"):
    dav("MKCALENDAR", f"tester/{name}/")
dav("PUT", "tester/projects/pkg.ics", entry("VTODO", "pkg", "SUMMARY:Save system", "CATEGORIES:jumpgame"))
dav("PUT", "tester/projects/bug.ics", entry("VTODO", "bug", "SUMMARY:Fix save corruption", "DUE;VALUE=DATE:20270112"))
dav("PUT", "tester/projects/old.ics", entry("VTODO", "old", "SUMMARY:Grüße\\, Umlaut task"))
dav("PUT", "tester/inbox/in.ics", entry("VTODO", "in", "SUMMARY:Sort me"))
dav("PUT", "tester/private/ev.ics", entry("VEVENT", "ev", "SUMMARY:Dentist", "DTSTART:20270110T090000Z", "DTEND:20270110T093000Z"))

out = tool("once")
out = tool("lists")
check("first backup copies tasks and events", "projects: 3" in out and "inbox: 1" in out and "Dentist" in out, out)
time.sleep(2)
before_changes = time.strftime("%Y-%m-%d %H:%M:%S")
time.sleep(2)

dav("PUT", "tester/projects/bug.ics", entry("VTODO", "bug", "SUMMARY:Fix save corruption", "DUE;VALUE=DATE:20270115", "RELATED-TO:pkg"))
dav("PUT", "tester/projects/pkg.ics", entry("VTODO", "pkg", "SUMMARY:Save system", "CATEGORIES:jumpgame", stamp="20260202T000000Z"))
dav("DELETE", "tester/projects/old.ics")
dav("DELETE", "tester/inbox/in.ics")
dav("PUT", "tester/projects/new.ics", entry("VTODO", "new", "SUMMARY:Added by agent", "RELATED-TO;RELTYPE=PARENT:pkg"))
tool("once")
out = tool("changes", before_changes)
check("diff shows a changed date", '"Fix save corruption" due: 2027-01-12 -> 2027-01-15' in out, out)
check("diff shows the work package by name", "parent: (none) -> Save system" in out and "(parent: Save system)" in out, out)
check("diff shows added and deleted tasks", '+ [projects] task "Added by agent"' in out and '- [projects] task "Grüße, Umlaut task"' in out, out)
check("diff hides pure timestamp changes", 'task "Save system"' not in out, out)
check("an emptied list is backed up as empty", "inbox: 0" in tool("lists"))
print("\n--- sample output of 'changes' ---\n" + out + "---\n")

snapshot = {p: dav("GET", f"tester/projects/{p}.ics") for p in ("pkg", "bug", "new")}
local = DATA / "calendars" / "projects"
(local / "pkg.ics").unlink()
(local / "bug.ics").write_text(entry("VTODO", "bug", "SUMMARY:TAMPERED"))
(local / "evil.ics").write_text(entry("VTODO", "evil", "SUMMARY:Local only"))
tool("once")
tool("once")
check("local damage never reaches the server", all(dav("GET", f"tester/projects/{p}.ics") == s for p, s in snapshot.items())
      and "Local only" not in dav("GET", "tester/projects/"))
out = tool("lists")
check("the local copy repairs itself", "Save system" in out and "TAMPERED" not in out and "projects: 3" in out, out)

out = tool("extract", "projects", before_changes)
restored = Path(out.split(" to ", 1)[1].strip()).read_text("utf-8")
check("extract returns the earlier state", "Umlaut task" in restored and "20270112" in restored
      and "Added by agent" not in restored and restored.count("BEGIN:VTODO") == 3, restored)
dav("MKCALENDAR", "tester/restored/")
dav("PUT", "tester/restored/", restored)
check("a server accepts the extracted file", "Umlaut task" in dav("GET", "tester/restored/"))

tool("once")
check("a new list is picked up automatically", "restored: 3" in tool("lists"))
dav("DELETE", "tester/restored/")
tool("once")
check("a list deleted on the server stays in the backup", "restored: 3" in tool("lists"))

server.terminate()
server.wait()
out = tool("once", expect=1)
check("an unreachable server is reported and loses nothing", "FAILED" in out and "projects: 3" in tool("lists"), out)
print("\nAll tests passed.")
