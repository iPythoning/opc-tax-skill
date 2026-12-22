# OPC Tax Skill

面向中国有限责任公司（自然人独资/单一自然人股东）的账务、税务与年度合规 Skill。

它不依赖柠檬云、金蝶、用友或其他指定财务软件。企业可以提交任意账务系统的正式导出；没有财务软件时，也可以从期初余额、发票、银行流水、工资社保、合同和股东往来资料建立可追溯的轻量复式账簿。

> 重要：有限责任公司（自然人独资）是法人企业，通常涉及企业所得税；它不是“个人独资企业”。主体类型不符时，请勿套用本 Skill。

## 能做什么

- 催收并结构化月度、季度和年度资料；
- 生成凭证、序时账、科目余额表及财务报表数据；
- 校验工资、银行、发票、账簿和历史申报数据；
- 生成工资薪金个税、增值税及附加、企业所得税、印花税和年度事项的申报草稿；
- 输出风险报告、申报批准单、归档目录和审计线索；
- 对重复凭证、跨主体数据、缺期初余额、错误结转、非完整累计期间和未来期间等情况进行阻断。

## 安全边界

- 不保存密码、短信码、人脸、证书私钥、Cookie 或完整身份证号；
- 不自动猜测不明确的会计科目，不用无依据的 `0` 或 `0.01` 补数；
- `ready_for_reports=true` 仅表示账簿和控制清单通过，不代表批准纳税申报；
- 最终申报、缴款、退税、更正或作废必须由老板当次确认，并在其控制的实名环境中完成；
- 复杂或异常事项应交由主管税务机关、执业税务师或会计师复核。

## 快速开始

阅读 [SKILL.md](SKILL.md)，再根据是否已有账簿选择数据入口。无财务软件时，复制以下模板：

- `assets/ledger-controls.example.json`
- `assets/account-map.example.csv`
- `assets/opening-balances.example.csv`
- `assets/journal-entries.example.csv`

运行账簿与报表校验：

```bash
python3 scripts/build_financials.py \
  --controls assets/ledger-controls.example.json \
  --account-map assets/account-map.example.csv \
  --opening-balances assets/opening-balances.example.csv \
  --journal assets/journal-entries.example.csv \
  --period-start 2026-01-01 \
  --period-end 2026-06-30
```

生成申报资料包后运行：

```bash
python3 scripts/validate_packet.py path/to/filing-packet.json
```

完整说明见：

- [无财务软件记账流程](references/bookkeeping-without-software.md)
- [申报工作流](references/workflow.md)
- [数据契约](references/data-contract.md)
- [官方规则与每期核验入口](references/official-rules.md)

## 运行环境

- Python 3.10+
- 仅使用 Python 标准库
- 真实资料应存放在企业批准的加密空间，不要提交到 Git 仓库

## 免责声明

本项目提供合规工作流、数据校验和申报协作工具，不构成法律、税务或会计鉴证意见。税收政策、征期、申报表和地区口径可能变化，每个申报期都应通过国家税务总局、所在地税务局和电子税务局实时核验。

## License

MIT with an additional No-Claude restriction. See [LICENSE](LICENSE). Versions published before this change remain available under the MIT License.
