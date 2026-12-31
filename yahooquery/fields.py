"""Yahoo field IDs and display groups from public statements and Key Statistics."""

import csv
from pathlib import Path
from typing import Literal, TypedDict

Template = Literal["N", "B", "I", "V"]
TEMPLATES: dict[Template, str] = {
    "N": "Normal",
    "B": "Bank",
    "I": "Insurance company",
    "V": "Investment company",
}
CATALOG = Path(__file__).with_name("metrics.csv")


class TemplateInfo(TypedDict):
    template: Template
    description: str


def _load() -> tuple[dict[str, dict[str, str]], dict[str, dict[str, str]]]:
    fields: dict[str, dict[str, str]] = {}
    rows = {}
    with CATALOG.open(encoding="utf-8", newline="") as source:
        for row in csv.DictReader(source):
            name = row["metric"]
            fields.setdefault(row["statement"], {})[name] = row["yahoo_id"]
            rows[name] = row
    return fields, rows


FINANCIAL_FIELDS, METRICS = _load()
