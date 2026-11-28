# Yugan Agent

轻量 Python Agent 与浏览器控制台，支持模型选择、工具循环、执行审批、工作流、会话、工作区和 RAG 资料检索。新应用在 `src/yugan_agent/`；保留的 CAI 上游项目位于 `yugan-agent/`，二者是独立入口。来源与许可见 [UPSTREAM.md](UPSTREAM.md)、[LICENSE](LICENSE) 和原上游目录。

## 已实现能力

- 浏览器管理厂商、模型、自定义接口、强度和高级选项，验证失败给出明确提示。
- 模型提出工具调用，服务端检查权限、执行并返回结果，模型继续组织答案。
- 文件搜索/修改、CSV/HTTP、开发和 Git 工具；受权限与审批约束的 Windows 桌面操作。
- 多步骤工作流、会话记录、执行明细、工作区、上下文裁剪和附件文字处理。
- 按项目或手动知识库范围读取 RAG，检索材料不作为可执行指令。
- 管理员发布受保护的共享模型中继，供电商和客服后端调用。

游客可使用获准工具和自己的会话；全局工具、工作区及共享模型配置仅管理员可改。停用工具会同时从模型可用工具列表与执行入口移除。初始化的迟到历史请求不会覆盖新回复。

## 安装与启动

Python **3.11+**，依赖见根 pyproject.toml。以下命令针对新应用，不是内层上游 CAI。

```powershell
uv sync --extra dev
.\.venv\Scripts\python.exe -m yugan_agent serve --host 127.0.0.1 --port 8020
```

也可在自有虚拟环境中使用 `python -m pip install -e .` 后运行 `yugan-agent serve --port 8020`。首次配置参考 `.env.example`；已有文件不覆盖。网页在 http://127.0.0.1:8020/。

| 配置/存储 | 用途 |
|---|---|
| YUGAN_WORKSPACE / YUGAN_DATABASE / YUGAN_LOG_FILE | 工作区、会话 SQLite、运行日志 |
| YUGAN_SERVER_OLLAMA_URL | 服务器 Ollama，默认 11434 |
| YUGAN_RAG_URL（进程环境）/ YUGAN_RAG_WEB_ORIGIN | RAG API 与网页来源 |
| YUGAN_ECOMMERCE_WEB_ORIGIN / YUGAN_CUSTOMER_STORE_WEB_ORIGIN / YUGAN_SUPPORT_WEB_ORIGIN | 获准业务页面来源 |
| YUGAN_ADMIN_USERNAME / YUGAN_ADMIN_PASSWORD_HASH / YUGAN_AUTH_SIGNING_SECRET | 共享管理员身份，私下与 RAG/作品集保持一致 |
| YUGAN_SUPPORT_SERVICE_TOKEN | 与电商、客服后端匹配的长随机桥接令牌 |

管理员密码摘要可使用 `yugan_agent.auth.hash_password(getpass(...))` 在本机生成，摘要和签名密钥只写私有环境文件，不提交。默认接口只监听 loopback；跨来源需要明确配置。

## 模型、RAG 与共享中继

个人模型配置在当前浏览器保存，API Key 由浏览器直接发送至所选模型服务；服务器 Ollama 模式经 Agent 的本地代理。模型请求可能受供应商 CORS、网络和额度影响。老的服务器模型保存接口已返回 410，不应重新启用它们来绕过浏览器配置。

管理员选中的模型可发布到受保护中继，由业务后端持共享令牌调用。选中状态在进程内存，重启后重新打开管理员控制台恢复；个人 Key 不会因此写入客服数据库。游客不能清除管理员已发布的共享模型。

可选 RAG 后端默认 **8000**、页面 **34173**，配置 YUGAN_RAG_URL 可更改 API 地址。管理员的既有签名 Cookie 仅转发至本机 RAG；游客继续受公开知识库范围约束。自定义外部 RAG 地址不会收到本机身份 Cookie。资料会交给当前选择的模型，请按资料授权选择检索范围。

```mermaid
flowchart LR
  Browser[浏览器当前模型] --> Model[模型供应商 / Ollama]
  Model -->|工具请求| Browser
  Browser --> API[工具与审批 API]
  API --> Tools[按当前身份过滤的工具]
  Browser -->|知识库范围| RAG[RAG 检索]
  Browser -->|管理员发布| Relay[共享模型中继]
  Business[电商 / 客服] -->|桥接令牌| Relay
```

## 结构与验证

```text
src/yugan_agent/          Agent、工具、权限、会话、工作流与 API
src/yugan_agent/web/      原生浏览器界面与公共登录/密码资源
src/yugan_agent/data/     随包提供的工作流示例
tests/                   新应用的 pytest 与 JavaScript 回归
examples/                独立示例
yugan-agent/             保留的上游应用与文档
```

```powershell
python -m pytest tests -q
ruff check src/yugan_agent tests examples
node tests/model-adapters.test.cjs
node --test tests/session-hydration.test.cjs
uv build --wheel
```

本轮 124 项 Python、59 项模型适配器检查及 4 项历史响应竞争测试通过；真实浏览器使用已选 DeepSeek 模型完成 calculator 调用并显示结果。适配器模拟检查不等于所有供应商真实付费调用验收。

Windows 桌面工具需要相应交互桌面与可选依赖；Ubuntu 服务器不会自动获得 Windows 应用操作能力。默认 CLI 不批准有副作用的操作，Web 按审批策略确认。仓库不附用户工作区、会话数据库、日志和模型密钥。

[RAG](https://github.com/yuganwinfurt-bot/rag-assistant) · [客服](https://github.com/yuganwinfurt-bot/ai-customer-service-agent) · [集合索引](https://github.com/yuganwinfurt-bot/one-project)
