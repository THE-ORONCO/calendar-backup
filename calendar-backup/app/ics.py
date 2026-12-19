"""Reading, comparing and merging iCalendar text. No files, no Git, no network."""
import re
from collections.abc import Iterable
from datetime import datetime

type EntryKey = tuple[str, str]  # component and changed occurrence: ("VTODO", "") or ("VEVENT", "2027-01-12 09:00")
type Entry = dict[str, str]  # readable field names and values: {"title": "Bug", "due": "2027-01-12"}
type Titles = dict[str, str]  # titles by UID

# Fields that change without the user changing anything.
NOISE = {"DTSTAMP", "LAST-MODIFIED", "SEQUENCE", "CREATED", "COMPLETED", "UID", "PRODID"}
LABELS = {
    "SUMMARY": "title", "DUE": "due", "DTSTART": "start", "DTEND": "end",
    "CATEGORIES": "tags", "RRULE": "repeat", "DESCRIPTION": "notes",
    "RELATED-TO": "parent", "PERCENT-COMPLETE": "percent", "TRIGGER": "reminder",
}
KINDS = {"VTODO": "task", "VEVENT": "event"}
DATE_FIELDS = {"DUE", "DTSTART", "DTEND", "RECURRENCE-ID"}
DATE_FORMATS = (
    ("%Y%m%dT%H%M%SZ", "%Y-%m-%d %H:%M UTC"),
    ("%Y%m%dT%H%M%S", "%Y-%m-%d %H:%M"),
    ("%Y%m%d", "%Y-%m-%d"),
)
UID_FIELDS = {"parent", "related"}  # fields that refer to other entries


def unfold(text: str) -> list[str]:
    """Split into lines, joining long lines that were wrapped."""
    return text.replace("\r\n", "\n").replace("\n ", "").replace("\n\t", "").split("\n")


def split_line(line: str) -> tuple[str, str, str]:
    """Return name, parameters and value: 'DUE;TZID=X:2027' -> ('DUE', 'TZID=X', '2027'), respecting quoted parameters."""
    quoted = False
    for i, char in enumerate(line):
        if char == '"':
            quoted = not quoted
        elif char == ":" and not quoted:
            name, _, params = line[:i].partition(";")
            return name.upper(), params, line[i + 1:]
    return line.upper(), "", ""


def pretty(name: str, value: str) -> str:
    """Make a raw value readable."""
    if name in DATE_FIELDS:
        for pattern, shown in DATE_FORMATS:
            try:
                return datetime.strptime(value, pattern).strftime(shown)
            except ValueError:
                pass

    def handle_new_lines(m: re.Match[str]) -> str:
        return " / " if m[1] in "nN" else m[1]

    return re.sub(r"\\([nN,;\\])", handle_new_lines, value)


def parse(text: str) -> dict[EntryKey, Entry]:
    """Return the entries in one file. Usually one, or more if occurrences were changed."""
    entries: dict[EntryKey, Entry] = {}
    stack: list[str] = []  # the components we are inside of
    fields: dict[str, list[str]] | None = None  # of the current entry, None outside of entries
    key = ""
    for line in unfold(text):
        name, params, value = split_line(line)
        if name == "BEGIN":
            stack.append(value.upper())
            if len(stack) == 2 and stack[1] != "VTIMEZONE":
                fields, key = {}, ""
        elif name == "END":
            if len(stack) == 2 and fields is not None:
                entries[(stack[1], key)] = {k: ", ".join(sorted(v)) for k, v in fields.items()}
                fields = None
            if stack:
                stack.pop()
        elif fields is not None and name:
            if len(stack) > 2 and name != "TRIGGER":
                continue  # inside a reminder, only its time matters
            if name == "RECURRENCE-ID":
                key = pretty(name, value)
            elif name not in NOISE and not name.startswith("X-"):
                label = LABELS.get(name, name.lower())
                if name == "RELATED-TO" and "RELTYPE=" in params.upper() and "PARENT" not in params.upper():
                    label = "related"
                fields.setdefault(label, []).append(pretty(name, value))
    return entries


def uid_and_title(text: str) -> tuple[str | None, str | None]:
    """Return the first UID and the first title in a file, or None for what is missing."""
    uid = title = None
    for line in unfold(text):
        name, _, value = split_line(line)
        if name == "UID" and uid is None:
            uid = value
        elif name == "SUMMARY" and title is None:
            title = pretty(name, value)
    return uid, title


def describe_changes(where: str, old_text: str, new_text: str, names: Titles) -> list[str]:
    """Return one readable line per difference between two versions of a file.

    `where` is the name of the list. An empty text means the file did not exist.
    """
    def show(field_name: str, value: str) -> str:
        return names.get(value, value) if field_name in UID_FIELDS else value

    lines: list[str] = []
    old, new = parse(old_text), parse(new_text)
    for key in sorted(old.keys() | new.keys()):
        before, after = old.get(key, {}), new.get(key, {})
        kind, occurrence = key
        title = (after if key in new else before).get("title", "(no title)")
        head = f"[{where}] {KINDS.get(kind, kind.lower())} \"{title}\"" + (f" on {occurrence}" if occurrence else "")
        if key not in old:
            detail = ", ".join(f"{k}: {show(k, v)}" for k, v in after.items() if k != "title")
            lines.append(f"+ {head}" + (f" ({detail})" if detail else ""))
        elif key not in new:
            lines.append(f"- {head}")
        else:
            for field in sorted(before.keys() | after.keys()):
                a, b = before.get(field, "(none)"), after.get(field, "(none)")
                if a != b:
                    lines.append(f"~ {head} {field}: {show(field, a)} -> {show(field, b)}")
    return lines


def merge(texts: Iterable[str]) -> str:
    """Combine the entries of several files into one calendar file."""
    blocks: dict[str, None] = {}  # used as an ordered set: the same time zone is in many files
    for text in texts:
        depth = 0
        block: list[str] = []
        for line in text.replace("\r\n", "\n").split("\n"):
            if line.startswith("BEGIN:"):
                depth += 1
            if depth >= 2:
                block.append(line)
            if line.startswith("END:"):
                depth -= 1
                if depth == 1:
                    blocks["\r\n".join(block)] = None
                    block = []
    return "\r\n".join(["BEGIN:VCALENDAR", "VERSION:2.0", "PRODID:-//calendar-backup//EN", *blocks, "END:VCALENDAR", ""])
