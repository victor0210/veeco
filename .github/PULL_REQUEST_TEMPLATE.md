## Summary / 改动说明

-

## Type of Change / 改动类型

- [ ] Bug fix / 缺陷修复
- [ ] New feature or CLI/model preset / 新功能或适配器
- [ ] Pixel Office skin or workflow template / 皮肤或流程模板
- [ ] Documentation or i18n / 文档或多语言
- [ ] Refactor or test improvement / 重构或测试补充

## Verification / 自检与测试结果

- [ ] `python3 -m py_compile app.py mobile.py remote_access.py cf_tunnel.py workbench/*.py`
- [ ] `node --check static/*.js`
- [ ] `node --test tests/weekly_preview.test.cjs`
- [ ] `PYTHONPATH=. python3 -m unittest discover -s tests -v`
- [ ] UI verified across light/dark/mobile if `static/` changed (zero bare `<select>`, strict CSP)

## Privacy & Hygiene Checklist / 脱敏与规范核对

- [ ] No `.runtime/`, API keys, tokens, pairing codes, or private chat logs included
- [ ] No hardcoded personal paths (e.g., `/Users/<name>/...`) or private project names in tests/docs
- [ ] `website/assets/` untouched (website customizations kept inside `website/veeco/`)
