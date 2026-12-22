# 参与贡献（Contributing Guide）

欢迎更多高校同学和开发者一起共建 **XyaFlow 学习工作台**！无论你是想为自己的学校新增适配、修复小雅页面改版，还是改进前端与 AI 答题体验，都非常欢迎提交 Issue 或 Pull Request。

---

## 1. 为你的学校添加适配（约 3 分钟）

客户端将学校域名与 OAuth 白名单抽离至 [assets/schools/](assets/schools/)，无需修改 Python 源码即可接入新高校：

1. 阅读 [assets/schools/README.md](assets/schools/README.md)，按模板新建 `assets/schools/<学校英文简称>.json`。
2. 在本地运行学校配置与核心规则回归：
   ```powershell
   .\.venv\Scripts\python.exe -m unittest tests.test_schools tests.test_models
   ```
3. 提交 Pull Request，说明已验证的学校名称与小雅平台域名（请勿在 PR 中附带真实学号、密码、Cookie 或截图中的个人敏感信息）。

---

## 2. 本地源码运行与测试

```powershell
# 启动桌面端（默认开源免激活模式）
.\.venv\Scripts\python.exe app.py

# 运行核心单元测试与运行环境自检
.\.venv\Scripts\python.exe -m unittest -v tests.test_models
.\.venv\Scripts\python.exe -m unittest -v tests.test_credentials tests.test_licensing tests.test_local_data tests.test_runtime tests.test_deepseek tests.test_account_identity tests.test_account_switch tests.test_quiz_commands tests.test_schools
.\.venv\Scripts\python.exe app.py --self-check
```

---

## 3. 隐私、安全与不可破坏的行为约定

所有 PR 请遵守以下底线：
- **绝不采集敏感信息**：匿名统计仅允许上报随机 `install_id`、版本号、系统类型、学校标识与粗粒度事件计数，且必须在界面提供一键关闭开关与实际载荷预览。
- **严格核验学习完成**：视频与阅读任务必须以平台真实 100% 进度和完成标记为准，离页后再次核验，禁止伪造进度请求。
- **AI 答题绝不自动交卷**：仅填写并回读题目控件，最终交卷始终由用户手动完成。
- **禁止提交个人数据与私钥**：`data/`、`*.dpapi`、`owner/`、`*.private.pem`、`*.db` 等均在 `.gitignore` 中排除。
