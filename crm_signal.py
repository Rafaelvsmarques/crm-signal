"""Local, aggregate-only analysis of synthetic CRM funnel records."""
from __future__ import annotations

import argparse
import csv
from dataclasses import dataclass
from datetime import datetime, timezone
import json
from pathlib import Path
import re
import sys

ROOT = Path(__file__).resolve().parent
FIELDS = ("lead_id", "source", "created_at", "qualified_at", "demo_at", "won_at", "lost_at")
SOURCES = ("organic", "referral", "partner", "event", "other")
STAGES = ("new", "qualified", "demo", "won", "lost")


class ValidationError(ValueError):
    pass


def to_utc(value: str) -> datetime:
    try:
        result = datetime.fromisoformat(value.strip().replace("Z", "+00:00"))
    except ValueError as exc:
        raise ValidationError("invalid ISO-8601 timestamp") from exc
    if result.tzinfo is None or result.utcoffset() is None:
        raise ValidationError("timestamp must specify time zone")
    # Não aceite um fuso inválido só porque o parser o normalizou para outro horário.
    offset = re.search(r"[+-]([0-9]{2})(?::?([0-9]{2}))?(?::?([0-9]{2})(?:[.,][0-9]+)?)?$", value.strip())
    if offset and any(int(part) >= limit for part, limit in zip(offset.groups(), (24, 60, 60)) if part is not None):
        raise ValidationError("invalid time zone offset")
    return result.astimezone(timezone.utc)


@dataclass(frozen=True)
class Lead:
    lead_id: str
    source: str
    created: datetime
    qualified: datetime | None
    demo: datetime | None
    won: datetime | None
    lost: datetime | None

    def reached(self, field: str, as_of: datetime) -> bool:
        value = getattr(self, field)
        return value is not None and value <= as_of

    def stage_at(self, as_of: datetime) -> str:
        for field in ("won", "lost", "demo", "qualified"):
            if self.reached(field, as_of):
                return field
        return "new"


@dataclass(frozen=True)
class Import:
    leads: tuple[Lead, ...]
    rows: int
    duplicate_rows: int


def read_leads(path: Path) -> Import:
    """Strict schema and semantic deduplication (same ID + normalized events)."""
    unique = {}
    rows = duplicates = 0
    with path.open(encoding="utf-8-sig", newline="") as file:
        reader = csv.DictReader(file, strict=True)
        if reader.fieldnames is None or len(reader.fieldnames) != len(FIELDS) or set(reader.fieldnames) != set(FIELDS):
            raise ValidationError("CSV must contain exactly: " + ",".join(FIELDS))
        for row in reader:
            rows += 1
            try:
                if rows > 100_000:
                    raise ValidationError("maximum 100,000 rows")
                if None in row or any(row[f] is None for f in FIELDS):
                    raise ValidationError("missing or extra columns")
                lead_id = row["lead_id"].strip()
                if not re.fullmatch(r"L-[0-9]{1,12}", lead_id):
                    raise ValidationError("lead_id must be a synthetic ID (L- followed by digits)")
                source = row["source"].strip().lower()
                if source not in SOURCES:
                    raise ValidationError("unrecognized aggregate source")
                created = to_utc(row["created_at"])
                events = [to_utc(row[f]) if row[f].strip() else None for f in FIELDS[3:]]
                qualified, demo, won, lost = events
                if (demo is not None and qualified is None) or (won is not None and demo is None):
                    raise ValidationError("funnel milestones cannot skip qualification or demo")
                if won is not None and lost is not None:
                    raise ValidationError("won and lost are mutually exclusive")
                present = [created] + [t for t in events if t is not None]
                if any(left > right for left, right in zip(present, present[1:])):
                    raise ValidationError("milestones must be chronological")
                lead = Lead(lead_id, source, created, qualified, demo, won, lost)
                # Duplicatas idênticas não alteram o funil; divergências exigem correção da origem.
                if lead_id in unique:
                    if unique[lead_id] != lead:
                        raise ValidationError("conflicting duplicate lead ID")
                    duplicates += 1
                else:
                    unique[lead_id] = lead
            except (ValidationError, OverflowError) as exc:
                raise ValidationError(f"CSV line {reader.line_num}: {exc}") from exc
    return Import(tuple(unique.values()), rows, duplicates)


def pct(numerator: int, denominator: int) -> float | None:
    return round(100 * numerator / denominator, 2) if denominator else None


def aggregate(leads: list[Lead], as_of: datetime) -> dict:
    created = len(leads)
    qualified = sum(lead.reached("qualified", as_of) for lead in leads)
    demo = sum(lead.reached("demo", as_of) for lead in leads)
    won = sum(lead.reached("won", as_of) for lead in leads)
    lost = sum(lead.reached("lost", as_of) for lead in leads)
    current = {stage: 0 for stage in STAGES}
    for lead in leads:
        current[lead.stage_at(as_of)] += 1
    return {
        "created": created, "reached_qualified": qualified, "reached_demo": demo, "won": won, "lost": lost,
        "active": created-won-lost, "current_stages": current,
        "created_to_qualified_pct": pct(qualified, created),
        "qualified_to_demo_pct": pct(demo, qualified),
        "demo_to_won_pct": pct(won, demo),
        "created_to_won_pct": pct(won, created),
        "closed_win_rate_pct": pct(won, won+lost),
    }


def grouped(leads: list[Lead], as_of: datetime, by: str) -> dict:
    groups: dict[str, list[Lead]] = {}
    for lead in leads:
        key = lead.created.strftime("%Y-%m") if by == "cohort" else lead.source
        groups.setdefault(key, []).append(lead)
    return {key: aggregate(group, as_of) for key, group in sorted(groups.items())}


def create_report(dataset: Import, as_of: datetime) -> dict:
    if as_of.tzinfo is None or as_of.utcoffset() is None:
        raise ValidationError("snapshot time zone required")
    as_of = as_of.astimezone(timezone.utc)
    selected = [lead for lead in dataset.leads if lead.created <= as_of]
    return {
        "as_of_utc": as_of.isoformat(), "input_rows": dataset.rows,
        "duplicates_removed": dataset.duplicate_rows, "unique_leads": len(dataset.leads),
        "future_leads_excluded": len(dataset.leads)-len(selected),
        "overall": aggregate(selected, as_of), "by_creation_month_utc": grouped(selected, as_of, "cohort"),
        "by_source": grouped(selected, as_of, "source"),
    }


def render(data: dict) -> str:
    m = data["overall"]
    f = lambda v: "n/a" if v is None else f"{v:.2f}%"
    lines = [
        "CRM SIGNAL — aggregate synthetic funnel",
        f"Snapshot UTC: {data['as_of_utc']}",
        f"Input rows: {data['input_rows']} | duplicates removed: {data['duplicates_removed']} | future leads excluded: {data['future_leads_excluded']}",
        "",
        f"Cumulative funnel: created {m['created']} → qualified {m['reached_qualified']} → demo {m['reached_demo']} → won {m['won']}",
        f"Created → won: {f(m['created_to_won_pct'])} | Closed win rate: {f(m['closed_win_rate_pct'])}",
        f"Active {m['active']} | Lost {m['lost']} | Current stages: {m['current_stages']}",
        "",
        "Creation month (UTC) | Created | Won | Active | Conversion (created→won)",
    ]
    for key, item in data["by_creation_month_utc"].items():
        lines.append(f"{key:<20} | {item['created']:>7} | {item['won']:>3} | {item['active']:>6} | {f(item['created_to_won_pct'])}")
    lines.extend(["", "Source | Created | Won | Created→won"])
    for key, item in data["by_source"].items():
        lines.append(f"{key:<10} | {item['created']:>7} | {item['won']:>3} | {f(item['created_to_won_pct'])}")
    return "\n".join(lines)


def export_cohorts(data: dict, path: Path):
    fields = ("creation_month_utc", "created", "reached_qualified", "reached_demo", "won", "lost", "active", "created_to_won_pct", "closed_win_rate_pct")
    with path.open("w", newline="", encoding="utf-8") as file:
        writer = csv.DictWriter(file, fieldnames=fields)
        writer.writeheader()
        for cohort, row in data["by_creation_month_utc"].items():
            writer.writerow({"creation_month_utc": cohort, **{key: row[key] for key in fields[1:]}})


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input", type=Path, default=ROOT/"data"/"leads.csv")
    parser.add_argument("--as-of", help="Offset-aware ISO-8601 snapshot; defaults to current UTC")
    parser.add_argument("--format", choices=("text", "json"), default="text")
    parser.add_argument("--export-json", type=Path)
    parser.add_argument("--export-cohorts", type=Path)
    args = parser.parse_args()
    try:
        paths = [p.resolve() for p in (args.input, args.export_json, args.export_cohorts) if p is not None]
        # Nomes diferentes também podem apontar para o mesmo arquivo por um link físico.
        for index, path in enumerate(paths):
            for other in paths[index + 1:]:
                if path == other or (path.exists() and other.exists() and path.samefile(other)):
                    raise ValidationError("input and output paths must be distinct")
        data = create_report(read_leads(args.input), to_utc(args.as_of) if args.as_of else datetime.now(timezone.utc))
        payload = json.dumps(data, indent=2, ensure_ascii=False)
        if args.export_json:
            args.export_json.write_text(payload + "\n", encoding="utf-8")
        if args.export_cohorts:
            export_cohorts(data, args.export_cohorts)
        print(payload if args.format == "json" else render(data))
    except (ValidationError, OSError, UnicodeError, csv.Error, OverflowError) as exc:
        print(f"Import/report failed: {exc}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
