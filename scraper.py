"""K3Y January UTC schedule. Run with --input schedule-source.txt --dry-run to check offline."""
import argparse
import json
import os
import re
import sys
import tempfile
from datetime import date, datetime
from pathlib import Path


EVENT_YEAR = 2027
URL = "https://www.skccgroup.com/k3y/slot_list.php?format=txt"
CACHE = Path(__file__).resolve().parent / "data" / "schedule-cache.json"
STATES = set(("AL AK AZ AR CA CO CT DE DC FL GA HI ID IL IN IA KS KY LA ME MD MA MI MN "
              "MS MO MT NE NV NH NJ NM NY NC ND OH OK OR PA RI SC SD TN TX UT VT VA WA "
              "WV WI WY PR VI GU AS MP").split())


def parse(text, year):
    lines = text.lstrip("\ufeff").splitlines()
    header = lines[0] if lines else ""
    match = re.search(r"Updated:\s*(\d{4}-\d\d-\d\d) @ (\d{4}) UTC\. (\d{1,3}(?:,\d{3})+|\d+) entr(?:ies|y)", header)
    if not header.startswith("K3Y Op Schedule") or not match:
        raise ValueError("Missing K3Y schedule header or count")
    updated = datetime.strptime(match[1] + match[2], "%Y-%m-%d%H%M")
    if (updated.year, updated.month) not in ((year - 1, 12), (year, 1), (year, 2)):
        raise ValueError(f"Check event year {year} against source timestamp {updated} UTC")
    expected = int(match[3].replace(",", ""))
    records, numbers, swapped = [], {}, set()
    for index, line in enumerate(lines[1:], 2):
        if not line.strip():
            continue
        try:
            day, start, end, area, operator = (s.strip() for s in line.split("\t"))
            session = date(year, 1, int(day))
            for clock in (start, end):
                if not re.fullmatch(r"(?:[01]\d|2[0-3]):[0-5]\d", clock):
                    raise ValueError("invalid UTC time")
            # Some entries use CALL_ST-Name-Number. Keep trailing _notes separate.
            alternate = re.fullmatch(
                r"([A-Z0-9/]+)_([A-Z]{2})-([^-]+)-(\d+[CTS]?)(?:_.*)?",
                operator, re.I,
            )
            if alternate and alternate[2].upper() in STATES:
                operator = "-".join((alternate[1], alternate[3], alternate[2].upper(), alternate[4]))
            operator = re.sub(r"(-\d+[CTS]?)(?:_.*|-[A-Za-z]+)$", r"\1", operator, flags=re.I)
            fields = [s.strip() for s in operator.split("-")]
            guest = re.fullmatch(r"([A-Z0-9/]+)-([^-]+)--?([A-Z]{3})", operator)
            if guest and area == "OC-" + guest[3]:
                call, name, state = guest.groups()
                number = ""
            else:
                if len(fields) == 3:
                    fields.insert(2, "NA")
                call, name, state, number = fields
                if not all((call, name, number, area)) or not re.fullmatch(r"\d+[CTS]?", number, re.I):
                    raise ValueError("invalid operator data")
            if area.startswith("K3Y/") and name in STATES and state.isalpha() and len(state) > 2:
                name, state = state, name
                swapped.add(call)
            number = number.upper()
            numbers.setdefault(call, set()).add(number)
            records.append(dict(utc_start=start, utc_end=end, k3y_area=area,
                                session_date=session.strftime("%m/%d/%y"), callsign=call,
                                name=name, state=state or "NA", skcc_nr=number))
        except ValueError as error:
            raise ValueError(f"Line {index}: {error} in {line!r}") from error
    if not records or len(records) != expected:
        raise ValueError(f"Header reports {expected}, parsed {len(records)}. Need a complete nonempty schedule.")
    if swapped:
        print("Reordered name/state for", ", ".join(sorted(swapped)))
    for call, ids in numbers.items():
        if len(ids) > 1:
            print(f"Warning: {call} has multiple SKCC numbers, kept as listed: {sorted(ids)}", file=sys.stderr)
    print(header)
    print(f"January {year}: {len(records)} records, {len(numbers)} callsigns")
    records.sort(key=lambda r: (r["session_date"], r["utc_start"], r["k3y_area"]))
    return records, updated


def save(records, updated, path):
    payload = dict(generated_utc=updated.strftime("%Y-%m-%d @ %H:%M:%SZ"), records=records)
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.exists():
        try:
            if json.loads(path.read_text(encoding="utf-8")) == payload:
                print("Schedule unchanged")
                return
        except (ValueError, AttributeError):
            pass
    with tempfile.NamedTemporaryFile("w", encoding="utf-8", dir=path.parent, delete=False) as tmp:
        temp = Path(tmp.name)
    try:
        temp.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")
        os.replace(temp, path)
    finally:
        if temp.exists():
            temp.unlink()
    print("Wrote", path)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--year", type=int, default=EVENT_YEAR)
    parser.add_argument("--input", type=Path, help="Read a saved text schedule instead of downloading")
    parser.add_argument("--dry-run", action="store_true", help="Validate without writing")
    parser.add_argument("--output", type=Path, default=CACHE)
    args = parser.parse_args()
    if args.input:
        raw = args.input.read_bytes()
    else:
        import requests
        response = requests.get(URL, timeout=20)

        print("HTTP status:", response.status_code)
        print("Content-Type:", response.headers.get("Content-Type"))
        print("Server:", response.headers.get("Server"))
        print("Response size:", len(response.content))
        print("Redirects:", len(response.history))

        if not response.text.lstrip().startswith("K3Y Op Schedule"):
            print("Unexpected response:")
            print(repr(response.text[:300]))

        response.raise_for_status()
        raw = response.content
    records, updated = parse(raw.decode("utf-8-sig"), args.year)
    if args.dry_run:
        print("Sample:", records[0])
        print("Dry run complete. No files written.")
    else:
        save(records, updated, args.output)


if __name__ == "__main__":
    try:
        main()
    except (OSError, ValueError) as exc:
        sys.exit(f"Schedule update failed: {exc}")
