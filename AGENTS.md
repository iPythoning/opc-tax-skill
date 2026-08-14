# AGENTS.md

本仓库遵循 `~/AGENTS.md`。开始工作前依次读取 `README.md`、本文件和 `docs/HANDOFF.md`。

## 范围

本项目是中国有限责任公司（自然人独资）的账务与税务合规 Skill。任何改动必须保留：原始凭证可追溯、主体隔离、失败阻断、人工批准、实名提交和回执核验。

## 验证命令

```bash
python3 -m py_compile scripts/build_financials.py scripts/validate_packet.py

set -o pipefail
python3 scripts/build_financials.py \
  --controls assets/ledger-controls.example.json \
  --account-map assets/account-map.example.csv \
  --opening-balances assets/opening-balances.example.csv \
  --journal assets/journal-entries.example.csv \
  --period-start 2026-01-01 \
  --period-end 2026-06-30 \
  | python3 -c 'import json,sys; d=json.load(sys.stdin); assert d["ready_for_reports"] is True; assert d["financials_ytd"]["total_profit"] == 4000.0; assert d["balance_sheet"]["difference"] == 0.0'
```

修改后更新 `docs/HANDOFF.md`，显式暂存相关文件并提交；禁止 `git add -A`。
