import pytest

import ics
from conftest import calendar, task

ZONE = ("BEGIN:VTIMEZONE", "TZID:Europe/Berlin", "BEGIN:STANDARD", "DTSTART:19701025T030000", "END:STANDARD", "END:VTIMEZONE")


# --- unfold, split_line, pretty ---

@pytest.mark.parametrize("text", ["SUMMARY:Long\r\n  title", "SUMMARY:Long\n  title", "SUMMARY:Long \n\ttitle"])
def test_unfold_joins_wrapped_lines(text):
    assert ics.unfold(text) == ["SUMMARY:Long title"]


@pytest.mark.parametrize("line, expected", [
    ("SUMMARY:Title", ("SUMMARY", "", "Title")),
    ("due;VALUE=DATE:20270112", ("DUE", "VALUE=DATE", "20270112")),
    ("URL:https://example.org", ("URL", "", "https://example.org")),
    ('ATTENDEE;CN="Doe: Jane";ROLE=X:mailto:a@b.c', ("ATTENDEE", 'CN="Doe: Jane";ROLE=X', "mailto:a@b.c")),
    ("", ("", "", "")),
])
def test_split_line(line, expected):
    assert ics.split_line(line) == expected


@pytest.mark.parametrize("name, value, expected", [
    ("DUE", "20270112", "2027-01-12"),
    ("DUE", "20270112T090000", "2027-01-12 09:00"),
    ("DTSTART", "20270112T090000Z", "2027-01-12 09:00 UTC"),
    ("DUE", "not a date", "not a date"),
    ("SUMMARY", "20270112", "20270112"),
    ("SUMMARY", r"Milk\, eggs\; bread", "Milk, eggs; bread"),
    ("DESCRIPTION", r"one\ntwo\Nthree", "one / two / three"),
    ("SUMMARY", r"Look in C:\\new", r"Look in C:\new"),  # an escaped backslash is not a line break
])
def test_pretty(name, value, expected):
    assert ics.pretty(name, value) == expected


# --- parse ---

def test_parse_uses_readable_names():
    text = task("a", "SUMMARY:Title", "DUE;VALUE=DATE:20270112", "CATEGORIES:game", "PRIORITY:1")
    assert ics.parse(text) == {("VTODO", ""): {"title": "Title", "due": "2027-01-12", "tags": "game", "priority": "1"}}


@pytest.mark.parametrize("line", ["DTSTAMP:20270101T000000Z", "LAST-MODIFIED:20270101T000000Z", "SEQUENCE:4", "X-APP:1"])
def test_parse_ignores_noise(line):
    assert ics.parse(task("a", "SUMMARY:Title", line)) == ics.parse(task("a", "SUMMARY:Title"))


def test_parse_skips_time_zones():
    text = calendar(*ZONE, "BEGIN:VEVENT", "UID:a", "SUMMARY:Exam", "END:VEVENT")
    assert ics.parse(text) == {("VEVENT", ""): {"title": "Exam"}}


def test_parse_keeps_only_the_time_of_a_reminder():
    text = task("a", "SUMMARY:Title", "BEGIN:VALARM", "ACTION:DISPLAY", "DESCRIPTION:Beep", "TRIGGER:-PT15M", "END:VALARM")
    assert ics.parse(text) == {("VTODO", ""): {"title": "Title", "reminder": "-PT15M"}}


def test_parse_separates_changed_occurrences():
    text = calendar("BEGIN:VEVENT", "UID:a", "SUMMARY:Lecture", "RRULE:FREQ=WEEKLY", "END:VEVENT",
                    "BEGIN:VEVENT", "UID:a", "RECURRENCE-ID:20270112T090000", "SUMMARY:Moved", "END:VEVENT")
    assert ics.parse(text) == {("VEVENT", ""): {"title": "Lecture", "repeat": "FREQ=WEEKLY"},
                               ("VEVENT", "2027-01-12 09:00"): {"title": "Moved"}}


def test_parse_ignores_the_order_of_repeated_fields():
    assert ics.parse(task("a", "CATEGORIES:x", "CATEGORIES:y")) == ics.parse(task("a", "CATEGORIES:y", "CATEGORIES:x"))


@pytest.mark.parametrize("line, field", [
    ("RELATED-TO:p", "parent"),
    ("RELATED-TO;RELTYPE=PARENT:p", "parent"),
    ("RELATED-TO;RELTYPE=SIBLING:p", "related"),
])
def test_parse_tells_parents_from_other_relations(line, field):
    assert ics.parse(task("a", line)) == {("VTODO", ""): {field: "p"}}


@pytest.mark.parametrize("text", ["", "not a calendar", "END:VTODO", "BEGIN:VCALENDAR\nBEGIN:VTODO\nSUMMARY:Cut off"])
def test_parse_survives_broken_files(text):
    assert ics.parse(text) == {}


# --- uid_and_title ---

def test_uid_and_title():
    assert ics.uid_and_title(task("a", r"SUMMARY:Milk\, eggs")) == ("a", "Milk, eggs")
    assert ics.uid_and_title(task("a")) == ("a", None)
    assert ics.uid_and_title("") == (None, None)


# --- describe_changes ---

def test_added_entry_lists_its_details():
    new = task("a", "SUMMARY:Bug", "DUE:20270112", "RELATED-TO:pkg")
    assert ics.describe_changes("work", "", new, {"pkg": "Save system"}) == [
        '+ [work] task "Bug" (due: 2027-01-12, parent: Save system)']


def test_deleted_entry():
    assert ics.describe_changes("work", task("a", "SUMMARY:Bug", "DUE:20270112"), "", {}) == ['- [work] task "Bug"']


def test_changed_added_and_removed_fields():
    old = task("a", "SUMMARY:Bug", "DUE:20270112", "PRIORITY:1")
    new = task("a", "SUMMARY:Bug", "DUE:20270115", "CATEGORIES:game")
    assert ics.describe_changes("work", old, new, {}) == [
        '~ [work] task "Bug" due: 2027-01-12 -> 2027-01-15',
        '~ [work] task "Bug" priority: 1 -> (none)',
        '~ [work] task "Bug" tags: (none) -> game']


def test_renamed_entry_is_shown_under_its_new_title():
    assert ics.describe_changes("work", task("a", "SUMMARY:Old"), task("a", "SUMMARY:New"), {}) == [
        '~ [work] task "New" title: Old -> New']


def test_unchanged_entry_is_not_mentioned():
    old, new = task("a", "SUMMARY:Bug", "SEQUENCE:1"), task("a", "SUMMARY:Bug", "SEQUENCE:2")
    assert ics.describe_changes("work", old, new, {}) == []


def test_changed_occurrence_names_its_date():
    lecture = ("BEGIN:VEVENT", "UID:a", "SUMMARY:Lecture", "END:VEVENT")
    moved = ("BEGIN:VEVENT", "UID:a", "RECURRENCE-ID:20270112T090000", "SUMMARY:Lecture", "LOCATION:B12", "END:VEVENT")
    assert ics.describe_changes("uni", calendar(*lecture), calendar(*lecture, *moved), {}) == [
        '+ [uni] event "Lecture" on 2027-01-12 09:00 (location: B12)']


def test_missing_title_and_unknown_parent():
    assert ics.describe_changes("work", "", task("a", "RELATED-TO:gone"), {}) == ['+ [work] task "(no title)" (parent: gone)']


def test_deleted_entry_without_any_fields():
    assert ics.describe_changes("work", task("a"), "", {}) == ['- [work] task "(no title)"']


def test_only_parents_are_replaced_by_titles():
    new = task("a", "SUMMARY:Bug", "CATEGORIES:game")
    assert ics.describe_changes("work", "", new, {"game": "Some task"}) == ['+ [work] task "Bug" (tags: game)']


# --- merge ---

def test_merge_keeps_all_entries_and_one_copy_of_each_time_zone():
    texts = [calendar(*ZONE, "BEGIN:VEVENT", f"UID:{uid}", "SUMMARY:Exam", "END:VEVENT") for uid in ("a", "b")]
    merged = ics.merge(texts)
    assert merged.count("BEGIN:VCALENDAR") == merged.count("END:VCALENDAR") == 1
    assert merged.count("BEGIN:VTIMEZONE") == 1
    assert "UID:a\r\n" in merged and "UID:b\r\n" in merged


def test_merge_does_not_alter_entries():
    entry = "BEGIN:VTODO\r\nUID:a\r\nSUMMARY:Wrapped\r\n  title\r\nX-APP:1\r\nBEGIN:VALARM\r\nTRIGGER:-PT5M\r\nEND:VALARM\r\nEND:VTODO"
    assert entry in ics.merge([calendar(entry)])


def test_merge_accepts_unix_line_endings():
    assert ics.merge([task("a").replace("\r\n", "\n")]) == ics.merge([task("a")])
