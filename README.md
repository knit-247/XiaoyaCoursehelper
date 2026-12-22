<div align="center">
  <img src="assets/app.svg" alt="XyaFlow 学习工作台 Logo" width="88" height="88" />
  <h1>XyaFlow 学习工作台</h1>
  <p><strong>面向小雅学习平台的第三方开源 Windows 原生 WebView2 桌面学习工作台与下载官网源码</strong></p>

  <p>
    <a href="CHANGELOG.md"><img src="https://img.shields.io/badge/version-v0.9.1-2563EB.svg" alt="Version v0.9.1" /></a>
    <a href="#环境要求"><img src="https://img.shields.io/badge/platform-Windows%2010%2F11%20x64-0F172A.svg" alt="Windows 10/11 x64" /></a>
    <a href="#开发者从源码运行与构建"><img src="https://img.shields.io/badge/UI-Edge%20WebView2-0284C7.svg" alt="Edge WebView2" /></a>
    <a href="LICENSE"><img src="https://img.shields.io/badge/License-MIT-059669.svg" alt="MIT License" /></a>
  </p>

  <p>
    <a href="https://xiaoya.xyaflow.top/">官网下载</a> ·
    <a href="https://github.com/knit-247/XiaoyaCoursehelper/releases">GitHub Releases</a> ·
    <a href="#实机演示">实机演示</a> ·
    <a href="#多校平台适配与共建">多校适配</a> ·
    <a href="#隐私与数据流边界">隐私边界</a> ·
    <a href="#普通用户快速开始">安装使用</a> ·
    <a href="#开发者从源码运行与构建">源码构建</a> ·
    <a href="android/README.md">Android 伴侣</a>
  </p>
</div>

---

> **免责声明**：本项目基于 [MIT License](LICENSE) 开源，默认免激活免费使用，仅供个人学习效率辅助、现代桌面应用开发与浏览器自动化工程交流使用，非任何高校或小雅官方应用。请遵守所在学校与学习平台的使用规范；内置 AI 答题仅作辅助参考，**绝不自动交卷**，最终提交始终由用户人工核对完成。

---

## 多校平台适配与共建

本工作台采用白名单多校 JSON 配置体系，公开源码默认仅内置通用示例模板（`assets/schools/example.json`），不绑定特定高校。任何使用标准小雅平台（`*.ai-augmented.com`）的高校均可通过约 15 行 JSON 配置文件快速接入，无需修改 Python 源码：

- **本机独立配置**：将 `<学校简称>.json` 放入本机资料目录 `%LOCALAPPDATA%\XiaoyaCourseHelper\data\schools\`，重启即自动生效；
- **打包期按需注入**：构建客户端时传入 `--school-file path/to/<学校简称>.json`；
- **社区共建适配**：详见 **[CONTRIBUTING.md](CONTRIBUTING.md)** 与 **[assets/schools/README.md](assets/schools/README.md)**，也可以提交 [新高校适配 Issue](https://github.com/knit-247/XiaoyaCoursehelper/issues/new?template=school_request.yml)。

---

## 实机演示

> 以下动图与截图均使用本地合成课程与模拟题卷数据，直接驱动本项目真实 WebView2 前端录制，不含任何真实学生账号或课表隐私。

### 1. 学习队列、4× 倍速推进、离页复查归档与深浅主题切换
- 自动区分“自主观看”（视频 / PPT / PDF / 笔记等）与需手动处理的作业/讨论；支持任务级进度条、4× 倍速与短片尾/回传停滞自动降速保护。
- 必须同时满足 **平台 100% 进度 + 连续捕获资源页完成标记 + 离页重读待办复查** 才归档至「已完成」；一键切换「浅瓷白 / 曜石深色」高分屏外观。

<div align="center">
  <img src="docs/media/demo-queue-and-theme.gif" alt="学习队列 4x 播放、离页复查归档与深浅主题切换演示" width="900" />
</div>

### 2. AI 答题左右分栏工作台与逐题回读（绝不自动交卷）
- 自动同步平台“仅显示可完成任务”范围内的测验与作业；进入答题工作台后左侧卡片导航 + 右侧宽幅审阅完整题干、选项高亮与 AI 建议结论。
- 支持 **单选、多选、判断、多空填空**，批量 JSON 快速生成并逐题回读控件状态；图片、上传、简答等不支持题型及不确定项留待人工处理，**底部常驻人工交卷红线提示**。

<div align="center">
  <img src="docs/media/demo-ai-quiz.gif" alt="AI 答题左右分栏审阅与 DeepSeek 建议回填回读演示" width="900" />
</div>

### 3. 本地隐私透明说明、反馈与可关闭匿名统计
- 随时查看三项安全边界承诺、软件内「反馈与社区」脱敏反馈弹窗（支持查看实际发送的统计 JSON、一键关闭匿名统计或重置随机安装 ID）与静态 HTTPS 版本更新详情。

<div align="center">
  <img src="docs/media/demo-security-and-license.gif" alt="安全隐私透明说明、反馈与可关闭匿名统计及检查更新弹窗演示" width="900" />
</div>

### 浅瓷白 / 曜石深色双主题高清预览

| 浅瓷白工作台（默认） | 曜石深色工作台（护眼夜间） |
| :---: | :---: |
| <img src="docs/media/preview-queue-light.png" alt="浅瓷白界面预览" width="440" /> | <img src="docs/media/preview-queue-dark.png" alt="曜石深色界面预览" width="440" /> |

---

## 隐私与数据流边界

所有敏感凭据与浏览器会话**严格留在本机**，前端 WebView2 仅通过本机 `127.0.0.1` 随机端口 + 单次随机 `X-Xiaoya-Token` + 严格 CSP 与后端通信：

```mermaid
flowchart LR
    subgraph Local["用户本机 Windows 电脑（所有敏感数据不出本机）"]
        UI["WebView2 现代桌面前端\n127.0.0.1 随机端口 + Token"]
        DPAPI["Windows DPAPI 加密存储\n账号密码 / DeepSeek 密钥 / 本地断点"]
        Edge["专用独立 Edge 浏览器\nPlaywright 驱动 · 验证码人工完成"]
        UI <--> DPAPI
        UI <--> Edge
    end

    Edge <-->|"直连学习进度、待办与题卷"| Platform["学校学习平台"]
    UI -.->|"仅发题干/选项/空位（不含账号与 Cookie）"| DeepSeek["官方 DeepSeek API"]
    UI -.->|"仅 GET 静态 version.json"| Portal["官网更新清单（HTTPS）"]
    UI -.->|"随机 install_id 与聚合计数（可关闭）"| Telemetry["匿名统计与脱敏反馈（可选）"]
```

- **绝不上传**：学号、密码、登录 Cookie、认证 Token、课程队列、题卷记录、DeepSeek 密钥与硬件机器码均仅保存在本机 `data/`，不上传服务器，不进入日志或安装包。
- **开源可审计**：本公开仓库包含桌面端全部源码、多校适配配置（`assets/schools/`）、下载官网静态页（`site/`）、Inno Setup 安装脚本（`installer/`）、协作模板（`.github/`）、自动化测试与 Android 伴侣模块（`android/`）。作者个人部署的轻量运营/可选授权后台与签发私钥保留在私有环境，不随公开源码分发。

---

## 核心特性与防坑机制

| 模块 | 能力与安全设计 |
| :--- | :--- |
| **原生 WebView2 桌面端** | `pywebview` 高分屏 DPI 感知窗口（保留 `--ui tk` 兼容回退），浅色/曜石深色切换，顶部账号脱敏展示，底部可展开脱敏运行日志。 |
| **登录与单账号稳定** | DPAPI 加密保存账号密码；遇字母验证码自动预填并切到专用 Edge 等用户人工提交；通过稳定身份标识核验账号，异常误报支持先备份再重新核验，换号自动备份旧队列与浏览器目录。 |
| **严格平台完成核验** | 视频必须同时具备平台 100% 进度、资源页完成标记与离页待办复查；短片尾/回传停滞自动降速并有限补播（最多 2 次）；连续阅读材料在原页核实完成后再离页，不把本机计时当作完成。 |
| **DeepSeek 辅助答题** | 默认 `deepseek-flash`（关闭思考模式、每批 12 题、并发 2），支持同题面版本缓存复用；写入前核对题型/选项/空位，填写后逐题回读；**不自动交卷**。 |
| **标准安装与开源免激活** | Inno Setup 6 免管理员安装，覆盖升级自动保留 `%LOCALAPPDATA%\XiaoyaCourseHelper\data`；默认 `open` 模式免激活直入工作台，内置可一键关闭的透明匿名统计、脱敏反馈与多校 JSON 适配体系。 |

---

## 普通用户快速开始

### 环境要求
- Windows 10 / 11 64 位
- 已安装 **Microsoft Edge**（系统自带即可）

### 安装与首次使用
1. 从下载页 [xiaoya.xyaflow.top](https://xiaoya.xyaflow.top/) 或 [GitHub Releases](https://github.com/knit-247/XiaoyaCoursehelper/releases) 获取标准安装程序，用 PowerShell 核对 `SHA-256` 一致后双击安装（免管理员权限，自动创建桌面快捷方式；亦支持绿色 ZIP 与启动脚本）。
2. **选择本机资料目录**：首次使用点击「全新开始」（资料保存在 `%LOCALAPPDATA%\XiaoyaCourseHelper\data`，后续覆盖升级自动保留）；旧版绿色包用户可点「沿用旧版资料」无缝继承原有设置、加密账号与学习断点。
3. **免激活直入工作台**：开源默认版无需输入卡密，打开后直接进入主工作台。
4. **选择学校并一键登录同步**：在「账号与登录」确认所在高校并本机加密保存账号密码；若平台弹出字母验证码，在专用 Edge 中手动填入验证码并点击登录，程序会自动接续读取「自主观看」队列与「AI 答题」测验列表。
5. **建议先试播 10 秒**：选中第一项点击「10 秒试播第一项」确认运行正常（到时暂停、不记完成），再开始批量学习。

### 账号切换与备份
- **仅改密码**：在「账号与登录」中填入新密码并点「保存」。
- **更换同学账号**：停止当前任务后点击「切换账号并登录」，程序会自动将旧队列（含已完成）、加密登录资料、专用浏览器目录与 `quizzes` 题卷备份至 `data/instance-N/account-backups/日期-编号/`，并以干净会话登录新账号。
- **同账号误报修复**：确认专用浏览器确为原账号后，点击「重新核验绑定」可先备份再核对稳定身份，保留原队列与断点。

### DeepSeek AI 答题说明
- 进入「AI 答题」可直接读取测验列表与正式答题页题卷；首次生成建议时按引导配置本机 DeepSeek API 密钥。
- 填写完成后请留在原答题页核对平台保存状态，再由本人手动交卷。更多细节见 [docs/DeepSeek答题与单账号稳定说明.md](docs/DeepSeek答题与单账号稳定说明.md)。

---

## 开发者从源码运行与构建

### 1. 准备 Python 环境（建议 Python 3.12+）
```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
```

### 2. 运行桌面客户端与自检
```powershell
# 运行环境、DPAPI、公钥与 WebView2 资源自检
.\.venv\Scripts\python.exe app.py --self-check

# 启动默认 WebView2 现代桌面端
.\.venv\Scripts\python.exe app.py

# 启动 Tkinter 兼容回退界面
.\.venv\Scripts\python.exe app.py --ui tk
```

### 3. 运行自动化测试
所有自动化测试均采用本地临时目录、合成页面与本地模拟 HTTP 服务，不访问真实学生账号或付费 API（因 `compatibility/xiaoya_improvements.py` 会在导入前端/入口模块时对基础模型打补丁，建议分两进程运行）：
```powershell
# 核心业务、加密、多校、遥测与答题逻辑单测
.\.venv\Scripts\python.exe -m unittest -v tests.test_models
.\.venv\Scripts\python.exe -m unittest -v tests.test_credentials tests.test_licensing tests.test_local_data tests.test_runtime tests.test_deepseek tests.test_account_identity tests.test_account_switch tests.test_quiz_commands tests.test_schools

# WebView2 前端、更新检查、打包辅助与官网渲染测试
.\.venv\Scripts\python.exe -m unittest -v tests.test_desktop_web tests.test_workspace_ui
```

### 4. 配置公网地址、重录演示素材与打包安装程序
公网更新与在线授权地址模板见 [assets/distribution.example.json](assets/distribution.example.json)。安装构建依赖与 Inno Setup 6 后可执行：
```powershell
.\.venv\Scripts\python.exe -m pip install -r requirements-build.txt

# 正式公网打包（自动注入公网 HTTPS 地址并生成 Setup.exe、SHA-256 与 version.json）
.\.venv\Scripts\python.exe build_release.py --client-only --domain your-domain.example.com

# 或构建纯离线客户端包
.\.venv\Scripts\python.exe build_release.py --client-only --allow-offline-only

# 可选：使用合成数据重新录制 README 动图与官网预览图
.\.venv\Scripts\python.exe tools\record_demo_media.py
```

---

## 仓库目录概览

```text
.
├── app.py                        # 桌面端入口（默认 WebView2，支持 --ui tk 回退与 --self-check）
├── desktop_web.py                # pywebview 高分屏原生桌面窗口壳
├── desktop_server.py             # 127.0.0.1 本地 HTTP + SSE 通信服务（随机 Token + 严格 CSP）
├── desktop_controller.py         # 线程安全业务状态控制器
├── worker.py / browser_adapter.py# Playwright 专用 Edge 学习流程与完成复查
├── compatibility/                # 兼容增强层（视频补播、连续阅读计时、面包屑匹配等）
├── quiz_*.py / deepseek_client.py# 题卷读取、DeepSeek 批量 JSON 建议与控件回填回读
├── licensing.py / updater.py     # Ed25519 混合授权校验与 HTTPS 轻量更新检查
├── credentials.py / local_data.py# Windows DPAPI 本机凭据与跨版本资料目录管理
├── assets/                       # 应用图标、WebView2 前端界面（assets/web/）与多校/分发配置模板
├── site/                         # 公网下载官网静态源码（含 previews/ 预览图与静态 Nginx 配置）
├── tests/                        # 自动化单元测试套件（均使用合成页面与临时目录，不触碰真实账号）
├── fixtures/                     # 本地合成登录页、课程页与题卷测试固件
├── installer/                    # Inno Setup 6 标准安装程序脚本
├── docs/media/                   # README 演示动图（GIF）与高分屏预览截图
├── tools/                        # 矢量图标生成（make_icon.py）与演示录制脚本（record_demo_media.py）
└── android/                      # 独立 Android 伴侣模块（v0.6.0）
```

---

## Android 伴侣模块

独立安卓伴侣应用位于 [android/](android/README.md)（小雅账号管家 v0.6.0，与 Windows 版分别构建发布）：
- **普通版**：本机 AndroidKeyStore AES-GCM 加密保存账号密码 + 系统原生自动填充服务，不含无障碍权限。
- **可选增强版**：在普通版基础上提供由用户手动启用的目标包切号辅助，长期规划见 [android/ROADMAP.md](android/ROADMAP.md)。

---

## 欢迎共建（Roadmap）

我们非常欢迎在校同学与开发者一起维护，以下是高价值、低门槛的共建方向：
- **新高校 JSON 适配**：提交 `assets/schools/<school-id>.json`（见 [CONTRIBUTING.md](CONTRIBUTING.md)）。
- **小雅前端改版 DOM 维护**：平台更新播放器、进度条或题卷结构时的选择器适配与回归测试。
- **更多 OpenAI 兼容模型接入**：扩展除 DeepSeek 外的可选模型配置。
- **Android 伴侣真机适配**：完善 `android/` 的不同机型自动填充兼容性验证。

交流与讨论请前往 [GitHub Discussions](https://github.com/knit-247/XiaoyaCoursehelper/discussions)。

---

## 安全与开源协议

- 隐私架构与漏洞报告方式见 [SECURITY.md](SECURITY.md)。
- 完整版本演进记录见 [CHANGELOG.md](CHANGELOG.md)。
- 本项目基于 [MIT License](LICENSE) 开源。
