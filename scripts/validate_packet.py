#!/usr/bin/env python3
"""Validate a quarterly one-person LLC filing packet without external services."""

from __future__ import annotations

import json
import math
import re
import sys
from datetime import date
from pathlib import Path
from typing import Any


TOLERANCE = 0.01
FINANCIAL_FIELDS = (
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
    "total_profit",
)


def add_error(result: dict[str, Any], message: str) -> None:
    result["errors"].append(message)


def add_warning(result: dict[str, Any], message: str) -> None:
    result["warnings"].append(message)


def require_mapping(parent: dict[str, Any], key: str, result: dict[str, Any]) -> dict[str, Any]:
    value = parent.get(key)
    if not isinstance(value, dict):
        add_error(result, f"{key} 必须是对象")
        return {}
    return value


def number(value: Any, path: str, result: dict[str, Any], *, nonnegative: bool = False) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        add_error(result, f"{path} 必须是数字")
        return 0.0
    value = float(value)
    if not math.isfinite(value):
        add_error(result, f"{path} 必须是有限数字")
        return 0.0
    if nonnegative and value < 0:
        add_error(result, f"{path} 不得为负数")
    return value


def nonnegative_integer(value: Any, path: str, result: dict[str, Any]) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        add_error(result, f"{path} 必须是非负整数")
        return 0
    if value < 0:
        add_error(result, f"{path} 不得为负数")
    return value


def validate_financials(packet: dict[str, Any], result: dict[str, Any]) -> None:
    financials = require_mapping(packet, "financials_ytd", result)
    values: dict[str, float] = {}
    for field in FINANCIAL_FIELDS:
        if field not in financials:
            add_error(result, f"financials_ytd.{field} 缺失")
        values[field] = number(financials.get(field), f"financials_ytd.{field}", result)

    operating_profit = (
        values["revenue"]
        - values["cost"]
        - values["taxes_and_surcharges"]
        - values["selling_expense"]
        - values["administrative_expense"]
        - values["rd_expense"]
        - values["finance_expense"]
        + values["other_income"]
        + values["investment_income"]
        + values["net_hedging_income"]
        + values["fair_value_change"]
        + values["credit_impairment"]
        + values["asset_impairment"]
        + values["asset_disposal_income"]
    )
    computed_total_profit = (
        operating_profit
        + values["non_operating_income"]
        - values["non_operating_expense"]
    )
    raw_difference = values["total_profit"] - computed_total_profit
    difference = round(raw_difference, 2)
    result["derived"]["operating_profit"] = round(operating_profit, 2)
    result["derived"]["computed_total_profit"] = round(computed_total_profit, 2)
    result["derived"]["reported_profit_difference"] = difference
    if abs(raw_difference) > TOLERANCE:
        add_error(result, f"利润表勾稽不平，申报利润总额与计算值相差 {difference:.2f} 元")


def validate_entity(packet: dict[str, Any], result: dict[str, Any]) -> None:
    entity = require_mapping(packet, "entity", result)
    if entity.get("registration_type") != "one_person_llc":
        add_error(result, "主体不是 one_person_llc，禁止套用本 Skill")
    if entity.get("cit_collection_method") != "audit_a":
        add_error(result, "本 Skill 仅支持企业所得税查账征收 A 类")
    if entity.get("vat_taxpayer_type") not in {"small_scale", "general"}:
        add_error(result, "vat_taxpayer_type 必须是 small_scale 或 general")
    if not isinstance(entity.get("restricted_or_prohibited_industry"), bool):
        add_error(result, "entity.restricted_or_prohibited_industry 必须明确为 true 或 false")
    for field in ("entity_id", "legal_name", "province", "city"):
        if not isinstance(entity.get(field), str) or not entity[field].strip():
            add_error(result, f"entity.{field} 缺失")
    last4 = entity.get("credit_code_last4")
    if not isinstance(last4, str) or re.fullmatch(r"[0-9A-Z]{4}", last4.upper()) is None:
        add_error(result, "entity.credit_code_last4 必须是统一社会信用代码末四位")


def validate_period(packet: dict[str, Any], result: dict[str, Any]) -> int:
    period = require_mapping(packet, "period", result)
    quarter = period.get("quarter")
    if isinstance(quarter, bool) or not isinstance(quarter, int) or quarter not in {1, 2, 3, 4}:
        add_error(result, "period.quarter 必须是 1–4")
        return 0
    year = period.get("year")
    if isinstance(year, bool) or not isinstance(year, int) or not 2008 <= year <= 2100:
        add_error(result, "period.year 必须是 2008–2100 的整数")
        return int(quarter)
    try:
        start = date.fromisoformat(period.get("start"))
        end = date.fromisoformat(period.get("end"))
    except (TypeError, ValueError):
        add_error(result, "period.start 和 period.end 必须是有效的 YYYY-MM-DD 日期")
        return int(quarter)
    quarter_ends = {1: (3, 31), 2: (6, 30), 3: (9, 30), 4: (12, 31)}
    end_month, end_day = quarter_ends[quarter]
    if end != date(year, end_month, end_day):
        add_error(result, f"period.end 必须是第 {quarter} 季度末 {year:04d}-{end_month:02d}-{end_day:02d}")
    if start.year != year or start > end:
        add_error(result, "period.start 必须在申报年度内且不晚于 period.end")
    return int(quarter)


def validate_quarter_history(packet: dict[str, Any], current_quarter: int, result: dict[str, Any]) -> None:
    history = packet.get("quarter_history")
    if not isinstance(history, list) or not history:
        add_error(result, "quarter_history 必须包含截至本期的季度记录")
        return

    averages: list[tuple[float, float]] = []
    seen: set[int] = set()
    for index, row in enumerate(history):
        path = f"quarter_history[{index}]"
        if not isinstance(row, dict):
            add_error(result, f"{path} 必须是对象")
            continue
        quarter = row.get("quarter")
        if quarter not in {1, 2, 3, 4} or quarter in seen:
            add_error(result, f"{path}.quarter 无效或重复")
            continue
        seen.add(int(quarter))
        head_begin = nonnegative_integer(row.get("headcount_begin"), f"{path}.headcount_begin", result)
        head_end = nonnegative_integer(row.get("headcount_end"), f"{path}.headcount_end", result)
        assets_begin = number(row.get("assets_begin_wan"), f"{path}.assets_begin_wan", result, nonnegative=True)
        assets_end = number(row.get("assets_end_wan"), f"{path}.assets_end_wan", result, nonnegative=True)
        averages.append(((head_begin + head_end) / 2, (assets_begin + assets_end) / 2))

    period = packet.get("period")
    start_quarter = 1
    if isinstance(period, dict):
        try:
            start_month = date.fromisoformat(period.get("start")).month
            start_quarter = (start_month - 1) // 3 + 1
        except (TypeError, ValueError):
            pass
    expected = set(range(start_quarter, current_quarter + 1)) if current_quarter else set()
    if seen != expected:
        add_error(result, f"quarter_history 应完整包含季度 {sorted(expected)}，当前为 {sorted(seen)}")
    if averages:
        average_headcount = sum(item[0] for item in averages) / len(averages)
        average_assets_wan = sum(item[1] for item in averages) / len(averages)
        result["derived"]["average_headcount_ytd"] = round(average_headcount, 2)
        result["derived"]["average_assets_wan_ytd"] = round(average_assets_wan, 2)


def validate_payroll(packet: dict[str, Any], result: dict[str, Any]) -> None:
    payroll = require_mapping(packet, "payroll_ytd", result)
    fields = ("booked", "actually_paid", "bank_disbursed", "withholding_client_income")
    values = {field: number(payroll.get(field), f"payroll_ytd.{field}", result, nonnegative=True) for field in fields}
    baseline = values["actually_paid"]
    for field in ("bank_disbursed", "withholding_client_income"):
        raw_difference = values[field] - baseline
        difference = round(raw_difference, 2)
        if abs(raw_difference) > TOLERANCE:
            add_error(result, f"工资 {field} 与 actually_paid 相差 {difference:.2f} 元，需先完成差异调节")
    if values["booked"] + TOLERANCE < values["actually_paid"]:
        add_warning(result, "工资实付大于账载金额，需核对跨期或漏记账")


def validate_vat(packet: dict[str, Any], result: dict[str, Any]) -> None:
    current = require_mapping(packet, "vat_current_quarter", result)
    current_invoice = number(current.get("invoice_sales_ex_tax"), "vat_current_quarter.invoice_sales_ex_tax", result, nonnegative=True)
    current_uninvoiced = number(current.get("uninvoiced_sales_ex_tax"), "vat_current_quarter.uninvoiced_sales_ex_tax", result, nonnegative=True)
    current_declared = number(current.get("declared_sales_ex_tax"), "vat_current_quarter.declared_sales_ex_tax", result, nonnegative=True)
    reduced_sales = number(current.get("reduced_1pct_sales_ex_tax"), "vat_current_quarter.reduced_1pct_sales_ex_tax", result, nonnegative=True)
    other_rate_sales = number(current.get("standard_or_other_rate_sales_ex_tax"), "vat_current_quarter.standard_or_other_rate_sales_ex_tax", result, nonnegative=True)
    exempt_sales = number(current.get("exempt_sales_ex_tax"), "vat_current_quarter.exempt_sales_ex_tax", result, nonnegative=True)
    real_estate_sales = number(current.get("real_estate_or_land_sales_ex_tax"), "vat_current_quarter.real_estate_or_land_sales_ex_tax", result, nonnegative=True)
    special_invoice_sales = number(current.get("special_invoice_sales_ex_tax"), "vat_current_quarter.special_invoice_sales_ex_tax", result, nonnegative=True)
    current_raw_difference = current_declared - current_invoice - current_uninvoiced
    current_difference = round(current_raw_difference, 2)
    result["derived"]["vat_current_quarter_reconciliation_difference"] = current_difference
    if abs(current_raw_difference) > TOLERANCE:
        add_error(result, f"本季度增值税销售额与发票加未开票收入相差 {current_difference:.2f} 元")
    category_raw_difference = current_declared - reduced_sales - other_rate_sales - exempt_sales - real_estate_sales
    category_difference = round(category_raw_difference, 2)
    result["derived"]["vat_current_quarter_category_difference"] = category_difference
    if abs(category_raw_difference) > TOLERANCE:
        add_error(result, f"本季度增值税销售额与征免税分类相差 {category_difference:.2f} 元")
    if special_invoice_sales - current_declared > TOLERANCE:
        add_error(result, "增值税专票销售额不得大于本季度申报销售额")

    vat = require_mapping(packet, "vat_ytd", result)
    invoice_sales = number(vat.get("invoice_sales_ex_tax"), "vat_ytd.invoice_sales_ex_tax", result, nonnegative=True)
    uninvoiced_sales = number(vat.get("uninvoiced_sales_ex_tax"), "vat_ytd.uninvoiced_sales_ex_tax", result, nonnegative=True)
    declared_sales = number(vat.get("declared_sales_ex_tax"), "vat_ytd.declared_sales_ex_tax", result, nonnegative=True)
    ytd_raw_difference = declared_sales - invoice_sales - uninvoiced_sales
    ytd_difference = round(ytd_raw_difference, 2)
    result["derived"]["vat_ytd_reconciliation_difference"] = ytd_difference
    if abs(ytd_raw_difference) > TOLERANCE:
        add_error(result, f"本年累计增值税销售额与发票加未开票收入相差 {ytd_difference:.2f} 元")
    financials = packet.get("financials_ytd")
    revenue = financials.get("revenue") if isinstance(financials, dict) else None
    if isinstance(revenue, (int, float)) and not isinstance(revenue, bool):
        book_raw_difference = declared_sales - float(revenue)
        book_difference = round(book_raw_difference, 2)
        result["derived"]["vat_to_book_revenue_difference"] = book_difference
        if abs(book_raw_difference) > TOLERANCE:
            explanation = packet.get("vat_book_difference_explanation")
            if not isinstance(explanation, str) or not explanation.strip():
                add_error(result, f"增值税申报销售额与账面营业收入相差 {book_difference:.2f} 元，缺少税会差异说明")
            else:
                add_warning(result, f"增值税与账面收入相差 {book_difference:.2f} 元，已有说明，仍需负责人复核")
    entity = packet.get("entity")
    if isinstance(entity, dict) and entity.get("vat_taxpayer_type") == "small_scale":
        result["derived"]["small_scale_quarter_sales_at_or_below_300k"] = current_declared <= 300_000
        add_warning(result, "季度销售额阈值仅作初筛；不动产、放弃免税、专票和其他例外仍须按当前政策判断")
    verified = packet.get("vat_detail_verified")
    if not isinstance(verified, bool):
        add_error(result, "vat_detail_verified 必须明确为 true 或 false")
    elif not verified:
        add_error(result, "增值税征收率、专票、免税和例外尚未在官方表单核验")


def validate_cit(packet: dict[str, Any], result: dict[str, Any]) -> None:
    cit = require_mapping(packet, "cit_ytd", result)
    fields = (
        "specific_business_taxable_income",
        "non_taxable_income",
        "accelerated_depreciation_reduction",
        "tax_exempt_income_and_extra_deduction",
        "income_reduction",
        "prior_year_loss_used",
    )
    values = {field: number(cit.get(field), f"cit_ytd.{field}", result, nonnegative=True) for field in fields}
    actual_profit = number(cit.get("actual_profit"), "cit_ytd.actual_profit", result)
    taxable_income = number(cit.get("taxable_income_for_small_profit_test"), "cit_ytd.taxable_income_for_small_profit_test", result)
    result["derived"]["taxable_income_for_small_profit_test"] = round(taxable_income, 2)
    financials = packet.get("financials_ytd")
    total_profit = financials.get("total_profit") if isinstance(financials, dict) else None
    if isinstance(total_profit, (int, float)) and not isinstance(total_profit, bool):
        computed = (
            float(total_profit)
            + values["specific_business_taxable_income"]
            - values["non_taxable_income"]
            - values["accelerated_depreciation_reduction"]
            - values["tax_exempt_income_and_extra_deduction"]
            - values["income_reduction"]
            - values["prior_year_loss_used"]
        )
        raw_difference = actual_profit - computed
        difference = round(raw_difference, 2)
        result["derived"]["cit_computed_actual_profit"] = round(computed, 2)
        result["derived"]["cit_actual_profit_difference"] = difference
        if abs(raw_difference) > TOLERANCE:
            add_error(result, f"企业所得税实际利润额勾稽不平，相差 {difference:.2f} 元")


def validate_tax_history(packet: dict[str, Any], result: dict[str, Any]) -> None:
    history = require_mapping(packet, "tax_history", result)
    number(history.get("cit_prepaid_ytd"), "tax_history.cit_prepaid_ytd", result, nonnegative=True)


def validate_evidence(packet: dict[str, Any], result: dict[str, Any]) -> None:
    evidence = require_mapping(packet, "evidence", result)
    required = ("balance_sheet", "income_statement", "trial_balance", "payroll_register", "bank_statement", "invoice_register")
    for field in required:
        if not isinstance(evidence.get(field), str) or not evidence[field].strip():
            add_error(result, f"evidence.{field} 缺失")
    verified = packet.get("evidence_verified")
    if not isinstance(verified, bool):
        add_error(result, "evidence_verified 必须明确为 true 或 false")
    elif not verified:
        add_error(result, "原始证据尚未打开核验，禁止生成正式申报草稿")


def determine_small_profit_eligibility(packet: dict[str, Any], result: dict[str, Any]) -> None:
    entity = packet.get("entity")
    cit = packet.get("cit_ytd")
    if not isinstance(entity, dict) or not isinstance(cit, dict):
        return
    taxable_income = cit.get("taxable_income_for_small_profit_test")
    average_headcount = result["derived"].get("average_headcount_ytd")
    average_assets = result["derived"].get("average_assets_wan_ytd")
    if not isinstance(taxable_income, (int, float)) or isinstance(taxable_income, bool):
        return
    if average_headcount is None or average_assets is None:
        return
    eligible = (
        entity.get("restricted_or_prohibited_industry") is False
        and float(taxable_income) <= 3_000_000
        and average_headcount <= 300
        and average_assets <= 5_000
    )
    result["derived"]["small_low_profit_thresholds_not_exceeded"] = eligible
    add_warning(result, "小型微利指标仅完成初筛，不代表取得资格；应以应纳税所得额、行业和电子税务局实时判断为准")


def validate(packet: dict[str, Any]) -> dict[str, Any]:
    result: dict[str, Any] = {"errors": [], "warnings": [], "derived": {}, "ready_for_draft": False}
    validate_entity(packet, result)
    current_quarter = validate_period(packet, result)
    validate_financials(packet, result)
    validate_quarter_history(packet, current_quarter, result)
    validate_payroll(packet, result)
    validate_vat(packet, result)
    validate_cit(packet, result)
    validate_tax_history(packet, result)
    validate_evidence(packet, result)
    determine_small_profit_eligibility(packet, result)
    result["ready_for_draft"] = not result["errors"]
    return result


def main() -> int:
    if len(sys.argv) != 2:
        print("用法: python3 scripts/validate_packet.py <filing-packet.json>", file=sys.stderr)
        return 2
    path = Path(sys.argv[1])
    try:
        packet = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        print(json.dumps({"errors": [f"无法读取资料包: {exc}"]}, ensure_ascii=False, indent=2))
        return 1
    if not isinstance(packet, dict):
        print(json.dumps({"errors": ["资料包根节点必须是对象"]}, ensure_ascii=False, indent=2))
        return 1
    result = validate(packet)
    print(json.dumps(result, ensure_ascii=False, indent=2, sort_keys=True))
    return 0 if result["ready_for_draft"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
