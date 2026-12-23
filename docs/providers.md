# 接入自己的服务

生图、配乐、视觉审片和单轮返工见 [联跑指南](automation.md)。本页先说明最小的看图和视频接口。

## 先跑本机，再开生成

可直接使用已有的 Agent 工具制作各镜，只需交付 `clips/01.mp4` 起的文件，无需任何接口配置。如果希望机器收到链接后自己完成全程，再设置下列协议。只支持其中一项时可以删除另一项对应的对象。

1. 在仓库中执行下方命令。已有配置不会被覆盖。

```sh
mkdir -p "$HOME/.config/shot-remake"
test -e "$HOME/.config/shot-remake/config.json" || cp config.example.json "$HOME/.config/shot-remake/config.json"
chmod 600 "$HOME/.config/shot-remake/config.json"
```

2. 打开上面的私人配置，将示例中的 `base_url` 换成自己的 API 根路径，例如保留到 `/v1`。模型名、支持时长、视频协议必须与服务一致。远程接口使用 HTTPS，本机可用 `http://127.0.0.1:端口/v1`。支持 `--config 路径` 指定另一份文件。
3. 在同一终端或服务器的密钥管理器里设置 `SHOT_VISION_KEY` 和 `SHOT_VIDEO_KEY`。Bash 可用下方命令临时读取，不把值写进 shell 历史。非交互 Agent 应从已配置的进程环境继承。不要在聊天里发密钥。若本机接口无鉴权，可将相应的 `key_env` 设为 JSON 的 `null`。

```bash
read -rs -p 'Vision key: ' SHOT_VISION_KEY && export SHOT_VISION_KEY
printf '\n'
read -rs -p 'Video key: ' SHOT_VIDEO_KEY && export SHOT_VIDEO_KEY
printf '\n'
shot-remake doctor
```

4. 初次保留 `allow_frames`、`auto_render` 为 false。doctor 只检查本机、配置和变量存在性。核对服务的计费规则、生成时长、数据去向后，分步测试。

```sh
shot-remake run examples/seed.mp4 --local --out runs/check-link
# 下两条命令会实际调用服务，可能产生费用。分别确认权限后再执行
shot-remake resume runs/check-link --vision
# 查看 plan.json；没有看图服务时也能直接手写该文件
shot-remake resume runs/check-link --render
```

| 选项 | 启用的动作 |
| --- | --- |
| `--vision` 或 `allow_frames: true` | 无 plan.json 时将一张带时间的参考联系表、模板与时长发给看图服务 |
| `--render` 或 `auto_render: true` | 为缺少本地回片的分镜查询任务或提交生成。只上传提示词和已明确启用的自制首尾帧 |
| `--local` | 本次禁用一切模型调用，优先于私人配置。URL 输入仍需下载来源 |
| `--music 路径` | 选用工程外的独立音频，小音量循环混入。续剪时需要再次传入 |

全自动只需在个人配置里把前两项设为 true，之后 `shot-remake run '链接'`。注意一旦开启，resume 也会按配置执行。用受信任目录，勿将不可信分镜、指令或配置直接送入服务。

**调用上限**　`max_seconds` 限制参考时长，`max_shots` 限制分镜数。每镜按 `durations` 选择不短于目标的最小秒数，待服务处理的镜头合计（含可复用缓存，不含手工导入）不得超过 `max_generated_seconds`。例如目标 3 秒而服务只提供 4 秒，入剪时会加速至 3 秒。超过 3 倍或低于 0.5 倍时会停止。不要通过盲目提速弥补剧本太满。上限按单个计划计算，不代表金额上限。每次主动重做或新开工程都可能另行计费。建议同时在服务端设消费上限。

## 协议

这是仓库实现的接口约定。测试使用本机模拟服务。路径、授权或响应结构不同，需要自行在网关做映射或扩展 [providers.py](../shot_remake/providers.py)。没有预设任何特定平台账号。

**看图**　向 `base_url/chat/completions` 发送 JSON，`messages` 包含 system 和 user。用户内容是一条 text 和一条带 data URL 的 image_url。要求 `choices[0].message.content` 返回 [分镜对象](../examples/plan.json) 的 JSON 字符串。不会向看图模型上传原视频和音轨。要理解精细时机和对白，可由具备音视频能力的 Agent 在本机看片后直接写 plan.json。

**视频 · jobs**　`POST base_url/jobs`，JSON 示例如下。立即返回二进制 MP4，或返回任务对象均可。

```json
{"model":"your-model","prompt":"A tiny light hops over the hill.","seconds":4,"size":"1280x720"}
```

异步返回 `{"id":"job-01","status":"queued"}`，客户端轮询 `GET base_url/jobs/job-01`。完成时返回 `{"status":"completed","output_url":"https://cdn.example.com/new.mp4"}`。下载新片使用独立 HTTPS 请求，不转发生成服务的密钥。也支持直接返回上述成片 URL 对象。

**自制首尾帧**　可由 [Agent 导入](native.md) 或按 [图片协议](automation.md) 生成。仅当 jobs 服务支持两个额外字段时设置 `video.use_keyframes` 为 true。为每个待生成的镜头提供 `keyframes/01-first.jpg` 和 `keyframes/01-last.jpg` 等独立制作的图片。每张小于 8 MiB、至多 1600 万像素，发送前缩放到最长边 1920，重新编码为 JPEG，分别以 `first_frame`、`last_frame` 的 data URL 发送。仅放自己有权用于生成的图。默认关闭。

**视频 · videos**　`POST base_url/videos`，用 multipart/form-data 发送相同四个字段。返回 `id` 后轮询 `GET base_url/videos/{id}`，完成后通过 `GET base_url/videos/{id}/content` 读取二进制视频，也支持完成对象中的 `output_url`。此适配器为文生视频。默认横片 1280×720，竖片 720×1280，可指定 `video.size`，例如 `"960x540"`。

鉴权使用 Bearer 请求头。服务根地址不得带查询参数或嵌入账号。支持的完成状态为 completed、success、succeeded、done、ready。状态查询间隔和轮询上限由 `poll_seconds`、`timeout` 控制。接口返回内容不会原样写入报错。不要在 URL 或模型名中放凭据。

## 续跑与故障

- `run` 创建新工程。**恢复请用 resume 和原目录**。不同端点、模型、生成参数、人物描述或关键帧会改变对应缓存。手工导入 clips 始终优先，重写提示词不会替换手工文件。
- 拿到任务号后遇到超时或查询失败，直接 resume。服务端明确失败时先查明原因，修改对应提示词或把替代片放进 clips。
- 如果提交时断线，服务可能已经收单。程序会留下 `jobs/镜号-摘要/state.json` 或 `vision-request.json`。先去服务端核对。已出片就导入 clips，分镜可直接写 plan.json。确认从未受理后才移动相应状态文件再试。不要清空所有任务。
- 看到 `.busy` 时先核对进程是否还在运行。确认异常退出后才移走锁文件。恢复前备份要保留的旧成片。只有本次退出码为 0 且本次明确报告产物，才视为新片生成成功。
- 解析失败请使用有权限的本地文件。无声时检查 report.json 里的每镜 audio 标记，再试听实际成片。生成模型未提供现场声时，可换素材或混入自己的配乐。
