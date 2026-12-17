<!-- 通用平台版 README 备份：不含 clawhub/OpenClaw/SkillHub 等平台特定内容。
     需要发布到其它平台/渠道时，用本文件覆盖 skill-llmfill/README.md 即可；
     其余文件（SKILL.md/scripts/references/examples/tests）本身平台无关，无需改动。 -->

# llmfill skill（LLMFill Agent Skill）

将 [LLMFill](https://www.llmfill.com) 的 **Word 文档智能填写**能力封装为
Agent Skill：一次上传「模板 + 参考资料」，AI 自动填表并下载结果；资料需要
反复复用时也可建知识库。适用于各类 agent 应用，也可在终端直接手动使用。

> ⚠️ **隐私与数据外发**：本 skill 会把上传的 .docx 表单、知识库资料连同 API 令牌
> 发送到 `llmfill.com` 远程处理/存储。请勿上传机密、个人敏感数据、受监管或仅限
> 内网的文档，除非你已获得授权；API 令牌为长效明文凭据，注意防泄露（详见 SKILL.md）。

## 安装

将本 skill 目录（入口为 `SKILL.md`）整体放入所用 agent 平台的 skills 目录——
各平台路径不同，请参考其文档；没有 skill 机制的平台也可直接按 `SKILL.md` /
`README.md` 的命令在终端手动使用，功能完全一致。

要求：Python 3.10+（零第三方依赖）。无 Python 环境可用
`references/curl-guide.md` 的 curl 通道，功能等价。

## 快速开始

```bash
# 1. 首次登录（推荐：浏览器点一次授权，免复制粘贴令牌；90 秒内没点完可 login --resume 续取）
python scripts/llmfill.py login
#   手动粘贴令牌的兜底方式：python scripts/llmfill.py config

# 2. 一次上传「模板 + 参考资料」，自动填表
python scripts/llmfill.py fill 表单.docx --material 资料.pdf
```

资料需要**反复复用**时才建知识库（`kb create` + `kb upload` + `fill --kb`），
详见 `references/api-knowledge.md`。

详见 `SKILL.md`（skill 入口）与 `examples/`。

## 特性

- **零依赖**：纯 Python 3.10+ 标准库，无需 pip install
- **端到端**：fill 命令内部完成 上传 -> 轮询 -> 下载 全流程
- **agent 友好**：全命令 `--json` 输出；`discover` 自动发现接口
- **统一错误**：网关级错误码（见 references/errors.md）

## 版本

- `1.10.0`：新增设备码登录（`login` 命令，RFC 8628）——浏览器点一次「允许」即自动
  取回令牌写入配置，免复制粘贴；签发的令牌与网页创建同格式，个人中心列表标注
  「LLMFill CLI 授权」。
- `1.0.9`：fill 命令对齐后端契约——新增 `--material`（一次性参考资料，随模板同传、
  不落库）与 `--prefill-font-color`/`--prefill-bg-color`；`answer_source`/`mode`
  走后端默认，不再作为 skill 参数暴露；费用预估 `/estimate` 纳入资料与知识库；
  参考资料明确「一次性提交 vs 知识库分开提交」两条通道。
- `1.0.8`：README 安装命令与版本说明对齐至 1.0.7（仅文档更新）。
- `1.0.7`：优化部分secrets的描述。
- `1.0.6`：`--token-env` 新增 secret 引用/掩码占位符识别（`store:xxx` / `***` 直接
  拒绝并引导用户本人配置，防 agent 平台 secrets 未注入时把占位符当令牌）；SKILL.md
  移除「用 secrets 中转令牌」的误导、明确 agent 场景由用户本人落 config.json；
  `--token-env` 定位为 shell/CI 等真实环境变量场景。
- `1.0.5`：`--token-env` 收紧为白名单变量名（防误读无关密钥）；令牌统一 aif_ 格式
  校验；远程验证通过才落盘；README 增加 fail-closed 完整性校验命令；curl 指南加
  agent 执行确认门。
- `1.0.4`：curl 指南改用 curl 配置文件注入令牌；文件删除接口补不可恢复警示；
  SKILL.md 增加机器可读权限声明；端点信任改为完整 origin 比较（修端口绕过）；
  安装命令锁定 skill 版本。
- `0.1.0`（beta）：首发。填写/知识库/检索/whoami/discover。

## 结构

```
skill-llmfill/
├── SKILL.md              # skill 入口（frontmatter: name/description）
├── scripts/
│   ├── llmfill.py        # 主 CLI
│   ├── api_client.py    # 统一 HTTP（X-Auth-Token、错误解析、multipart）
│   └── config.py        # ~/.llmfill/config.json 读写
├── references/           # 接口详解（渐进式披露）
├── examples/             # 端到端示例
└── tests/                # pytest（25 用例：配置/错误解析/multipart/轮询/CLI）
```

## 测试

```bash
python -m pytest tests/ -q
```
