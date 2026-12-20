# 账号与配置

## 令牌获取（两种方式）

### 方式 A：设备码登录（推荐，免复制粘贴）

```bash
python scripts/llmfill.py login
```

CLI 打印授权链接并尝试自动打开浏览器，用户在浏览器完成注册/登录（若尚未）
并点「允许」后，令牌自动取回写入 `~/.llmfill/config.json`，全程无需复制粘贴
（授权窗口默认 15 分钟）。签发的令牌与网页创建的令牌同格式（`aif_` 开头），
个人中心列表标注「LLMFill CLI 授权」。

- **已有账号**：在打开的页面登录，登录后自动回到授权页，点「允许」。
- **没有账号**：在同一页面点「免费注册」，注册后自动回到授权页，点「允许」。

> 90 秒内没点完会返回 `status: pending`，不是失败——用户点完「允许」后运行
> `python scripts/llmfill.py login --resume` 续取即可。

### 方式 B：网页手动创建（兜底，CI/高级用户）

1. 访问 https://www.llmfill.com 注册并登录（注册需邮箱验证，必须在浏览器完成，
   无法通过 API/skill 注册）。
2. 进入「个人中心 -> API 密钥」，点击"创建令牌"。
3. 复制弹窗中的 `aif_` 开头明文。
4. 令牌永久有效，忘记明文可随时在列表中点"查看令牌"（眼睛图标）再次获取。

两种方式签发的令牌特性相同：

- 明文可反复查看（服务端可逆加密存储），无需重发
- 无过期时间，可随时删除
- 删除后立即失效

> ⚠️ **令牌是高价值长效明文凭据**：永久有效、可反复查看，意味着一旦泄露
> （本地文件、备份、截图、日志、shell 历史），攻击者可长期使用直到你手动删除。
> 建议：不要写进 shell 历史/截图/代码仓库/备份；`~/.llmfill/config.json` 保持
> 600 权限；多账号时用脱敏邮箱确认归属；泄露后立即到个人中心删除重建。

## 本地配置

`~/.llmfill/config.json`（权限 600；`llmfill config` 只问 API Key，
服务地址默认内置，需要改时直接编辑此文件）：

```json
{
  "base_url": "https://www.llmfill.com",
  "api_key": "aif_xxxxxxxxxxxxxxxx",
  "user_id": "u-xxxx"
}
```

自建/代理部署时用 `config --base <url> --allow-custom` 显式批准自定义地址（批准
持久化到 `approved_origins`，绑定精确 origin）。直接改 `base_url` 字段不会生效
（fail-closed，防令牌被静默发往第三方）。

无 Python 环境可手工创建此文件（curl 通道同样读取），见 `curl-guide.md`。

### 环境变量（可选，普通用户无需设置）

普通用户用 `login`（设备码授权）或 `config`（交互粘贴）即可，**无需设置任何
环境变量**。以下变量只服务于自建部署、CI/自动化、本地调试：

| 变量 | 用途 | 生效方式 |
|---|---|---|
| `LLMFILL_BASE_URL` | 覆盖服务地址 | `load_config` 时自动覆盖 `base_url`（须指向已批准的 origin） |
| `LLMFILL_API_KEY` | 覆盖令牌 | `load_config` 时自动覆盖 `api_key`（优先于配置文件） |
| `LLMFILL_ALLOW_INSECURE_HTTP` | 放行明文 HTTP | 值 `1`/`true`/`yes` 时生效（默认拒绝非 HTTPS） |
| `LLMFILL_API_TOKEN` | 令牌来源（显式指定） | **不自动生效**，仅 `config --token-env LLMFILL_API_TOKEN` 时读取 |

说明：

- `--token-env` 只接受 `LLMFILL_API_TOKEN` / `LLMFILL_API_KEY` 两个变量名
  （白名单，防误读其它服务的密钥）；`LLMFILL_API_TOKEN` 单独设置不会覆盖
  配置文件里的令牌，想用环境变量注入令牌请用 `LLMFILL_API_KEY` 或 `--token-env`。
- `LLMFILL_ALLOW_INSECURE_HTTP` 默认关闭，仅本地明文 HTTP 开发/测试时开启。

## GET /v1/account/whoami

请求头 `X-Auth-Token`。响应：

```json
{
  "user_id": "u-xxx",
  "token_valid": true,
  "token_name": "生产后端",
  "email_masked": "j***@gmail.com",
  "balance": 8.8,
  "total_recharged": 10.0,
  "total_spent": 1.2
}
```

`token_name` / `email_masked` 为身份回显字段，帮助用户确认令牌归属
（脱敏邮箱，多账号用户可据此发现粘错令牌）。

balance 为 null 时表示网关未配置内部密钥（余额暂不可查），令牌自检仍有效。

## GET /v1/openapi

三服务聚合的 OpenAPI schema（无认证，per-IP 限流 10/min，缓存 1h）。
`llmfill discover` 命令解析并缓存到 `~/.llmfill/endpoints.json`，
agent 可用于运行时校验参数/发现新接口。

## 充值

余额不足（`INSUFFICIENT_QUOTA`）时引导用户到 https://www.llmfill.com 充值
（微信支付），注册用户有赠送积分。
