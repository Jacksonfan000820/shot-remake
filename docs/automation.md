# 服务器联跑和返工

先用 [接口接入说明](providers.md) 确认服务协议。完整自动化可从 [config.full.example.json](../config.full.example.json) 开始。复制到可信的私有位置，替换地址、支持的时长和模型名，交给 --config，或放在 ~/.config/shot-remake/config.json。所有外部调用默认关闭。没有看图、生图等某项服务时，删去相应配置块，使用 Agent 或本地文件交接。

## 先验证，再启用自动模式

按服务填写环境变量 `SHOT_VISION_KEY`、`SHOT_IMAGE_KEY`、`SHOT_VIDEO_KEY`。不要提交配置和令牌。机器人的对话中只提供变量名。执行 `shot-remake doctor --json` 查看当前能力和路线。doctor 不发验证请求，不会判断余额、套餐或远端是否兼容。

| 任务 | 单次授权 | 自动开关 | 已知成本来源 |
| --- | --- | --- | --- |
| 看图写分镜 | --vision | allow_frames | 一张参考联系表及文字 |
| 画主体和镜头 | --images | auto_images | 新图、参考编辑、可选下载 |
| 视频生成 | --render | auto_render | 按各镜请求时长生成 |
| 逐镜抽帧送审 | --audit-vision | auto_audit | 每个未缓存镜头一次视觉请求 |
| 本地原创配乐 | --score warm 或 --score playful | score | 本机合成，不联网 |
| 自动重拍一次 | --repair-once N | 无 | 另计重拍和重审，最多 N 个重拍镜头 |

默认最多 6 镜、30 秒参考片、待生成 13 张图片、视频计划 60 秒。示例配置可能更严格。max_images 是一轮新增独立图片数，max_generated_seconds 是单轮分镜按服务时长取整的合计，均不是金额或跨项目消费限制。若使用自动服务，建议同时设置平台消费上限。自动重拍默认关闭。

```sh
# 先读样片，不发给模型
shot-remake run examples/seed.mp4 --out runs/try --local

# 下面的调用可能计费。分阶段授权，便于核对服务协议
shot-remake resume runs/try --vision
shot-remake resume runs/try --images
shot-remake resume runs/try --render --score warm
shot-remake audit runs/try --audit-vision
```

确认已获授权、协议均适配后，可以合并。

```sh
shot-remake run 'https://example.org/your-short.mp4' --vision --images --render --score warm --audit-vision
```

当个人配置里的四个开关都打开，且未声明可替代的宿主工具时，上面的命令可以缩短为 `shot-remake run '链接'`。在个人配置中用 `"score": "warm"` 固定配乐。支持独立授权的 --music 音频。如同时传入 --music 和 --score，命令会报错。每次 run 会新建项目，继续原任务一定使用 resume。

## 角色和首尾图

图片服务需要同步返回图片。只处理可信接口。默认协议 edits 需要支持多图编辑，references 需要你自己的 JSON 网关支持参考图列表。两种协议均支持返回 `{"data":[{"b64_json":"..."}]}` 或 `{"data":[{"url":"https://..."}]}`。文件最大 8 MiB，至多 1600 万像素。签名下载地址不接收生成服务凭据。无法使用同步协议时由 Agent 使用 put 导入。

- 角色图调用 `POST /images/generations`，JSON 含 model、prompt、n=1，可选 size。
- 协议 edits 的首尾图调用 `POST /images/edits`，使用 multipart/form-data，包含上述字段和一个或两个 `image[]` 的 JPEG 文件。
- 协议 references 的首尾图仍调用 `POST /images/generations`，JSON 增加 `references` 数组，每项为 JPEG data URL。
- 首帧参考自制角色图，尾帧参考同镜首帧和角色图。连续镜头可设 `join_previous: true`，上一镜尾图会自动成为本镜首图，无需再生成。请仔细检查 art.json 的 first 和 last 对应任务，尤其是道具状态与朝向。改一张图时，关联的后续自动画面可能也会更新。手工图保持优先。
- 生成接口不使用原片画面作图像输入。只有授权看图写分镜时，参考联系表才会传给视觉服务。授权生图、视频或审片后自制图片会传给相应服务。
- 生图与视频联跑时，需要视频协议 jobs 且 use_keyframes 为 true。视频服务必须真正理解 first_frame、last_frame 字段。文生视频的 videos 适配器不接收这两个字段。不同服务即使路径相同，字段、模型和编辑能力也可能不同。
- 如果图片服务提交后断线，会保留 keyframes/.receipts/ 下的 pending 标记。请先查服务端任务，拿回结果后用 put 导入。只有确定未受理时才移走对应标记。审核同理，记录在 audit/cache/。

## 审片与有限返工

每次成片后生成逐镜审片板和 audit.json。本地模式默认标为 uncertain。板上依次列出存在的主体图、上一镜末帧和本镜首中尾。抽帧能辅助检查造型和动作，不能证明完整过程或声音质量。对看页同步显示判定和建议。

1. 用 `shot-remake audit 工程目录` 重新出审片板，不重剪、不调用模型。单独的 audit 命令只有显式带 --audit-vision 才调用视觉服务。
2. 人审时将 audit/manual.template.json 复制到 audit/manual.json，保持 sha256、plan_hash、镜号不变。按镜头填写 identity、action、status 和 fix。status 可用 pass、rework、uncertain。后两种必须写 fix。再次运行 audit 导入。只有匹配当前版本的表才会使用。同版本人工表优先。
3. 看完决定改某一镜，可以手工修改分镜 prompt，再 resume --render。更换角色或首尾图要同步复查依赖镜头。若为手工回片，直接替换 clips 里相应文件后 resume --local。
4. 只有在明确愿意承担额外费用时，才把 `--repair-once 1` 追加到授权 --render 和 --audit-vision 的 run 或 resume 命令。N 可选 1 到 3。仅重新生成明确判定为 rework 的服务镜头。uncertain 不重投。超过上限或遇到手工回片会暂停。程序把初剪和原分镜存入 revisions/，修改后的提示只加强原有动作检查条件，不执行审片回复中的指令。返工后复查一次，仍不通过就留给人审。
5. 每个工程最多一次自动返工，repair.json 防止重跑。中断后保留状态，去掉 --repair-once 再续跑。声音请另听，生成配乐无法修复对白与口型错位。
