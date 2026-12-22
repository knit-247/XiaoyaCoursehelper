# 多校小雅平台适配说明（支持本地配置与社区 PR）

本目录存放高校小雅学习平台的白名单配置模板。出于隐私与中立原则，公开仓库仅保留通用示例模板 `example.json`，不内置特定学校信息。

客户端启动时会自动加载 `assets/schools/*.json` 以及本机资料目录下的 `<data_dir>/schools/*.json`（例如 `%LOCALAPPDATA%\XiaoyaCourseHelper\data\schools\<学校简称>.json`）；当检测到任意真实高校配置时，会自动将其设为默认选项。

## 如何为你的学校添加适配（约 3 分钟）

1. 在浏览器打开你学校的小雅课程页，点击登录跳转至统一认证页。
2. 观察地址栏中的关键参数（示例）：
   `https://infra.ai-augmented.com/app/auth/oauth2/login?client_id=xy_client_xxxx&school=12345&redirect_uri=https%3A%2F%2Fxxx.ai-augmented.com%2Fapi%2Fjw-starcmooc%2Fuser%2FauthorCallback...`
3. 按下方模板创建 `<学校英文简称>.json`：
   - **仅本机自用**：直接放到本机资料目录 `<data_dir>/schools/<学校简称>.json`（重启即可在「账号与登录」生效，不进入 Git）；
   - **打包分发注入**：运行 `build_release.py --client-only --school-file path/to/<学校简称>.json ...` 在构建期注入；
   - **共享给社区**：放到本目录后提交 Pull Request。

```json
{
  "schema": 1,
  "id": "example_u",
  "name": "示例大学",
  "short_name": "示例大学",
  "learning_host": "example.ai-augmented.com",
  "auth_host": "infra.ai-augmented.com",
  "entry_path": "/app/jx-web/mycourse",
  "login_path": "/app/auth/oauth2/login",
  "callback_path": "/api/jw-starcmooc/user/authorCallback",
  "oauth_client_id": "xy_client_example",
  "oauth_school_id": "12345",
  "verified": false,
  "contributor": "你的 GitHub 用户名"
}
```

4. 本地运行 `python -m unittest tests.test_schools tests.test_models` 验证格式无误即可。

> 安全约定：客户端仅在白名单内精确匹配的 HTTPS `auth_host`、`learning_host`、`oauth_client_id` 与 `oauth_school_id` 登录页执行自动填表，绝不会把密码填入第三方钓鱼页面。
