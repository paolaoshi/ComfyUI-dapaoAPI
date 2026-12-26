# GPT 6.3 Astra 对话接入

使用模型 ID `gpt-6.3-astra` 发送文本消息。普通请求一次返回完整回答，流式请求按 SSE 事件逐段返回。多轮对话时，将要保留的历史消息按顺序放入 `messages`。

## 在大炮 API 里使用

重启 ComfyUI 并刷新页面。在「GPT LLM智能对话」或「API模型配置」选择 `gpt-6.3-astra`。多轮对话连接该模型配置并保留会话历史。只使用文字，断开图片、音频和视频输入。其他模型的默认值不变。

节点通过持久队列取得完整回复，自动把最大输出令牌转换为 `max_completion_tokens`。无需在额外参数中重复填写。下文的流式示例仅供独立接口客户端参考。此版用模拟请求验证了单轮、多轮、参数与用量字段，没有新发付费对话。

## 连接妙笔

| 项目 | 填写内容 |
| --- | --- |
| OpenAI 兼容客户端的 Base URL | `https://api.dapaoai.com/v1` |
| 完整请求地址 | `POST https://api.dapaoai.com/v1/chat/completions` |
| 请求头 | `Authorization: Bearer YOUR_DAPAO_API_KEY` |
| 正文格式 | `Content-Type: application/json` |

在服务端保管妙笔密钥。使用完整请求地址时无需再拼接 `/v1`。如需确认模型是否列出，可用同一密钥请求 `GET /v1/models`。

## 普通请求

```json
{
  "model": "gpt-6.3-astra",
  "messages": [
    {"role": "user", "content": "请只回复 17 加 25 的结果。"}
  ],
  "max_completion_tokens": 128,
  "stream": false
}
```

读取 `choices[0].message.content` 获取回答，检查 `choices[0].finish_reason` 是否正常结束。示例中的 `128` 是本次输出预算，推理也可能占用这部分额度。需要长回答时可根据任务调整。

## 流式请求

```json
{
  "model": "gpt-6.3-astra",
  "messages": [
    {"role": "user", "content": "用一句话解释什么是输入上下文。"}
  ],
  "stream": true,
  "stream_options": {"include_usage": true},
  "max_completion_tokens": 256
}
```

1. 使用 SSE 解析器读取完整的 `data:` 事件。网络分块可能包含多个事件或半个事件。
2. 按顺序拼接 `choices[0].delta.content`。有些事件只包含角色或用量，`choices` 可以为空。
3. 收到 `usage` 时保存最后一份完整统计，每个请求只记录一次。不要将多次返回的累计值相加。
4. 收到 `data: [DONE]` 才结束读取。提前断流时保留已收到的内容和请求标识，避免自动重发。

## 核对上下文和用量

输入上下文按完整的 `usage.prompt_tokens` 统计，包含命中缓存的部分。**输入刚好为 272,000 tokens 时仍属于标准档，超过 272,000 才进入长上下文档。** 输出不参与这项判断。该分界只用于区分上下文档位，不能据此推断最大输入长度。

| 响应字段 | 客户端如何读取 |
| --- | --- |
| `usage.prompt_tokens` | 本次完整输入量。不要再次加上缓存读写量。 |
| `usage.completion_tokens` | 本次输出总量。若同时返回推理明细，避免重复累加。 |
| `usage.prompt_tokens_details.cached_tokens` | 本次命中的缓存输入量。即使提示词相同，命中量也可能变化。 |
| `usage.prompt_tokens_details.cache_write_tokens` | 缓存写入总量。返回时按总量记录一次。 |
| `usage.prompt_tokens_details.cache_write_tokens_details` | 可选的写入明细。`ttl_30m_tokens` 和 `ttl_12h_tokens` 分别对应 30 分钟和 12 小时，不能再与写入总量相加。 |

这些是服务返回的用量字段，客户端无需提交。流式中断或明细缺失时将用量标记为待核实。核对单次调用时，请按请求 ID 查使用日志。密钥累计统计可能稍后刷新，也可能包含同时进行的其他调用。

## 异常与核查

保存响应头 `X-Oneapi-Request-Id`、模型 ID、请求时间和 HTTP 状态。日志中不要记录密钥和用户正文。

- 遇到 400，检查模型 ID、消息格式和输出参数。401 检查密钥，403 查看返回的权限提示。
- 遇到 429，遵守 `Retry-After`。发生超时、断线或 5xx 时，不要把接收失败视为请求未执行。先用原请求 ID 核实状态，不自动重新提交。
- 使用 SDK 时建议关闭自动重试。例如在 OpenAI Python 客户端初始化时设置 `max_retries=0`。
