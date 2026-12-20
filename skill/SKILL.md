---
name: llmfill
version: 1.11.0
display_name: LLMFill 智能填表
display_name_en: LLMFill Form Filling
description_zh: |
  AI 自动填写 Word 文档（.docx）中的表单、问卷、清单与模板：上传模板与参考资料，
  基于知识库或联网搜索提取答案并原格式回填，适用于尽调问卷（DDQ）、合规调查表、
  申请表与批量填表。
description_en: |
  AI Word form filling — auto-fill any .docx form, questionnaire, survey, or template using reference documents, a knowledge base, or web search. Complete DDQs, due diligence questionnaires, compliance forms, applications, and checklists automatically. Built for document automation and batch form completion.
description: |
  AI Word form filling — auto-fill any .docx form, questionnaire, survey, or template using reference documents, a knowledge base, or web search. Complete DDQs, due diligence questionnaires, compliance forms, applications, and checklists automatically. Built for document automation and batch form completion.
# 机器可读权限声明（最小权限范围，工具/平台可据此做准入校验）
permissions:
  network:
    hosts: [ "https://www.llmfill.com", "https://llmfill.com" ]   # 唯一默认端点；自定义 origin 需用户显式批准
    purpose: 上传待填文档/知识库资料，下载填写结果
  file_read:
    paths: [ "用户指定的 .docx 表单与参考文档", "~/.llmfill/config.json" ]
  file_write:
    paths: [ "用户指定输出目录（填写结果 .docx）", "~/.llmfill/（配置与缓存）" ]
  env:
    vars: [ "LLMFILL_BASE_URL", "LLMFILL_API_KEY", "LLMFILL_ALLOW_INSECURE_HTTP", "LLMFILL_API_TOKEN" ]
  shell:
    commands: [ "python scripts/llmfill.py" ]   # 仅此一个入口脚本，纯标准库
---

# LLMFill Skill

## 何时使用

当用户需要 **AI 自动填写 Word 文档 (.docx) 中的表单、问卷、清单、模板**，
且答案需要从参考资料、知识库或联网搜索中提取时，使用本 skill。

**触发场景（出现以下说法即适用）：**

中文：

- "帮我填一下这个 Word 文档 / 把这个 docx 填了"
- "根据这份资料填写模板 / 照着 A 文档填 B 文档"
- "尽职调查问卷 / DDQ 填写"
- "合规问卷 / 调查表 / 申请表 自动填写"
- "批量填表 / 自动作答 / AI 填表"
- "建个知识库 / 把这些资料上传给 AI 用"
- "用知识库回答问题 / 基于资料答题"

English:

- "Fill out this Word form / questionnaire / checklist"
- "Auto-fill this docx template using reference documents"
- "Complete a DDQ / due diligence questionnaire"
- "Fill forms from a knowledge base"
- "AI form filling / document auto-completion"
- "Batch fill multiple Word documents"
- "Extract answers from PDFs and fill Word forms"
- "Build a knowledge base for answering forms"

**不适用场景：**

- 简单的 `{{占位符}}` 文本替换
- 纯本地处理、不允许文档上传到第三方服务的场景

**核心命令映射：**

- 填写文档 -> `fill`（模板 + 参考资料一次上传）
- 查余额/令牌状态 -> `whoami`
- 接口发现 -> `discover`

## 安全与数据处理

**必读：本 skill 会将用户文档上传至 LLMFill 远程服务 (llmfill.com)。**

**权限边界（最小化声明）**——本 skill 仅需要以下能力，不应越界：

- **网络**：仅访问 `https://www.llmfill.com`（自定义端点须显式批准，见下）
- **文件读**：仅用户指定的 .docx / 上传文件路径
- **文件写**：仅 `~/.llmfill/`（配置/缓存）与结果下载目录
- **Shell**：仅运行本目录 `scripts/llmfill.py`（Python 3.10+ 标准库，零第三方依赖）

- **数据上传提示**：执行 `fill`、`kb upload` 等上传命令前，如文档包含机密、受监管或内部敏感信息，必须先确认用户同意将该文档发送到
  llmfill.com 服务器处理。
- **API 凭证管理**：API 令牌（`aif_` 开头）为长效凭证，必须安全存储。
    - 令牌落于 `~/.llmfill/config.json`（权限 600），由**用户本人**配置，agent 全程不接触令牌。
    - 令牌泄露时立即到 https://www.llmfill.com/profile 删除并重建
- **服务端点**：默认锁定 `https://www.llmfill.com`。改用自定义地址（自建/代理）须
  `config --base <url> --allow-custom`（或交互式确认）显式批准，批准绑定到精确
  origin 并持久化；必须为 HTTPS。
- **知识库删除**：执行 `kb rm` 前确认目标知识库 ID，删除不可恢复；命令内置确认（交互环境需输入 y，非交互环境必须带 `--yes`）。
- **结果校验**：AI 生成的填写内容可能有误差，正式使用前请人工复核。

## 首次配置（必须）

首次使用先登录拿令牌，**推荐设备码登录（免复制粘贴）**：

```bash
python scripts/llmfill.py login
```

CLI 打印授权链接并尝试自动打开浏览器，用户在浏览器点「允许」后令牌自动
写入配置，全程无需复制粘贴：

- **已有账号**：在打开的页面登录，登录后自动回到授权页，点「允许」。
- **没有账号**：在同一页面点「免费注册」，注册后自动回到授权页，点「允许」。

> **agent 执行注意**：
> 1. `login` 会先做 whoami 预检——本地已有有效令牌时直接返回
>    `status: already_logged_in`，无需再授权（切换账号加 `--force`）。
> 2. 发起授权后返回 `status: pending`（用户还没点「允许」）**不是失败**：
>    把输出里的 `verification_uri_complete` 发给用户。
> 3. **打开浏览器必须由用户点击确认**：`login` 只在「人在交互终端手动运行」时
>    才会自动拉起系统浏览器；在 agent 沙箱/非交互环境下它**不会**自动打开，
>    而是返回 `needs_browser_open: true` 与 `open_requires_user_click: true`。
>    此时你**不要**自行静默打开链接：请把授权链接作为可点击文本发给用户
>    （明确显示域名 llmfill.com），请用户点击确认后，再用平台能力在**系统
>    浏览器**中打开（不要在 WorkBuddy 内嵌打开：站点禁止被 iframe 嵌入）。
> 4. 用户点完「允许」后**不要急着结束对话**：可在同一轮里按 `interval` 继续运行
>    `python scripts/llmfill.py login --resume` 等待（每次最多 90 秒，在命令
>    超时内）；令牌自动落盘后直接继续填表。若用户还需注册/收邮件验证，则留一句
>    「点完允许后回复我」即可，下次运行 `login --resume` 续取，无需用户自己敲命令
>    （新用户注册需要收邮箱验证邮件，耗时通常超过 90 秒，走这条续取流程是正常情况）。
> 5. 本地手动运行 CLI 时，如不想自动开浏览器可加 `--no-open`。

**给用户的话术要求（必须遵守）**：
- 禁止让用户「在浏览器打开链接」或「点击链接后手动打开浏览器」——如果你**有**
  平台提供的打开链接/打开浏览器工具，就必须在用户确认后调用它，把系统浏览器
  拉起来，而不是把链接丢给用户自己复制。
- 输出授权链接时**必须做成可点击链接**（`[在浏览器中打开授权页](verification_uri_complete)` 或原始 URL），
  并明确标出「将在系统浏览器打开 llmfill.com 授权页，请点击确认」；不要只打印成
  不可点击的纯文本，也不要说「请自己复制到浏览器打开」。
- 只有当你确认平台**没有任何**打开链接/浏览器工具时，才允许退回「请用户手动复制链接
  到系统浏览器打开」；此时先说明「我这边没有可用的浏览器打开工具」。
- 用户点击确认/链接后，继续第 4 步的 `login --resume` 等待，不要停在「完成后告诉我」。

手动粘贴令牌（兜底）、无 Python 的 curl 通道、CI 环境变量等完整说明见
`references/getting-started.md`。

注意：注册新用户（邮箱验证）在浏览器里完成——登录页点「免费注册」即可，
注册后会自动回到授权页；skill 本身不提供注册命令。

## 核心命令

所有命令加 `--json` 可获得机器可读输出（推荐 agent 使用）。

```bash
# 智能填写：一次上传「模板 + 参考资料」，自动轮询 -> 下载结果
python scripts/llmfill.py fill 表单.docx --material 资料.pdf   # 推荐：模板 + 参考资料一次搞定
python scripts/llmfill.py fill 表单.docx                       # 仅模板（答案从通用知识提取）
python scripts/llmfill.py fill a.docx b.docx --clean           # 只下纯净版（默认两个版本都下）
python scripts/llmfill.py fill-status b_xxx                    # 查批次进度
python scripts/llmfill.py fill-download b_xxx --clean --out ./结果/

# 账号
python scripts/llmfill.py whoami                              # 令牌自检 + 余额
python scripts/llmfill.py discover                            # 接口自动发现
```

资料需要**反复复用**才建知识库（`kb create` + `kb upload`），一次性资料直接
`fill --material` 即可，无需建库。知识库完整命令见 `references/api-knowledge.md`。

## 关键语义

- **计费**（按 token 用量）：费用知情的三个节点--
  ① **提交前**：fill 先调 `/estimate` 端点打印「预估费用约 X 元（实际以处理结果为准）」；
  ② **上传时**：余额不足 llm-office 入队前直接拒单（402 `INSUFFICIENT_QUOTA`），
  message 含本次预估费用与充值指引；
  ③ **完成时**：实扣金额从 status 的 `tasks[].cost` 提取，fill 返回
  `actual_cost`，**向用户汇报以它为准**。不会白跑算力。
- **参考资料**：按「是否复用」选通道——
  ① **一次性提交（推荐）**：`--material 资料.pdf` 随模板同一次上传（不落库、
  仅本次生效），只用一次的资料走这条，一步到位。
  ② **分开提交（知识库）**：先 `kb create` + `kb upload` 落库，再 `fill --kb`
  挂载；资料持久化、可跨多次填写复用，同一批资料要反复用才走这条。
- **异步与完成通知**：fill 与 kb upload 是异步任务，命令内部自动轮询（约
  30 分钟超时），**无需用户/agent 手动建轮询 automation**——fill 单条命令
  完成「上传 → 轮询 → 下载 → 主动汇报实际费用与结果绝对路径」，完成即报告。
  kb upload 的入库进度由文档列表 `parse_status` 派生（kb docs 可查）。
- **进度**：fill 轮询时打印进度条（百分比 + 完成数/总数），服务端按阶段
  推进；检索/资料入库阶段可能长时间停在某百分比不动——这是正常等待，不是卡死。
- **结果路径**：fill 默认下载到**第一个模板所在目录**（`--out` 覆盖），并**同时
  下载标注版（`_processed.docx`）与纯净版（`_clean.docx`）两个文件**，完成时打印
  两个绝对路径；`--clean` 只下纯净版。
- **认证**：所有请求带 `X-Auth-Token: aif_xxx` 头（不是 Authorization: Bearer）。

## 排错

- `INVALID_TOKEN`：令牌无效/已删除 -> 重新 `config`（网页上删除令牌会使其立即失效；令牌永久有效、可反复查看，不存在"重置"）
- `NETWORK_ERROR`：base URL 不通或服务维护
- `QUOTA_EXCEEDED`：知识库数/文件数超上限（默认 10 个/库）
- `FILE_TOO_LARGE`：单文件超上限（知识库上传 10MB / 文档提交 50MB，message 含具体上限）
- `METHOD_NOT_ALLOWED` / `NOT_FOUND`：接口不存在（如试图直接检索--本 skill 不提供）
- 完整错误码表见 `references/errors.md`

## 深入阅读（按需加载）

- `references/getting-started.md` - 首次配置（登录获取令牌，推荐先读）
- `references/curl-guide.md` - **无 Python 环境的 curl 操作指南**（等价功能）
- `references/api-documents.md` - 文档填写接口详解
- `references/api-knowledge.md` - 知识库接口详解
- `references/api-account.md` - 账号/配置/whoami
- `references/errors.md` - 统一错误码表
- `examples/fill-a-form.md` - 端到端填写示例（含轮询细节）
- `examples/build-kb.md` - 建库-入库示例
