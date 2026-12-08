# 贡献指南（Contributing Guide）

欢迎任何形式的贡献，包括但不限于：Bug 反馈、文档改进、测试用例补充与新功能 PR！

## 提交 Issue 前的建议
- 请先确认是否已按 `README.md` 完成环境变量配置与依赖安装；
- 报告 Bug 时，尽量附上复现步骤、操作系统/Python/Node 版本及关键报错日志（注意脱敏 `.env` 中的密码与 API Key）。

## 本地开发与提交 PR 流程
1. Fork 本仓库并创建特性分支（如 `git checkout -b feat/your-feature`）；
2. 修改代码后，请确保以下两项本地校验均通过：
   ```bash
   # 后端自动化回归测试
   cd backend && pytest -v

   # 前端代码格式化与生产构建
   cd frontend && npm run format && npm run build
   ```
3. 遵循清晰的提交信息规范（如 `feat:`、`fix:`、`docs:`、`test:`），提交 Pull Request 并说明改动背景与验证方式。
