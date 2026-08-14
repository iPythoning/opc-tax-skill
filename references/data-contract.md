# 数据契约

## 企业档案

以 `assets/company-profile.example.json` 为模板。每个主体至少记录：

- `entity_id`：内部稳定编号；
- `legal_name`、`credit_code_last4`：申报前识别主体；
- `province`、`city`：路由地区口径；
- `registration_type`：必须是 `one_person_llc`；
- `vat_taxpayer_type`：`small_scale` 或 `general`；
- `vat_filing_frequency`：以税费种认定为准；
- `cit_collection_method`：本 Skill 只支持 `audit_a`（查账征收 A 类）；
- `accounting_standard`、`accounting_source` 和可选的外部账套标识；`accounting_source` 可为 `internal_ledger`、`software_export` 或 `standard_ledger`；
- `enabled_local_filings`：所在地实际认定的税费。

不得记录密码、Cookie、短信码、人脸、证书私钥或完整身份证号。

## 申报资料包

`assets/filing-packet.example.json` 是季度示例。金额统一使用人民币元，只有 `quarter_history[].assets_*_wan` 使用万元。

### 必需字段

- `entity`：主体和税务属性；
- `period`：年度、季度、开始/结束日期；
- `financials_ytd`：利润表本年累计；
- `quarter_history`：截至本期的各季度季初/季末人数和资产；
- `vat_current_quarter`：仅本季度增值税销售额，用于季度起征点初筛；
- `vat_ytd`：增值税本年累计，用于与账面收入勾稽；
- `vat_detail_verified`：已在当期官方增值税表核对征收率、专票、免税、不动产及其他例外时才可设为 `true`；
- `cit_ytd`：利润总额到实际利润额的本年累计税会调整；
- `payroll_ytd`：账载、实付、银行实发、扣缴端收入；
- `tax_history`：本年已预缴企业所得税；
- `evidence`：报表、台账、回执等来源路径或文档 ID。
- `evidence_verified`：工作流已打开并核验原始文件时才可设为 `true`；只有路径字符串时必须为 `false`。

`period.start` 是本纳税年度实际起始日；年中成立企业可晚于 1 月 1 日。`quarter_history` 从该日期所在季度开始连续提供，不强制新企业补不存在的早期季度。

## 无财务软件账簿

使用 `internal_ledger` 时，数据契约由一份控制清单和三个 CSV 组成：

- `ledger-controls`：主体、数据批次、会计准则、纳税年度起始日、期间截止日、原始单据清单、期末检查和批准记录；
- `account-map`：绑定主体和会计准则的科目代码、名称、余额方向、报表归属、受控报表字段和符号系数；
- `opening-balances`：绑定主体和批次的本纳税年度起始日借贷余额；新设企业可以为空，但实际发生的出资和开办业务必须进入凭证；
- `journal-entries`：主体、批次、全局唯一凭证行 ID、凭证号、日期、原始单据 ID、科目、借贷金额、摘要、凭证类型和批准状态。

所有凭证必须能追溯到控制清单中的原始单据或内部结转计算表。同一原始单据不得被分配到多个凭证，凭证行 ID 不得重复。`approved=true` 只表示会计科目和金额已由负责人复核，不表示批准纳税申报。`build_financials.py` 只做复式记账计算与勾稽，不从发票文字自动猜科目。

### 符号

- 收入、成本、税金和费用通常填正数；
- `investment_income`、`net_hedging_income`、`fair_value_change`、`credit_impairment`、`asset_impairment`、`asset_disposal_income` 按 A200000 规则使用带符号金额，损失为负；
- `total_profit` 可为负，亏损不得改成零。

### 容差

默认会计勾稽容差为 0.01 元。OCR 或导出格式导致的舍入差异应在导入阶段统一精度，不通过扩大容差隐藏差错。

## 校验输出

`validate_packet.py` 输出：

- `errors`：阻断最终申报；
- `warnings`：需要解释或批准；
- `derived`：利润勾稽、季度平均、小微指标是否未超阈值等派生值；
- `ready_for_draft`：仅在结构、勾稽和原始证据校验均通过时为真；仍不表示已获准申报。
