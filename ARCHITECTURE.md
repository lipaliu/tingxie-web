# 视频拆解服务与模型接口

## 一条任务的生命周期

1. 浏览器通过访问码换取会话。前端提交分享文本或单个媒体文件，FastAPI 解析链接、校验来源并将任务归入会话。下载只处理支持的平台和公开内容。
2. 单队列启动临时工作进程。FFmpeg 提取 M4A 回听音轨和 16 kHz 单声道 WAV。PyAV 按显示顺序解码视频，记录每帧真实时间戳、亮度与帧差。按 100 毫秒窗口计算 RMS 电平和低能量区间。工作进程不继承访问码和模型密钥。
3. 索引完成即开放逐帧查看。浏览器播放原片，暂停后服务端从关键帧向前解码至指定时间戳，返回目标帧 JPEG。faster-whisper 同步在服务器识别口播，分段返回。原片的帧时间戳可能与自动字幕边界略有差异。
4. 可选分析队列最多并行两次请求。全片分析发送逐字稿、文案、测量摘要、最多 18 张代表帧和最多 3 段各 9 秒声音。选帧分析发送目标帧、可用的前后帧、附近口播及最多 7 秒声音。是否发送图片或音频由配置决定。每帧均建立索引，整片语义分析使用抽样。单次逐字稿限制 22 万字符。
5. 结果经过结构和时间码校验，报告从原稿定位引文。基础报告、深度报告与已保存批注可导出。HTML 内嵌有限张代表帧和前 12 条批注的画面，所有已保存批注均有文字。JSON 包含测量摘要、候选转场和全帧时间数组 `frameTimesSeconds`，不嵌入媒体。HTML 同样带有帧时间数组，允许用户在本机选择原视频来复看。离线脚本有固定的内容安全策略哈希，视频仅以本机 Blob 加载。
6. 服务只运行一个实例。媒体、内存队列和会话均为临时数据。同一访问码下的不同会话相互隔离。删除、退出、过期、重启都会导致相应数据不可用。需要长期保存时请及时导出。

## 在服务器中接入

以下参数均为运行环境变量，密钥通过部署平台的变量管理器注入。修改配置需要重新部署，先导出旧任务。

| 变量 | 设置 |
| --- | --- |
| `GEMINI_API_KEY` | 团队 Gemini 密钥。只在 Google 默认地址生效。 |
| `ANALYSIS_MODEL` | 默认 `gemini-4-carbon`，可改为账户可用的模型 ID。 |
| `ANALYSIS_BASE_URL` | 自建网关的 HTTPS 根地址，如 `https://model.example.com/v1`，不含末尾的 `/chat/completions`。默认 Google Gemini 兼容接口。 |
| `ANALYSIS_API_KEY` | 团队网关密钥，优先于 Gemini 密钥。 |
| `ANALYSIS_VISION` | 默认为 1。纯文字模型设 0，单帧 AI 分析随之关闭。 |
| `ANALYSIS_AUDIO` | Google 默认为 1，其他网关默认为 0。仅支持 WAV 输入的模型开启 1。 |
| `ANALYSIS_CALLS_PER_HOUR` | 默认每小时 32 次，团队共用一个计数，个人配置按会话单独计数，重启会重置。请额外设置供应商预算。 |

个人 Gemini 配置优先于团队配置。个人模式固定使用 Google 的图像和声音输入。需要纯文本、其他模型或自建服务时使用团队环境变量。

## 自建接口的最小约定

服务发送 `POST {ANALYSIS_BASE_URL}/chat/completions`，使用 `Authorization: Bearer <key>`，禁止重定向。请求包含 `model`、`messages`、`response_format={"type":"json_object"}` 和 `max_tokens`。系统消息为分析要求，用户消息为文本或由 text、image_url（JPEG data URL）、input_audio（Base64 WAV）组成的数组。网关请返回 HTTP 200 和 JSON，`choices[0].message.content` 为以下对象序列化后的字符串。响应上限 4 MB。

全片请求的七个数组都要返回。points 和 structure 至少各有一条有效记录。每项使用数字秒，满足 0 ≤ start < end ≤ 视频时长。其余数组证据不足可为空。以下是 10 秒示例的结构演示。

```json
{
  "thesis": "一句总纲",
  "points": [{"start":0,"end":10,"title":"核心判断","detail":"论据和条件"}],
  "hooks": [],
  "structure": [{"start":0,"end":10,"title":"开场","detail":"如何提出并回应问题"}],
  "patterns": [],
  "visual": [],
  "sound": [],
  "clips": []
}
```

单帧请求返回四个非空字符串。

```json
{"composition":"构图与字幕","transition":"相邻画面变化","audio":"附近口播与声音证据","advice":"剪辑建议"}
```

## 网页调用的接口

所有任务接口均要求登录并核对所有者。写操作使用同源请求和 `X-Ting: 1`。密钥只由服务端使用，配置查询仅给出提供方、模型名和是否启用的标记。

| 路径 | 用途 |
| --- | --- |
| POST /api/links、/api/upload | 链接 JSON 或原始文件流，analyze 控制完成后是否生成深度报告 |
| GET /api/jobs/{id} | 进度、逐字稿、报告、失败说明 |
| GET /api/lab/{id} | 音画测量与批注 |
| GET /api/lab/{id}/frames、/play、/still/{n} | 全帧时间码、媒体播放、单帧图像 |
| POST /api/lab/{id}/notes | frame、kind、text，带 id 时更新 |
| DELETE /api/lab/{id}/notes/{note} | 删除一条批注 |
| POST /api/lab/{id}/generate、/study/{n} | 后台生成整片报告、同步分析一帧 |
| GET /api/lab/{id}/export/{fmt} | html、md、json |

可参考 [Google 的兼容接口说明](https://ai.google.dev/gemini-api/docs/openai) 与 [模型说明](https://aistudio.google.com/docs/models/gemini-4-carbon)。首次接入请先测试一条短视频，再启用批量任务。
