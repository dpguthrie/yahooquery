"""Translate readable statement names to Yahoo series and project observations."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from typing import Literal

from .data import Names, names, observation
from .fields import FINANCIAL_FIELDS
from .transport import ResponseError

Statement = Literal[
    "income_statement", "balance_sheet", "cash_flow", "valuation", "all"
]
Frequency = Literal["annual", "quarterly", "monthly", "trailing"]

PERIODS = {"annual": "12M", "quarterly": "3M", "monthly": "1M", "trailing": "TTM"}
FIELDS = {k: v for group in FINANCIAL_FIELDS.values() for k, v in group.items()}
ALIASES = {
    "NetIncome": "NetIncomeAfterNonControllingMinorityInterests",
    "OperatingIncome": "TotalOperatingProfitLoss",
    "OperatingCashFlow": "CashFlowFromOperatingActivitiesIndirect",
    "InvestingCashFlow": "CashFlowFromInvestingActivities",
    "FinancingCashFlow": "CashFlowFromFinancingActivities",
}

SCHEMA = {
    "metric": str,
    "asOfDate": date,
    "periodType": str,
    "currencyCode": str,
    "reportedValue": float,
    "restatedValue": float,
}
WIDE_SCHEMA = {
    "symbol": str,
    "asOfDate": date,
    "periodType": str,
    "currencyCode": str,
    "valueType": str,
}


@dataclass(frozen=True)
class Metric:
    name: str
    frequency: str

    @property
    def label(self) -> str:
        return self.frequency + self.name

    @property
    def period(self) -> str:
        return PERIODS[self.frequency]


def select_metrics(metrics: Names, statement: str = "all") -> dict[str, str]:
    catalog = FIELDS if statement == "all" else FINANCIAL_FIELDS[statement]
    selected = {}
    for name in names(metrics):
        field = ALIASES.get(name, name)
        if field not in catalog:
            raise ValueError(f"Unknown financial metric for {statement}: {name}")
        selected[field] = catalog[field]
    return selected


def financial_metrics(
    statement: str, frequency: str | None, metrics: Names | None, trailing: bool
) -> dict[str, Metric]:
    if statement != "all" and statement not in FINANCIAL_FIELDS:
        raise ValueError(f"Unknown statement: {statement}")
    if frequency is None:
        frequency = "quarterly" if statement == "valuation" else "annual"
    if frequency not in PERIODS:
        raise ValueError(f"Unknown frequency: {frequency}")
    selected = FINANCIAL_FIELDS.get(statement, FIELDS)
    if metrics is not None:
        selected = select_metrics(metrics)
    result = {}
    frequencies = [frequency]
    if trailing and frequency != "trailing":
        frequencies.append("trailing")
    for prefix in frequencies:
        for field, code in selected.items():
            if prefix == "trailing" and field in FINANCIAL_FIELDS["balance_sheet"]:
                continue
            metric = Metric(field, prefix)
            result[f"{code}_{metric.period}"] = metric
    if not result:
        raise ValueError("Balance sheets have no trailing period")
    return result


def financial_observation(code: str, metric: Metric, point: dict) -> dict:
    if point.get("periodType", metric.period) != metric.period:
        raise ResponseError(f"Unexpected period for {code}: {point['periodType']}")
    if "dataIdV2" in point and point["dataIdV2"] != code.partition("_")[0]:
        raise ResponseError(f"Unexpected field ID for {code}")
    if point.get("currencyCode") is not None and not isinstance(
        point["currencyCode"], str
    ):
        raise ResponseError(f"Invalid currency for {code}")
    if "reportedValue" not in point and "restatedValue" not in point:
        raise ResponseError(f"Missing value for {code}")
    if point.get("asOfDate") is None:
        raise ResponseError(f"Missing asOfDate for {code}")
    row = observation(metric.label, point)
    row["periodType"] = metric.period
    return row


class FinancialLayout:
    schema = WIDE_SCHEMA

    def __init__(self, metrics: dict[str, Metric]):
        self._fields = {metric.label: metric.name for metric in metrics.values()}

    def rows(self, rows: list[dict]) -> list[dict]:
        """Keep periods, currencies and reported/restated figures distinct."""
        grouped = {}
        for row in rows:
            metric = self._fields[row["metric"]]
            for source in ("reportedValue", "restatedValue"):
                if source not in row:
                    continue
                key = (
                    row["symbol"],
                    row["asOfDate"],
                    row.get("periodType"),
                    row.get("currencyCode"),
                    source,
                )
                if key not in grouped:
                    grouped[key] = dict(zip(WIDE_SCHEMA, key, strict=False))
                if metric in grouped[key]:
                    raise ValueError(
                        f"Duplicate {metric} for {key}. Use layout='long'."
                    )
                grouped[key][metric] = row[source]
        return list(grouped.values())
