# Happywan 视频节点

在「🤖dapaoAPI / 🍬大炮AI主力维护🍬」中搜索 Happywan。修改节点代码后，重启 ComfyUI 并刷新页面加载新选项。

| 节点显示名 | 妙笔模型 ID | 适用场景 |
| --- | --- | --- |
| Happywan标准版 | `happywan` | 原有七种玩法，含仅尾帧、视频编辑、延长和多模态参考。旧工作流仍使用 `DapaoHappyWanVideo` |
| Happywan Prime优速版 | `happywan-prime` | 与标准版共用七种玩法，另支持 4K SDR。独立节点 `DapaoHappyWanPrimeVideo` |
| Happywan低价版 | `happywan-miaobi` | 文生视频、单图生视频、首尾帧、多图参考、参考视频。新节点标识为 `DapaoHappyWanMiaobiVideo` |

## 标准版与 Prime

原官方版节点直接沿用。标准版可选 480P、720P、1080P，按输入与输出合计秒数计费。Prime 分别按输入和输出视频秒数计费，4K SDR 须选 mp4，播放需支持 HEVC。

新建标准版和 Prime 节点时，「输出秒数」默认固定为 **5 秒**。可选 2～45 整数秒。手动选 `-1` 才启用智能时长，最多预留 45 秒的输出费用。视频编辑必须选择 `-1`，编辑和延长均需自适应比例。旧工作流保留原来的秒数和智能时长选择。如需把旧节点改成固定时长，请将「输出秒数」从 `-1` 改成 `5` 后保存。

选择「仅报价」查看妙笔实时人民币报价，无需上传素材。智能时长显示区间。参考视频按实测时长估算，预扣可能高于报价，最终看任务用量。保留原任务 ID 和输入，断线、链接过期或下载失败时先恢复原任务，避免重复提交。

## 低价版怎么用

1. 优先通过本机 `DAPAO_API_KEY` 配置密钥。直接在节点输入的密钥可能随工作流保存，分享前请清空。
2. 选择玩法。文生不接素材。单图接「首帧」。首尾帧同时接两张单图。多图参考接一个 1～4 张的 IMAGE 批次。参考视频接一段 VIDEO。切换玩法后请断开其他素材。
3. 默认 720P、5 秒、16:9、关闭声音。界面会更新预计费用。选择「仅报价」执行时不上传素材或生成视频。需要成品时选择「生成」，将视频输出接到保存视频节点。
4. 固定随机种可复用相同提交记录。确实需要重新生成同一输入时，主动更换种子。出现网络中断先看任务 ID，结果不明时不要更换种子。共享队列本机恢复窗口为 48 小时，链接有效期以服务端为准。
5. 保存视频时先取原直链，过期时使用原视频 ID 取回，密钥只发给妙笔。使用 ffprobe 核验容器、时长、尺寸和文件大小，确认有效后写入目标文件。

本机使用模拟响应验证五种输入、报价隔离、并发、回执丢失、重复点击、断线恢复和下载回退。未新建付费视频订单。下面的接口示例仅适用于低价版。

模型 ID 为 `happywan-miaobi`。使用 `https://api.dapaoai.com` 和妙笔 API 密钥。请将密钥保存在受信任的服务端。此页的参数只适用于妙笔版。

## 提交任务

```http
POST /v1/videos HTTP/1.1
Host: api.dapaoai.com
Authorization: Bearer <MIAOBI_API_KEY>
Content-Type: application/json
```

下面的文生视频示例可直接作为请求体。

```json
{
  "model": "happywan-miaobi",
  "prompt": "静音镜头，白色纸船沿水面缓慢漂过一座石桥。",
  "duration": 4,
  "resolution": "720p",
  "aspect_ratio": "16:9",
  "generate_audio": false
}
```

| 字段 | 类型 | 填写规则 |
| --- | --- | --- |
| `model` | string | 必填，固定为 `happywan-miaobi` |
| `prompt` | string | 必填，说明场景、动作与镜头 |
| `duration` | integer | 必填，4～45 整数秒。只填写希望生成的视频长度 |
| `resolution` | string | 必填，`480p`、`720p`、`1080p` |
| `aspect_ratio` | string | 默认 `16:9`。接口也接受 `9:16`、`1:1`、`4:3`、`3:4`。已核验横版 16:9，其他比例请先小范围验证 |
| `generate_audio` | boolean | 可选。静音请求请传布尔值 `false`，省略时由模型决定 |

每次请求生成一条视频。请用顶层字段，移除旧模板中的 `metadata`、`extra`、`seconds`、`size`、`n` 等字段。暂不支持自动时长。

## 选择一种输入方式

本地图片或视频先通过 `POST /v1/assets/uploads` 上传，使用同一账号返回的 `reference` 原值。可复用未过期的素材，也可使用服务端可读取的 HTTPS 文件地址。请勿填入本机路径、网页地址或 Base64。详见[素材复用指南](https://api.dapaoai.com/developer-docs?doc=reusable-assets)。

以下片段分别展示要加到上方请求体的字段。每次只加入一种。示例中的素材 ID 需要替换。

| 模式 | 加入的字段 | 限制 |
| --- | --- | --- |
| 文生视频 | 无 | 只填文字和生成参数 |
| 单图生视频 | `"images": ["asset://file-boat"]` | 1 张图片 |
| 首尾帧 | `"first_frame_image": "asset://file-start", "last_frame_image": "asset://file-end"` | 两张图片同时传入，字段值是字符串 |
| 多图参考 | `"reference_image_urls": ["asset://file-a", "asset://file-b"]` | 1～4 张参考图，按顺序传入 |
| 参考视频 | `"videos": ["asset://file-motion"]` | 1 段视频。已核验 3 秒、6 秒的 MP4 素材 |

参考视频示例

```json
{
  "model": "happywan-miaobi",
  "prompt": "参考视频中的运动轨迹，让小船在湖面画出弧线。",
  "duration": 10,
  "resolution": "1080p",
  "aspect_ratio": "16:9",
  "generate_audio": false,
  "videos": ["asset://file-motion"]
}
```

## 查询和保存

受理后立即保存响应的 `id`（也可读取 `task_id`）和响应头中的请求号。轮询同一个任务，建议从 5 秒间隔开始，长任务可加到 15 秒。

```http
GET /v1/videos/task_example HTTP/1.1
Host: api.dapaoai.com
Authorization: Bearer <MIAOBI_API_KEY>
```

- `queued`、`in_progress` 表示仍在处理。进度只用于展示。
- `completed` 后优先使用 `metadata.url` 保存文件。直链不可用时，用妙笔密钥请求 `GET /v1/videos/{id}/content`。只向妙笔域名发送密钥。链接有时效，请尽快保存。
- `failed` 时读取 `error.message`，保留原任务号。参数错误请先改正，素材已过期请重新上传。
- 关闭页面、取消等待、断网、查询超时或下载失败时，保留原任务号并恢复查询或下载。提交回执丢失时先通过请求记录核实状态，避免重复提交。服务暂不可用时保留现有任务。
