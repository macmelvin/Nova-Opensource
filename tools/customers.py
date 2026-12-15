#!/usr/bin/env python3
"""A private customer register for NOVA licences. It is a plain CSV file you can open and edit in Excel.

  python3 tools/customers.py new "Anna"              The usual one: add the customer AND publish their licence in one go.
  python3 tools/customers.py add [--name "Anna"]     Only add a row: makes the ID and a public reference.
  python3 tools/customers.py list                    Show everyone.
  python3 tools/customers.py due [--days 7]          Who needs a new licence soon.
  python3 tools/customers.py issue ID [--until DATE] Sign and publish that customer's licence, then record the date.
  python3 tools/customers.py issue --due             Do this for everyone who is due.

Where things live (set with environment variables):
  NOVA_CUSTOMERS     the register file. Default: nova-customers.csv in your home folder. Keep it OUT of the repo.
  NOVA_LICENCE_KEY   your signing key. Default: ~/nova-signing-key/nova-update-private.pem
  LICENCE_REPO       your local clone of the public licence repository (needed for "issue").

The "name" column is private: only you see it, and you can edit it in Excel at any time.
The "reference" column (C0001, C0002 ...) is the only thing written into a published licence,
because anyone can decode a published licence. Never put a real name in the reference column.
"""
import argparse
import csv
import datetime
import os
import secrets
import string
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
COLUMNS = ["customer_id", "name", "reference", "licensed_until", "last_issued", "notes"]
ALPHABET = string.ascii_letters + string.digits


def register_path():
    return Path(os.path.expanduser(os.environ.get("NOVA_CUSTOMERS") or "~/nova-customers.csv"))


def key_path():
    return os.path.expanduser(os.environ.get("NOVA_LICENCE_KEY") or "~/nova-signing-key/nova-update-private.pem")


def load():
    path = register_path()
    if not path.exists():
        return []
    with path.open(newline="", encoding="utf-8-sig") as handle:
        rows = list(csv.DictReader(handle))
    return [{column: (row.get(column) or "").strip() for column in COLUMNS} for row in rows]


def save(rows):
    path = register_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    with tmp.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=COLUMNS)
        writer.writeheader()
        writer.writerows(rows)
    os.replace(tmp, path)
    os.chmod(path, 0o600)


def default_until(today=None):
    """The last day of next month, so a licence always covers the rest of this month and all of the next."""
    today = today or datetime.date.today()
    first_after_next = (today.replace(day=1) + datetime.timedelta(days=62)).replace(day=1)
    return first_after_next - datetime.timedelta(days=1)


def next_reference(rows):
    numbers = [int(r["reference"][1:]) for r in rows if r["reference"][:1] == "C" and r["reference"][1:].isdigit()]
    return "C%04d" % (max(numbers, default=0) + 1)


def create(name, allow_duplicate=False):
    """Add one customer row and save it. Refuses a name that is already in the register, unless told otherwise."""
    rows = load()
    name = (name or "").strip()
    if name and not allow_duplicate:
        same = [r for r in rows if r["name"].lower() == name.lower()]
        if same:
            raise SystemExit("There is already a customer called '%s' (%s). To renew them, run: issue %s\n"
                             "To add another with the same name on purpose, add --again."
                             % (name, same[0]["reference"], same[0]["customer_id"]))
    existing = {r["customer_id"] for r in rows}
    customer = "".join(secrets.choice(ALPHABET) for _ in range(24))
    while customer in existing:
        customer = "".join(secrets.choice(ALPHABET) for _ in range(24))
    row = {"customer_id": customer, "name": name, "reference": next_reference(rows),
           "licensed_until": "", "last_issued": "", "notes": ""}
    rows.append(row)
    save(rows)
    return row


def add(args):
    row = create(args.name, args.again)
    print("Added %s (reference %s)." % (row["customer_id"], row["reference"]))
    print("Give the customer this ID once; they paste it on the NOVA licence screen.")
    print("Then run:  python3 tools/customers.py issue %s" % row["customer_id"])


def new(args):
    """Add the customer and publish their licence. If publishing fails, the row stays and can be issued again."""
    row = create(args.name, args.again)
    rows = load()
    until = datetime.date.fromisoformat(args.until) if args.until else default_until()
    try:
        issue_one(rows, next(r for r in rows if r["customer_id"] == row["customer_id"]), until)
    except subprocess.CalledProcessError:
        raise SystemExit("The licence was not published. The customer is saved; run again with:  issue %s"
                         % row["customer_id"])
    print()
    print("Done. Customer %s (%s), licensed until %s." % (row["name"] or row["reference"], row["reference"], until))
    print("Send them the installer, then this ID as a separate text message:")
    print()
    print("    %s" % row["customer_id"])


def show(args):
    rows = load()
    if not rows:
        print("No customers yet. Add one with: python3 tools/customers.py add")
        return
    for r in rows:
        print("%-24s  %-6s  until %-10s  %s" % (r["customer_id"], r["reference"],
                                                  r["licensed_until"] or "(none)", r["name"]))


def due_rows(rows, days, today=None):
    today = today or datetime.date.today()
    limit = today + datetime.timedelta(days=days)
    out = []
    for r in rows:
        try:
            until = datetime.date.fromisoformat(r["licensed_until"])
        except ValueError:
            out.append(r)  # never issued, or the date was edited into something unreadable
            continue
        if until <= limit:
            out.append(r)
    return out


def due(args):
    rows = due_rows(load(), args.days)
    if not rows:
        print("Nobody needs a new licence in the next %d days." % args.days)
        return
    for r in rows:
        print("%-24s  %-6s  until %-10s  %s" % (r["customer_id"], r["reference"],
                                                  r["licensed_until"] or "(none)", r["name"]))


def issue_one(rows, row, until):
    if not row["reference"]:
        row["reference"] = next_reference(rows)
    script = ROOT / "tools" / "issue_licence.sh"
    subprocess.run([str(script), key_path(), row["customer_id"], row["reference"], until.isoformat()], check=True)
    row["licensed_until"] = until.isoformat()
    row["last_issued"] = datetime.date.today().isoformat()
    save(rows)


def issue(args):
    rows = load()
    if args.due:
        todo = due_rows(rows, args.days)
    else:
        todo = [r for r in rows if r["customer_id"] == args.customer]
        if not todo:
            raise SystemExit("No customer with that ID in %s. Use 'list' to see them." % register_path())
    if not todo:
        print("Nobody to issue.")
        return
    try:
        until = datetime.date.fromisoformat(args.until) if args.until else default_until()
    except ValueError:
        raise SystemExit("The date must look like 2027-01-31.")
    for row in todo:
        issue_one(rows, row, until)


def main(argv):
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = parser.add_subparsers(dest="command", required=True)
    p = sub.add_parser("add")
    p.add_argument("--name", default="")
    p.add_argument("--again", action="store_true", help="allow a name that is already in the register")
    p.set_defaults(run=add)
    p = sub.add_parser("new")
    p.add_argument("name")
    p.add_argument("--until")
    p.add_argument("--again", action="store_true", help="allow a name that is already in the register")
    p.set_defaults(run=new)
    sub.add_parser("list").set_defaults(run=show)
    p = sub.add_parser("due")
    p.add_argument("--days", type=int, default=7)
    p.set_defaults(run=due)
    p = sub.add_parser("issue")
    p.add_argument("customer", nargs="?")
    p.add_argument("--until")
    p.add_argument("--due", action="store_true")
    p.add_argument("--days", type=int, default=7)
    p.set_defaults(run=issue)
    args = parser.parse_args(argv)
    if args.command == "issue" and not args.due and not args.customer:
        parser.error("give a customer ID, or use --due")
    args.run(args)


if __name__ == "__main__":
    main(sys.argv[1:])
