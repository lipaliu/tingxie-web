# 听写台 · 团队网页版

在浏览器里粘贴抖音、小红书、YouTube 的公开视频分享文案，或直接上传音视频。服务器下载文件，使用 FFmpeg 提取音轨，再用 faster-whisper 生成带时间码的逐字稿。可以搜索原文、点击时间码回听、复制全文、下载 TXT、SRT 和 M4A。链接任务还可保存原视频。

应用使用单台服务器的 CPU 进行语音识别，默认模型为多语言 Whisper base。团队成员无需安装应用或配置转写 API 密钥。仓库只包含网页服务源码。

## 团队使用

1. 在浏览器中打开部署好的 HTTPS 网址，输入管理员单独提供的访问码。
2. 选择「链接转写」，每行粘贴一条链接或分享文案。也可以在「上传文件」选择已有的音视频。
3. 选择自动识别或指定语言。点击「开始转写」，从左侧任务列表查看进度。
4. 完成后及时导出文件。刷新网页可查看同一浏览器会话中的任务。退出会清空当前会话的全部任务。

每批最多 15 条链接或 6 个文件，单条默认上限为 700 MiB、180 分钟。服务器按队列顺序处理，当前最多允许 24 项排队或运行。可在详情页删除任务。下载中断时会尝试续传，失败后可在详情页重试原链接。

只处理有权使用的内容。视频平台可能要求登录、限制地区、限制云端 IP、停用旧分享链接或拒绝下载。遇到这种情况，可使用最新的公开分享链接，或上传已有文件。服务不读取个人浏览器的登录信息。图文笔记、合集和进行中的直播不适用。自动转写可能出现错字和漏词，发布前请回听核对。

## 用 Docker 启动

构建需要能访问系统软件仓库、PyPI 和 Hugging Face。镜像构建时下载识别模型，运行时使用本机模型。链接任务还需访问对应平台的媒体服务器。

```sh
docker build -t tingxie-web .
export TING_CODE="$(python3 -c 'import secrets; print(secrets.token_urlsafe(24))')"
docker run --rm -p 127.0.0.1:8080:8080 -e TING_CODE -e DEV_HTTP=1 tingxie-web
```

本地调试地址为 `http://127.0.0.1:8080`。在同一个终端中用 `printf '%s\n' "$TING_CODE"` 查看本次生成的访问码。使用密码管理器保存并通过私密渠道发放访问码。

## 公网部署

- 用根目录的 Dockerfile 部署一个服务，设置强随机环境变量 `TING_CODE`，至少 12 个字符。请勿提交密钥、访问码、平台 Cookie、原视频或逐字稿。
- 在反向代理或云平台开启 HTTPS，将请求转发到容器的 `PORT`，默认 8080。保留原始 Host，并设置匹配的上传大小和超时。生产环境不要设置 `DEV_HTTP`。
- 例如在 Railway 新建服务，选择此仓库或从项目根目录运行 `railway up`，再配置公开域名。健康检查路径为 `/api/health`。未登录请求 `/api/jobs` 应返回 401。
- 保持一个副本、一个 Uvicorn 工作进程。队列和登录状态都在进程内，运行文件存放于临时目录。服务重启、重新部署或变更访问码会中断进行中的任务并使旧会话失效。升级前请提醒成员导出结果。
- 任务按提交时间计算，最多保留约 12 小时，登录会话有效期为 24 小时。不同浏览器会话的任务相互隔离。共用访问码适合受信任的小团队。服务器管理员仍有权接触服务器上的材料。
- 上传的媒体会传到部署服务器，链接任务会访问相应视频平台。服务器运行、存储和网络可能产生费用，建议设置用量提醒，并根据可用磁盘调整文件上限。

| 参数 | 默认值 | 用途 |
| --- | --- | --- |
| `TING_CODE` | 必填 | 团队访问码 |
| `PORT` | 8080 | 服务端口 |
| `CPU_THREADS` | 2 | 转写线程数 |
| `MAX_MB` | 700 | 单个媒体大小上限，单位 MiB |
| `MAX_MINUTES` | 180 | 单条音轨时长上限，单位分钟 |
| `ASR_MODEL` | base | 构建参数，如 `docker build --build-arg ASR_MODEL=small -t tingxie-web .` |

## 测试

在 Python 3.12 的独立虚拟环境中运行。单元测试使用模拟数据，无需平台账号、真实媒体、GPU 或模型文件。

```sh
python -m pip install -r requirements.txt
python -m unittest discover -s tests -v
node --check static/app.js
```

测试覆盖分享文案解析、允许的域名、断点续传、会话隔离、批量去重、失败重试和带时间码的导出。真实链接仍取决于平台和服务器网络。

## 主要依赖

[FastAPI](https://github.com/fastapi/fastapi)、[FFmpeg](https://ffmpeg.org/)、[faster-whisper](https://github.com/SYSTRAN/faster-whisper)、[yt-dlp](https://github.com/yt-dlp/yt-dlp) 和 [OpenCC](https://github.com/BYVoid/OpenCC)。各组件和模型按其各自的许可使用。
