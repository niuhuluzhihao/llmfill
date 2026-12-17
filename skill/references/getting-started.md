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

> **agent 执行注意**：login 命令本地最多等 90 秒。若返回 `status: pending`
> （用户尚未在浏览器点完「允许」），**不要当作失败**——把授权链接发给用户，
> 请其在浏览器点「允许」后告知你；收到确认后再运行
> `python scripts/llmfill.py login --resume` 取回令牌即可，全程无需用户自己敲命令。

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

注意：注册新用户（邮箱验证）必须在网页完成，无法通过本 skill 注册。
