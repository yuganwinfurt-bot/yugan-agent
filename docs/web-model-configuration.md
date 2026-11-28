# 网页模型配置（2026-11-22）

适用于 `src/yugan_agent/` 的亮色控制台，本地入口 `http://127.0.0.1:8020/?view=settings`。

## 操作

选择厂商 → 选择模型 → 填写 Key → 选择强度 → 测试连接 → 保存并启用。

测试成功不自动保存；保存时重新验证当前输入。测试期间改动任何配置都会使本次验证失效。厂商切换不会删除 Key；保留 Key 需确认属于新厂商。基础卡片不再内部滚动，配置名称与厂商在桌面并排，强度区域与按钮紧凑排列；两段冗长说明从基础页面移除。

点击“高级设置”进入同一控制台的 `?view=model-advanced` 页面，保留导航，不打开新标签。高级字段与基础表单共用一份草稿。返回保留当前输入；“保存高级设置并返回”只检查地址与模型格式，不发 API 请求、不启用模型；仍需在基础页测试并保存启用。取消恢复进入高级页前的字段和强度，恢复默认只调整当前厂商的地址与模型。高级页按 Enter 也不会触发基础表单的启用操作。

编辑已保存配置时，URL 仅记录配置 ID，刷新会重新读取该身份已保存的配置；不会把未验证的修改自动写回，也不额外持久化未保存的 Key。未保存的草稿刷新后会丢弃，已保存记录与 Key 保留。目录外的新模型请选自定义 OpenAI 兼容接口；旧的目录外配置可以原样读取及测试后启用。

API Key 使用密码框，可显示或隐藏；关闭拼写检查、大小写转换，并设置 `new-password`、非账号字段名等属性。浏览器仍可强制填充，因此保存流程会再次检查原始 Key、模型 ID、URL、厂商与能力，最后由实际接口认证。不会统一限制 Key 前缀或长度；空白、换行、非 ASCII 可打印字符被拒绝，不自动修剪错误 Key。

接口错误区分格式、身份认证、权限、模型/端点、限流/额度和网络/超时/CORS。厂商原始错误正文不直接展示，避免某些服务将密钥回显。测试与聊天禁止自动跟随重定向。测试使用小额生成请求：兼容协议最多 64 输出 tokens，Claude adaptive thinking 最多 1024 tokens，20 秒超时。响应成功仅说明接口接受此次配置；不保证未来额度或服务可用性。没有浏览器跨源授权的服务会测试失败；没有伪造成功或自动改为服务端通用代理。

## 统一目录与请求协议

唯一目录为 `src/yugan_agent/web/model-catalog.json`；浏览器适配器和 Python 客服中继共同读取，核对日期及每家官方资料地址记录在其中。目录为人工核对的内置子集，不声称是实时完整目录，不代表该账号有权限。新增条目需核对官方模型 ID、协议、视觉和强度能力，并重跑适配与客服中继测试。

| 厂商 | 内置模型 ID | 协议 | 低 / 标准 / 高 |
|---|---|---|---|
| DeepSeek | `deepseek-flash`、`deepseek-v4-pro` | Chat Completions | `thinking.enabled` + `reasoning_effort`: low / high / max |
| OpenAI | `gpt-5.4`、`gpt-4.1-mini` | Chat Completions | GPT-5.4: low / medium / high；4.1 mini 禁用 |
| Google Gemini | `gemini-4-hydrogen` | Google 官方 OpenAI 兼容端点 | low / medium / high |
| Anthropic Claude | `claude-sonnet-4-6`、`claude-opus-4-6` | 原生 Messages | `thinking.adaptive` + `output_config.effort`: low / medium / high |
| 百炼 | `qwen-plus`、`qwen3-vl-plus` | 官方 OpenAI 兼容端点 | 未核对三级调节，禁用 |
| 智谱 | `glm-4.7` | 官方 Chat Completions 端点 | 未核对三级调节，禁用 |
| Moonshot / Kimi | `kimi-k3.1-pro`、`kimi-k3` | Chat Completions | low / high / max |
| 自定义 | 手动填写 | OpenAI 兼容 Chat Completions | 未知能力，禁用；可自行确认视觉能力 |

以上映射依据目录中的官方来源，例如 [DeepSeek](https://api-docs.deepseek.com/guides/thinking_mode/)、[Claude](https://platform.claude.com/docs/en/build-with-claude/effort)、[Gemini](https://aistudio.google.com/docs/openai)、[Kimi](https://platform.kimi.com/docs/guide/use-reasoning-effort)。不会通过 temperature 假装调节推理强度。百炼不同地域的 Key 与地址需要配套，可在高级设置覆盖，见[官方地址表](https://help.aliyun.com/zh/model-studio/base-url)。

## 保存、同步和兼容

仍使用 `yugan-model-profiles:<当前身份>` 的浏览器存储；不改 `.env` 或 CLI 数据格式。新配置测试成功且输入未变化，才写入存储、切换当前模型并同步客服。写入失败时不切换。旧配置启动时不发付费探测请求，用户主动保存或启用时才测试。客服中继继续仅在内存保留 Key，同时传递所选强度。新配置后端格式校验失败时保留原内存配置。

原生 Claude 工具调用保留签名内容块，DeepSeek / Kimi 等兼容模型保留 `reasoning_content` 和完整 assistant message，供后续工具轮次使用。识图能力来自目录；旧的未知识图选择保留，自定义声明视觉能力仍需自行验证实际识图效果。

## 本次验证

- `node tests/model-adapters.test.cjs`：59 项检查通过，覆盖全部厂商、三档映射、错误分类和脱敏。
- `python -m pytest -q tests/test_model_catalog.py`：11 项通过，覆盖客服协议、强度参数、错误更新保留旧配置及旧格式兼容。
- `python tests/model_settings_browser_check.py`：Chromium 页面实测通过，覆盖厂商切换、Key 确认与显隐、保存/编辑失败回退、错误用户名、手动 ID、自定义地址、三档强度、刷新恢复、Agent 聊天、识图选择、Ollama 刷新、删除与客服同步。另覆盖高级页前进/后退、返回/取消、恢复默认、格式错误及刷新保留已保存配置。窗口为 1366×768、1600×900、1920×1080、1280×720、1366×650、900×600、390×844；五种桌面窗口基础卡片与页面均无纵向溢出，窄屏仅页面滚动，已保存模型列表独立滚动。
- 实际运行的 `127.0.0.1:8020` 也用 Chromium 检查了四种桌面窗口，基础字段、按钮和高级页面均正常，页面脚本异常为 0。该检查拦截了全部写请求与云模型请求，原客服中继状态保持不变。
- 完整旧测试基线为 52 通过、13 失败；加入新测试后为 63 通过、相同 13 项失败。使用 Git HEAD 中原客服模块在内存复测，失败项一致。旧失败主要为已停用服务端接口、既有权限预期与语言提示，不在此次改造范围。
- 本次 Python 修改文件通过 Ruff；全仓 Ruff 仍有原有 11 项问题，位于未修改的 `api.py` 和 `guest_files.py`。wheel 构建通过。

所有云接口测试使用模拟密钥与响应，测试应用和数据库隔离。未使用真实用户 Key 发出付费调用，未实测各厂商账号权限，也未实测 Edge 密码管理器的真实自动填充。已在 Chromium 中模拟错误填充并验证拦截。未修改线上服务器、未推送 GitHub。

## 本次文件范围

- 页面：`src/yugan_agent/web/index.html`、`app.js`、`style.css`。
- 新增统一配置：`src/yugan_agent/web/model-catalog.json`、`model-adapters.js`、`model-form.js`、`src/yugan_agent/model_catalog.py`。
- 同步与中继：`src/yugan_agent/web/model-bridge.js`、`src/yugan_agent/support_models.py`。
- 测试：`tests/test_model_catalog.py`、`tests/model-adapters.test.cjs`、`tests/model_settings_browser_check.py`。
- 文档：`README.md`、`docs/providers.md`、本说明。
