# 首次配置（登录获取令牌）

首次使用需要先登录拿到 API 令牌（`aif_` 开头），之后所有命令自动读取配置，
无需重复登录。有 Python 用 CLI（推荐），无 Python 用 curl。

## 第一步：确认运行通道

```bash
python --version 2>/dev/null || python3 --version 2>/dev/null
```

- **有 Python（3.10+）** -> 用 CLI 命令（推荐：自动轮询/下载/错误解析）
- **无 Python** -> 用 curl 直接调 API，完整操作手册见 `curl-guide.md`
  （curl 在 Windows 10+/Linux/macOS 均自带，功能完全等价）

## 第二步：登录获取令牌（二选一）

### 方式 A：设备码登录（推荐，免复制粘贴）

```bash
python scripts/llmfill.py login
```

CLI 打印授权链接和确认代码，并尝试自动打开浏览器。用户在浏览器完成
注册/登录（若尚未）并点「允许」后，令牌自动取回写入配置，全程无需复制
粘贴（授权窗口默认 15 分钟）。

- **已有账号**：在打开的页面登录，登录后自动回到授权页，点「允许」。
- **没有账号**：在同一页面点「免费注册」，注册后自动回到授权页，点「允许」。

> **agent 执行注意**：login 会先 whoami 预检，已有有效令牌直接返回
> `already_logged_in`；否则最多等 90 秒，返回 `status: pending`（用户尚未在
> 浏览器点完「允许」）**不要当作失败**——在 agent 沙箱/非交互环境下 login
> **不会自动打开浏览器**（只在人在交互终端手动运行时才自动拉起），而是返回
> `needs_browser_open: true` + `open_requires_user_click: true`。此时把授权链接
> 作为**可点击文本**发给用户并显示域名 llmfill.com，请用户点击确认后再用平台能力
> （打开链接/浏览器工具）在系统浏览器中打开（不要内嵌打开，站点禁止 iframe
> 嵌入）；**不要退化成「请用户自己复制链接到浏览器」**，只有在平台确实没有任何
> 打开链接工具时才说明原因并退回手动复制。随后在命令超时内可继续
> 运行 `python scripts/llmfill.py login --resume` 等待，用户点完「允许」后令牌
> 自动取回。若用户需注册/邮箱验证，请其点完「允许」后告知你，再运行
> `login --resume` 即可，全程无需用户自己敲命令。本地手动运行可加 `--no-open`
> 关闭自动开浏览器。

### 方式 B：手动配置（兜底，CI/高级用户）

> **agent 场景（默认运行方式）——不要碰令牌**：让**用户本人**在终端跑一次
> `python scripts/llmfill.py config`（getpass 交互，令牌不进聊天/日志），或直接
> 把令牌写进 `~/.llmfill/config.json` 的 `api_key` 字段。配置完后续所有命令
> （fill / kb / whoami）自动读该文件，agent 全程无需接触令牌。

令牌获取（网页创建）与 CI 环境变量（`config --token-env`）详见 `api-account.md`。
agent 平台的 secrets 不会注入本地脚本，agent 场景一律走上面的「用户本人配置」。

配置存于 `~/.llmfill/config.json`（权限 600）。**服务地址默认内置
`https://www.llmfill.com`，无需输入**。自建/代理部署、CI 环境变量、本地明文
HTTP 调试等高级配置见 `api-account.md`。

注意：注册新用户（邮箱验证）在浏览器里完成——登录页点「免费注册」即可，
注册后会自动回到授权页；skill 本身不提供注册命令。
