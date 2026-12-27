## 变更说明

请简述本次 PR 解决的问题或新增的能力：

- [ ] 功能新增（Feature）
- [ ] 缺陷修复（Bugfix）
- [ ] 模型 / 基准更新（ML / Benchmark）
- [ ] 文档 / 打包脚本完善（Docs / Build）

## 关联 Issue

Closes #

## 自检清单

- [ ] `ruff check farmguard desktop_app.py app.py phone_gateway.py --select E9,F63,F7,F82` 通过
- [ ] `pytest -q` 全量测试通过
- [ ] `python desktop_app.py --check` 自检通过
- [ ] 未提交 `data/` 运行时库、`dist/` 安装包或敏感凭据
