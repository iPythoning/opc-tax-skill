#!/usr/bin/env python3
"""Build auditable trial-balance and statement data from approved CSV journals."""

from __future__ import annotations

import argparse
import csv
import json
import sys
from collections import defaultdict
from datetime import date, datetime
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
from pathlib import Path
from typing import Any


CENT = Decimal("0.01")
ZERO = Decimal("0")
MAX_AMOUNT = Decimal("1000000000000")
PROFIT_FIELDS = (
    "revenue",
    "cost",
    "taxes_and_surcharges",
    "selling_expense",
    "administrative_expense",
    "rd_expense",
    "finance_expense",
    "other_income",
    "investment_income",
    "net_hedging_income",
    "fair_value_change",
    "credit_impairment",
    "asset_impairment",
    "asset_disposal_income",
    "non_operating_income",
    "non_operating_expense",
)
BALANCE_FIELDS = {
    "asset": {
        "monetary_funds",
        "short_term_investments",
        "notes_receivable",
        "accounts_receivable",
        "prepayments",
        "dividends_receivable",
        "interest_receivable",
        "other_receivables",
        "inventory",
        "long_term_bond_investments",
        "long_term_equity_investments",
        "fixed_assets",
        "construction_in_progress",
        "construction_materials",
        "productive_biological_assets",
        "intangible_assets",
        "long_term_deferred_expenses",
        "pending_property_gains_losses",
    },
    "liability": {
        "short_term_borrowing",
        "notes_payable",
        "accounts_payable",
        "advances_from_customers",
        "payroll_payable",
        "taxes_payable",
        "interest_payable",
        "profit_payable",
        "other_payables",
        "deferred_income",
        "long_term_borrowings",
        "long_term_payables",
    },
    "equity": {
        "paid_in_capital",
        "capital_reserve",
        "surplus_reserve",
        "current_year_profit",
        "retained_earnings",
    },
}
CSV_FIELDS = {
    "account-map": (
        "entity_id",
        "accounting_standard",
        "account_code",
        "account_name",
        "normal_balance",
        "statement",
        "report_field",
        "report_multiplier",
    ),
    "opening": ("entity_id", "batch_id", "account_code", "debit_opening", "credit_opening"),
    "journal": (
        "entity_id",
        "batch_id",
        "voucher_line_id",
        "voucher_id",
        "date",
        "source_document_id",
        "account_code",
        "debit",
        "credit",
        "description",
        "entry_type",
        "approved",
    ),
}
REQUIRED_CLOSE_CHECKS = {
    "bank_reconciled",
    "invoices_reconciled",
    "payroll_reconciled",
    "contracts_reviewed",
    "shareholder_transactions_reviewed",
    "fixed_assets_and_depreciation_reviewed",
    "taxes_accrued",
    "cutoff_reviewed",
}


def money(value: str | None, label: str, errors: list[str]) -> Decimal:
    try:
        amount = Decimal((value or "").strip())
    except InvalidOperation:
        errors.append(f"{label} 不是有效金额")
        return ZERO
    if not amount.is_finite():
        errors.append(f"{label} 必须是有限金额")
        return ZERO
    if amount < 0:
        errors.append(f"{label} 不得为负数，请填入正确借方或贷方")
        return ZERO
    if amount > MAX_AMOUNT:
        errors.append(f"{label} 超出内置账簿支持的单笔金额上限")
        return ZERO
    if amount.quantize(CENT) != amount:
        errors.append(f"{label} 最多保留两位小数")
    return amount.quantize(CENT, rounding=ROUND_HALF_UP)


def iso_date(value: str, label: str, errors: list[str]) -> date | None:
    try:
        parsed = date.fromisoformat(value)
    except ValueError:
        errors.append(f"{label} 必须是 YYYY-MM-DD")
        return None
    if parsed.isoformat() != value:
        errors.append(f"{label} 必须是规范 ISO 日期")
        return None
    return parsed


def read_csv(path: Path, label: str, errors: list[str]) -> list[dict[str, str]]:
    try:
        with path.open(newline="", encoding="utf-8-sig") as handle:
            reader = csv.DictReader(handle)
            fieldnames = reader.fieldnames
            if fieldnames is None:
                errors.append(f"{label} 缺少表头")
                return []
            expected = CSV_FIELDS[label]
            if len(fieldnames) != len(set(fieldnames)):
                errors.append(f"{label} 存在重复列名")
                return []
            if set(fieldnames) != set(expected):
                missing = sorted(set(expected) - set(fieldnames))
                extra = sorted(set(fieldnames) - set(expected))
                errors.append(f"{label} 表头不匹配；缺少={missing}，多余={extra}")
                return []
            return list(reader)
    except (OSError, UnicodeError, csv.Error) as exc:
        errors.append(f"无法读取 {path}: {exc}")
        return []


def read_controls(path: Path, errors: list[str]) -> dict[str, Any]:
    try:
        with path.open(encoding="utf-8") as handle:
            value = json.load(handle)
    except (OSError, UnicodeError, json.JSONDecodeError) as exc:
        errors.append(f"无法读取控制清单 {path}: {exc}")
        return {}
    if not isinstance(value, dict):
        errors.append("控制清单必须是 JSON 对象")
        return {}
    return value


def as_json_amount(value: Decimal) -> float:
    return float(value.quantize(CENT, rounding=ROUND_HALF_UP))


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="从批准的复式记账 CSV 生成科目余额表和财务报表数据")
    parser.add_argument("--account-map", required=True, type=Path)
    parser.add_argument("--opening-balances", required=True, type=Path)
    parser.add_argument("--journal", required=True, type=Path)
    parser.add_argument("--controls", required=True, type=Path)
    parser.add_argument("--period-start", required=True)
    parser.add_argument("--period-end", required=True)
    parser.add_argument("--new-entity", action="store_true", help="新设企业确无期初余额时使用")
    parser.add_argument(
        "--confirm-no-activity",
        action="store_true",
        help="经银行、发票、工资、合同和股东往来核验后，确认期间确无凭证时使用",
    )
    return parser.parse_args()


def main() -> int:
    args = parse_args()
    errors: list[str] = []
    control_errors: list[str] = []
    warnings: list[str] = []
    period_start = iso_date(args.period_start, "period_start", errors)
    period_end = iso_date(args.period_end, "period_end", errors)
    if period_start and period_end and period_start > period_end:
        errors.append("period_start 不得晚于 period_end")

    controls = read_controls(args.controls, control_errors)
    entity_id = controls.get("entity_id")
    batch_id = controls.get("batch_id")
    accounting_standard = controls.get("accounting_standard")
    if not isinstance(entity_id, str) or not entity_id.strip():
        control_errors.append("控制清单 entity_id 缺失")
        entity_id = ""
    if not isinstance(batch_id, str) or not batch_id.strip():
        control_errors.append("控制清单 batch_id 缺失")
        batch_id = ""
    if accounting_standard != "small_business_accounting_standard":
        control_errors.append("内置科目映射当前仅支持 small_business_accounting_standard")
    controlled_start = controls.get("tax_year_start")
    controlled_end = controls.get("period_end")
    incorporation_date_text = controls.get("incorporation_date")
    incorporation_date = (
        iso_date(incorporation_date_text, "控制清单 incorporation_date", control_errors)
        if isinstance(incorporation_date_text, str)
        else None
    )
    if incorporation_date is None and not isinstance(incorporation_date_text, str):
        control_errors.append("控制清单 incorporation_date 缺失")
    if controlled_start != args.period_start:
        control_errors.append("控制清单 tax_year_start 必须与 period_start 一致")
    if controlled_end != args.period_end:
        control_errors.append("控制清单 period_end 必须与 period_end 一致")
    if period_start:
        is_calendar_year_start = period_start.month == 1 and period_start.day == 1
        is_incorporation_start = args.new_entity and incorporation_date == period_start
        if not is_calendar_year_start and not is_incorporation_start:
            control_errors.append("financials_ytd 必须从 1 月 1 日或新设企业成立日开始")
        if args.new_entity and incorporation_date != period_start:
            control_errors.append("新设企业成立日必须与纳税年度起始日一致")
        if not args.new_entity and not is_calendar_year_start:
            control_errors.append("非新设企业的本年累计必须从 1 月 1 日开始")
    if incorporation_date and period_end and incorporation_date > period_end:
        control_errors.append("企业成立日不得晚于报表截止日")
    if controls.get("new_entity") is not args.new_entity:
        control_errors.append("控制清单 new_entity 与命令行 --new-entity 不一致")
    close_checks = controls.get("close_checks")
    if not isinstance(close_checks, dict):
        control_errors.append("控制清单 close_checks 缺失")
    else:
        missing_checks = sorted(REQUIRED_CLOSE_CHECKS - set(close_checks))
        if missing_checks:
            control_errors.append("控制清单缺少期末检查: " + ", ".join(missing_checks))
        incomplete_checks = sorted(
            check for check in REQUIRED_CLOSE_CHECKS if close_checks.get(check) is not True
        )
        if incomplete_checks:
            control_errors.append("期末检查尚未完成: " + ", ".join(incomplete_checks))
    if controls.get("source_documents_verified") is not True:
        control_errors.append("原始单据清单尚未核验")
    expected_source_ids = controls.get("source_document_ids")
    if not isinstance(expected_source_ids, list) or any(
        not isinstance(value, str) or not value.strip() for value in expected_source_ids
    ):
        control_errors.append("控制清单 source_document_ids 必须是非空字符串数组")
        expected_source_ids = []
    elif len(expected_source_ids) != len(set(expected_source_ids)):
        control_errors.append("控制清单 source_document_ids 存在重复")
    if controls.get("bookkeeping_approved") is not True:
        control_errors.append("账务数据尚未由负责人批准")
    if not isinstance(controls.get("approved_by"), str) or not controls["approved_by"].strip():
        control_errors.append("控制清单 approved_by 缺失")
    approved_at = controls.get("approved_at")
    try:
        approved_time = datetime.fromisoformat(approved_at) if isinstance(approved_at, str) else None
    except ValueError:
        approved_time = None
    if approved_time is None or approved_time.tzinfo is None:
        control_errors.append("控制清单 approved_at 必须是带时区的 ISO 时间")
    elif period_end:
        if period_end > approved_time.date():
            control_errors.append("账务批准时间不得早于报表截止日")
        if period_end > date.today():
            control_errors.append("报表截止日不得晚于当前日期")
        if approved_time > datetime.now(approved_time.tzinfo):
            control_errors.append("账务批准时间不得晚于当前时间")

    account_rows = read_csv(args.account_map, "account-map", errors)
    accounts: dict[str, dict[str, Any]] = {}
    mapped_profit_fields: set[str] = set()
    for line, row in enumerate(account_rows, start=2):
        row_entity_id = (row.get("entity_id") or "").strip()
        row_standard = (row.get("accounting_standard") or "").strip()
        code = (row.get("account_code") or "").strip()
        name = (row.get("account_name") or "").strip()
        normal = (row.get("normal_balance") or "").strip()
        statement = (row.get("statement") or "").strip()
        report_field = (row.get("report_field") or "").strip()
        multiplier_text = (row.get("report_multiplier") or "").strip()
        if not code or not name or not report_field:
            errors.append(f"account-map 第 {line} 行缺少科目代码、名称或报表字段")
            continue
        if row_entity_id != entity_id:
            errors.append(f"account-map 第 {line} 行主体与控制清单不一致")
        if row_standard != accounting_standard:
            errors.append(f"account-map 第 {line} 行会计准则与控制清单不一致")
        if code in accounts:
            errors.append(f"account-map 科目代码重复: {code}")
            continue
        valid_mapping = True
        if normal not in {"debit", "credit"}:
            errors.append(f"account-map {code} 的 normal_balance 必须是 debit 或 credit")
            valid_mapping = False
        if statement not in {"asset", "liability", "equity", "profit"}:
            errors.append(f"account-map {code} 的 statement 无效")
            valid_mapping = False
        try:
            multiplier = Decimal(multiplier_text)
        except InvalidOperation:
            multiplier = ZERO
        if multiplier not in {Decimal("-1"), Decimal("1")}:
            errors.append(f"account-map {code} 的 report_multiplier 必须是 1 或 -1")
            valid_mapping = False
        if statement == "profit":
            if report_field not in PROFIT_FIELDS:
                errors.append(f"account-map {code} 的利润表字段不受支持: {report_field}")
                valid_mapping = False
            else:
                mapped_profit_fields.add(report_field)
        elif statement in BALANCE_FIELDS and report_field not in BALANCE_FIELDS[statement]:
            errors.append(f"account-map {code} 的{statement}字段不受支持: {report_field}")
            valid_mapping = False
        if not valid_mapping:
            continue
        accounts[code] = {
            "account_name": name,
            "normal_balance": normal,
            "statement": statement,
            "report_field": report_field,
            "report_multiplier": multiplier,
        }
    missing_profit_fields = sorted(set(PROFIT_FIELDS) - mapped_profit_fields)
    if missing_profit_fields:
        errors.append("account-map 缺少利润表字段映射: " + ", ".join(missing_profit_fields))

    opening_rows = read_csv(args.opening_balances, "opening", errors)
    if not opening_rows and not args.new_entity:
        errors.append("非新设企业必须提供期初余额；新设企业请显式使用 --new-entity")
    balances: dict[str, dict[str, Decimal]] = defaultdict(
        lambda: {"opening_debit": ZERO, "opening_credit": ZERO, "period_debit": ZERO, "period_credit": ZERO}
    )
    opening_debit_total = ZERO
    opening_credit_total = ZERO
    seen_opening: set[str] = set()
    for line, row in enumerate(opening_rows, start=2):
        if (row.get("entity_id") or "").strip() != entity_id:
            errors.append(f"opening 第 {line} 行主体与控制清单不一致")
        if (row.get("batch_id") or "").strip() != batch_id:
            errors.append(f"opening 第 {line} 行批次与控制清单不一致")
        code = (row.get("account_code") or "").strip()
        debit = money(row.get("debit_opening"), f"opening 第 {line} 行借方", errors)
        credit = money(row.get("credit_opening"), f"opening 第 {line} 行贷方", errors)
        if code not in accounts:
            errors.append(f"opening 第 {line} 行存在未映射科目: {code or '<空>'}")
            continue
        if code in seen_opening:
            errors.append(f"opening 科目重复: {code}")
        seen_opening.add(code)
        if debit and credit:
            errors.append(f"opening 科目 {code} 不得同时有借贷期初余额")
        if accounts[code]["statement"] == "profit" and (debit or credit):
            errors.append(f"损益科目 {code} 不得带期初余额")
        balances[code]["opening_debit"] += debit
        balances[code]["opening_credit"] += credit
        opening_debit_total += debit
        opening_credit_total += credit
    if opening_debit_total != opening_credit_total:
        errors.append("期初余额借贷不平")

    journal_rows = read_csv(args.journal, "journal", errors)
    voucher_totals: dict[str, dict[str, Any]] = defaultdict(
        lambda: {
            "debit": ZERO,
            "credit": ZERO,
            "dates": set(),
            "entry_types": set(),
            "codes": set(),
        }
    )
    source_documents: set[str] = set()
    source_vouchers: dict[str, set[str]] = defaultdict(set)
    seen_voucher_line_ids: set[str] = set()
    seen_line_fingerprints: set[tuple[str, ...]] = set()
    journal_debit_total = ZERO
    journal_credit_total = ZERO
    profit_movements: dict[str, dict[str, Decimal]] = defaultdict(lambda: {"debit": ZERO, "credit": ZERO})
    closing_rows = 0
    for line, row in enumerate(journal_rows, start=2):
        if (row.get("entity_id") or "").strip() != entity_id:
            errors.append(f"journal 第 {line} 行主体与控制清单不一致")
        if (row.get("batch_id") or "").strip() != batch_id:
            errors.append(f"journal 第 {line} 行批次与控制清单不一致")
        voucher_line_id = (row.get("voucher_line_id") or "").strip()
        voucher_id = (row.get("voucher_id") or "").strip()
        entry_date_text = (row.get("date") or "").strip()
        source_id = (row.get("source_document_id") or "").strip()
        code = (row.get("account_code") or "").strip()
        entry_type = (row.get("entry_type") or "").strip()
        approved = (row.get("approved") or "").strip().lower()
        fingerprint = tuple(
            (row.get(field) or "").strip()
            for field in CSV_FIELDS["journal"]
            if field != "voucher_line_id"
        )
        if fingerprint in seen_line_fingerprints:
            errors.append(f"journal 第 {line} 行与已导入凭证行重复")
        else:
            seen_line_fingerprints.add(fingerprint)
        debit = money(row.get("debit"), f"journal 第 {line} 行借方", errors)
        credit = money(row.get("credit"), f"journal 第 {line} 行贷方", errors)
        entry_date = iso_date(entry_date_text, f"journal 第 {line} 行日期", errors)
        if not voucher_line_id:
            errors.append(f"journal 第 {line} 行缺少 voucher_line_id")
        elif voucher_line_id in seen_voucher_line_ids:
            errors.append(f"journal 凭证行 ID 重复: {voucher_line_id}")
        else:
            seen_voucher_line_ids.add(voucher_line_id)
        if not voucher_id:
            errors.append(f"journal 第 {line} 行缺少 voucher_id")
        if not source_id:
            errors.append(f"journal 第 {line} 行缺少 source_document_id")
        else:
            source_documents.add(source_id)
            if voucher_id:
                source_vouchers[source_id].add(voucher_id)
        if entry_type not in {"normal", "adjusting", "closing"}:
            errors.append(f"journal 第 {line} 行 entry_type 无效")
        if approved != "true":
            errors.append(f"journal 第 {line} 行凭证尚未批准")
        if code not in accounts:
            errors.append(f"journal 第 {line} 行存在未映射科目: {code or '<空>'}")
        if (debit == ZERO and credit == ZERO) or (debit and credit):
            errors.append(f"journal 第 {line} 行必须且只能填写借方或贷方金额")
        if entry_date and period_start and entry_date < period_start:
            errors.append(f"journal 第 {line} 行日期早于期间起始日")
        if entry_date and period_end and entry_date > period_end:
            errors.append(f"journal 第 {line} 行日期晚于期间截止日")
        if not voucher_id or code not in accounts:
            continue
        voucher_totals[voucher_id]["debit"] += debit
        voucher_totals[voucher_id]["credit"] += credit
        voucher_totals[voucher_id]["dates"].add(entry_date_text)
        voucher_totals[voucher_id]["entry_types"].add(entry_type)
        voucher_totals[voucher_id]["codes"].add(code)
        balances[code]["period_debit"] += debit
        balances[code]["period_credit"] += credit
        journal_debit_total += debit
        journal_credit_total += credit
        if accounts[code]["statement"] == "profit" and entry_type != "closing":
            profit_movements[code]["debit"] += debit
            profit_movements[code]["credit"] += credit
        if entry_type == "closing":
            closing_rows += 1
    for voucher_id, totals in voucher_totals.items():
        if totals["debit"] != totals["credit"]:
            errors.append(f"凭证 {voucher_id} 借贷不平")
        if len(totals["dates"]) != 1:
            errors.append(f"凭证 {voucher_id} 存在多个日期")
        if len(totals["entry_types"]) != 1:
            errors.append(f"凭证 {voucher_id} 混用了不同 entry_type")
        if totals["entry_types"] == {"closing"}:
            closing_accounts = [accounts[code] for code in totals["codes"]]
            has_profit_account = any(account["statement"] == "profit" for account in closing_accounts)
            has_current_year_profit = any(
                account["statement"] == "equity"
                and account["report_field"] == "current_year_profit"
                for account in closing_accounts
            )
            has_disallowed_account = any(
                account["statement"] != "profit"
                and not (
                    account["statement"] == "equity"
                    and account["report_field"] == "current_year_profit"
                )
                for account in closing_accounts
            )
            if not has_profit_account or not has_current_year_profit or has_disallowed_account:
                errors.append(f"结转凭证 {voucher_id} 只能在损益科目与本年利润之间结转")
    for source_id, voucher_ids in source_vouchers.items():
        if len(voucher_ids) > 1:
            errors.append(f"原始单据 {source_id} 被分配到多个凭证: {sorted(voucher_ids)}")
    expected_source_set = set(expected_source_ids)
    if source_documents != expected_source_set:
        missing_source_ids = sorted(expected_source_set - source_documents)
        unexpected_source_ids = sorted(source_documents - expected_source_set)
        control_errors.append(
            f"凭证与控制清单原始单据不一致；缺少={missing_source_ids}，多余={unexpected_source_ids}"
        )
    if journal_debit_total != journal_credit_total:
        errors.append("序时账借贷总额不平")
    if not journal_rows:
        if args.confirm_no_activity:
            if controls.get("zero_activity_confirmed") is True:
                warnings.append("期间零凭证已显式确认，仍须归档银行、发票、工资、合同和股东往来核验记录")
            else:
                control_errors.append("控制清单尚未批准零活动确认")
        else:
            errors.append("期间内没有凭证；核验确无活动后才可使用 --confirm-no-activity")
    elif args.confirm_no_activity:
        errors.append("期间存在凭证，不得使用 --confirm-no-activity")

    financials = {field: ZERO for field in PROFIT_FIELDS}
    for code, movements in profit_movements.items():
        account = accounts[code]
        base = (
            movements["debit"] - movements["credit"]
            if account["normal_balance"] == "debit"
            else movements["credit"] - movements["debit"]
        )
        financials[account["report_field"]] += base * account["report_multiplier"]
    total_profit = (
        financials["revenue"]
        - financials["cost"]
        - financials["taxes_and_surcharges"]
        - financials["selling_expense"]
        - financials["administrative_expense"]
        - financials["rd_expense"]
        - financials["finance_expense"]
        + financials["other_income"]
        + financials["investment_income"]
        + financials["net_hedging_income"]
        + financials["fair_value_change"]
        + financials["credit_impairment"]
        + financials["asset_impairment"]
        + financials["asset_disposal_income"]
        + financials["non_operating_income"]
        - financials["non_operating_expense"]
    )
    financials["total_profit"] = total_profit
    ledger_profit_from_nonclosing = sum(
        (movements["credit"] - movements["debit"] for movements in profit_movements.values()), ZERO
    )
    if total_profit != ledger_profit_from_nonclosing:
        errors.append("利润表字段映射与损益科目净发生额不一致")

    statement_groups: dict[str, dict[str, Decimal]] = {
        "asset": defaultdict(lambda: ZERO),
        "liability": defaultdict(lambda: ZERO),
        "equity": defaultdict(lambda: ZERO),
    }
    trial_balance: list[dict[str, Any]] = []
    unclosed_profit = ZERO
    asset_gross_by_field: dict[str, Decimal] = defaultdict(lambda: ZERO)
    asset_contra_by_field: dict[str, Decimal] = defaultdict(lambda: ZERO)
    for code in sorted(accounts):
        values = balances[code]
        account = accounts[code]
        raw_debit = values["opening_debit"] + values["period_debit"]
        raw_credit = values["opening_credit"] + values["period_credit"]
        net = raw_debit - raw_credit
        ending_debit = max(net, ZERO)
        ending_credit = max(-net, ZERO)
        trial_balance.append(
            {
                "account_code": code,
                "account_name": account["account_name"],
                "opening_debit": as_json_amount(values["opening_debit"]),
                "opening_credit": as_json_amount(values["opening_credit"]),
                "period_debit": as_json_amount(values["period_debit"]),
                "period_credit": as_json_amount(values["period_credit"]),
                "ending_debit": as_json_amount(ending_debit),
                "ending_credit": as_json_amount(ending_credit),
            }
        )
        if account["statement"] == "profit":
            unclosed_profit += raw_credit - raw_debit
            continue
        base = net if account["normal_balance"] == "debit" else -net
        if base < ZERO:
            warnings.append(f"科目 {code} 出现与正常余额方向相反的期末余额，请复核重分类")
        if account["statement"] == "asset":
            if account["report_multiplier"] == Decimal("1"):
                asset_gross_by_field[account["report_field"]] += base
            else:
                asset_contra_by_field[account["report_field"]] += base
        statement_groups[account["statement"]][account["report_field"]] += (
            base * account["report_multiplier"]
        )

    for report_field, contra in asset_contra_by_field.items():
        gross = asset_gross_by_field[report_field]
        if contra > gross:
            errors.append(f"资产备抵科目超过对应资产原值: {report_field}")
    for report_field, amount in statement_groups["asset"].items():
        if amount < ZERO:
            errors.append(f"资产负债表资产项目出现负数: {report_field}")

    total_assets = sum(statement_groups["asset"].values(), ZERO)
    total_liabilities = sum(statement_groups["liability"].values(), ZERO)
    equity_before_unclosed_profit = sum(statement_groups["equity"].values(), ZERO)
    liabilities_and_equity = total_liabilities + equity_before_unclosed_profit + unclosed_profit
    balance_difference = total_assets - liabilities_and_equity
    if balance_difference != ZERO:
        errors.append("资产负债表不平，请检查科目映射、期初余额、凭证或损益结转")

    all_errors = errors + control_errors
    result = {
        "errors": all_errors,
        "warnings": warnings,
        "ledger_checks_passed": not errors,
        "control_checks_passed": not control_errors,
        "ready_for_reports": not all_errors,
        "identity": {
            "entity_id": entity_id,
            "batch_id": batch_id,
            "accounting_standard": accounting_standard,
        },
        "period": {"start": args.period_start, "end": args.period_end},
        "source_document_coverage": {
            "journal_rows": len(journal_rows),
            "unique_source_documents": len(source_documents),
            "closing_rows": closing_rows,
        },
        "control_totals": {
            "opening_debit": as_json_amount(opening_debit_total),
            "opening_credit": as_json_amount(opening_credit_total),
            "journal_debit": as_json_amount(journal_debit_total),
            "journal_credit": as_json_amount(journal_credit_total),
            "ledger_profit_from_nonclosing": as_json_amount(ledger_profit_from_nonclosing),
        },
        "trial_balance": trial_balance,
        "financials_ytd": {key: as_json_amount(value) for key, value in financials.items()},
        "balance_sheet": {
            "assets": {key: as_json_amount(value) for key, value in statement_groups["asset"].items()},
            "liabilities": {
                key: as_json_amount(value) for key, value in statement_groups["liability"].items()
            },
            "equity_before_unclosed_profit": {
                key: as_json_amount(value) for key, value in statement_groups["equity"].items()
            },
            "unclosed_profit_accounts": as_json_amount(unclosed_profit),
            "total_assets": as_json_amount(total_assets),
            "total_liabilities": as_json_amount(total_liabilities),
            "total_equity_including_unclosed_profit": as_json_amount(
                equity_before_unclosed_profit + unclosed_profit
            ),
            "liabilities_and_equity": as_json_amount(liabilities_and_equity),
            "difference": as_json_amount(balance_difference),
        },
    }
    json.dump(result, sys.stdout, ensure_ascii=False, indent=2)
    sys.stdout.write("\n")
    return 0 if result["ready_for_reports"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
