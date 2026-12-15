# file: groups_builder.py
#!/usr/bin/env python3
"""Normalize and deduplicate Telegram invite links into groups.json."""

import json
import os
import re
import sys

INVITE_RE = re.compile(
    r"^(?:https?://)?(?:www\.)?(?:t\.me|telegram\.me)/(?:\+|joinchat/)([A-Za-z0-9_-]+)/?$",
    re.IGNORECASE,
)


def load_json(path, default):
    try:
        with open(path, "r", encoding="utf-8") as handle:
            return json.load(handle)
    except FileNotFoundError:
        return default


def normalize_link(raw):
    link = str(raw or "").strip()
    if not link:
        return None
    match = INVITE_RE.match(link)
    if not match:
        return None
    invite_hash = match.group(1)
    return "https://t.me/+%s" % invite_hash, invite_hash


def normalize_id(raw):
    if raw is None or raw == "":
        return None, None
    try:
        value = int(raw)
    except (TypeError, ValueError):
        return None, "id is not an integer"
    if value >= 0 or not str(value).startswith("-100"):
        return None, "id must be a negative -100 supergroup/channel id"
    return value, None


class Builder:
    def __init__(self):
        self.by_hash = {}
        self.order = []
        self.skipped = 0
        self.invalid = 0
        self.warnings = []

    def warn(self, message):
        self.warnings.append(message)

    def add(self, group_id, raw_invites, label):
        clean_invites = []
        for raw in raw_invites:
            normalized = normalize_link(raw)
            if normalized is None:
                self.warn("%s: not a valid invite link: %r" % (label, raw))
                self.invalid += 1
                continue
            clean_invites.append(normalized)

        if not clean_invites:
            self.skipped += 1
            return

        gid, id_error = normalize_id(group_id)
        if id_error:
            self.warn("%s: %s; leaving id null" % (label, id_error))

        for link, invite_hash in clean_invites:
            if invite_hash in self.by_hash:
                existing = self.by_hash[invite_hash]
                if link not in existing["invites"]:
                    existing["invites"].append(link)
                if existing.get("id") is None and gid is not None:
                    existing["id"] = gid
                elif (existing.get("id") is not None and gid is not None
                      and existing["id"] != gid):
                    self.warn("%s: hash %s maps to two ids (%s, %s); keeping %s"
                              % (label, invite_hash, existing["id"], gid, existing["id"]))
                continue
            entry = {"id": gid, "invites": [link]}
            self.by_hash[invite_hash] = entry
            self.order.append(entry)

    def result(self):
        return self.order


def parse_text(builder, path):
    with open(path, "r", encoding="utf-8", errors="replace") as handle:
        for line_number, line in enumerate(handle, 1):
            text = line.strip()
            if not text or text.startswith("#"):
                continue
            builder.add(None, [text], "%s:%d" % (path, line_number))


def parse_json_file(builder, path):
    data = load_json(path, None)
    if data is None:
        raise SystemExit("input file not found: %s" % path)
    if isinstance(data, dict):
        data = data.get("groups")
    if not isinstance(data, list):
        raise SystemExit("JSON input must be a list of group objects")

    for index, entry in enumerate(data):
        label = "%s[%d]" % (path, index)
        if not isinstance(entry, dict):
            builder.warn("%s: entry is not an object" % label)
            builder.skipped += 1
            continue
        invites = entry.get("invites")
        if isinstance(invites, str):
            invites = [invites]
        if not isinstance(invites, list):
            builder.warn("%s: missing invites list" % label)
            builder.skipped += 1
            continue
        builder.add(entry.get("id"), invites, label)


def main():
    if len(sys.argv) != 2:
        print("usage: python groups_builder.py <input_file>")
        return 2

    input_path = sys.argv[1]
    if not os.path.isfile(input_path):
        print("input file not found: %s" % input_path)
        return 2

    config = load_json("config.json", {})
    output_path = config.get("groups_file", "groups.json")

    builder = Builder()
    if input_path.lower().endswith(".json"):
        parse_json_file(builder, input_path)
    else:
        parse_text(builder, input_path)

    groups = builder.result()
    temp_path = output_path + ".tmp"
    with open(temp_path, "w", encoding="utf-8") as handle:
        json.dump(groups, handle, indent=2)
        handle.flush()
        os.fsync(handle.fileno())
    os.replace(temp_path, output_path)

    unique_invites = sum(len(group["invites"]) for group in groups)
    print("wrote %s" % output_path)
    print("total groups: %d" % len(groups))
    print("total unique invites: %d" % unique_invites)
    print("skipped entries: %d" % builder.skipped)
    print("invalid invite fields: %d" % builder.invalid)
    for warning in builder.warnings:
        print("WARN %s" % warning)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
