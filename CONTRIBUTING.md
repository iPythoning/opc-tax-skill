# Contributing

感谢改进 OPC Tax Skill。

## 基本要求

1. 政策或表单变更必须引用国家税务总局、财政部、市场监管总局或所在地主管机关的官方来源，并注明查询日期。
2. 不提交真实企业名称、信用代码、身份证号、银行账户、发票、工资、申报回执、Cookie、验证码或密钥。
3. 新增自动化不得绕过人工批准、实名验证或风险升级关卡。
4. 修改校验逻辑时，同时提供正向和阻断场景的复现证据。

## 验证

```bash
python3 -m py_compile scripts/build_financials.py scripts/validate_packet.py

python3 scripts/build_financials.py \
  --controls assets/ledger-controls.example.json \
  --account-map assets/account-map.example.csv \
  --opening-balances assets/opening-balances.example.csv \
  --journal assets/journal-entries.example.csv \
  --period-start 2026-01-01 \
  --period-end 2026-06-30
```

预期示例输出包含：`ready_for_reports=true`、`total_profit=4000.0`、`difference=0.0`。
