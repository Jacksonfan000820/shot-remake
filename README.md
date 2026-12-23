# Shot Remake

**把一条视频链接交给你的 Agent，拿回一条可以对照审看的新片。**

先拆出观众为什么会等到最后，再让新角色把这个创意演一遍。适合以动作为主的短片。可在自己的电脑或服务器上运行，支持本地素材、自己的生成 API，也可以混用。

![左边是白天的种子，右边是夜里的小光团。第三跳点亮了星空。](docs/demo.gif)

左边是参考，右边是新片。两段动画都由仓库里的 [Python 示例](shot_remake/demo.py) 独立绘制，用来验证剪辑和审片。**这里没有调用生成模型。** 真实素材的效果取决于分镜、回片质量和审片。

[Codex 和通用 Agent](docs/native.md) · [服务器全流程](docs/automation.md) · [给 Agent 的安装指令](#交给-agent) · [用样片试跑](#自己运行) · [接自己的接口](docs/providers.md) · [如何拆片](docs/directing.md) · [English](docs/en.md)

## 交给 Agent

复制下面一段。远程部署时再告诉它你已经授权的 SSH 主机别名，密码、私钥和 API Key 都留在你自己的机器上。

```text
请在我指定的电脑或已授权的 SSH 主机部署 https://github.com/Jacksonfan000820/shot-remake 。
先读 README、AGENTS.md、SKILL.md。使用独立虚拟环境，检查 FFmpeg。先跑 doctor 和 demo，
把生成的 MP4 和双片对看页交给我。我没确认前不要上传画面、调用收费接口或开放公网端口。
请盘点当前会话能用的看图、生图、生成视频和审片工具，优先用现有能力。需要外接服务时只告诉我变量名。
保存一个叫“复刻”的操作。以后我发“复刻 + 视频链接”，先确认是否有同一工程可以续跑，
再按授权拆镜、写分镜、生成、剪辑和质检。交付新片、对看页、配文和待核项。不要自动发布。
```

如果 Agent 支持安装技能，可让它读取 [SKILL.md](SKILL.md)。以后只发链接的触发方式由你的 Agent 保存。仓库本身不监听聊天消息。

### 我需要准备什么

| 想做到哪一步 | 需要准备 |
| --- | --- |
| 看剪辑和对看页 | 装好本机依赖即可。demo 会画出两条原创动画 |
| 新角色和首尾图 | 让支持参考图编辑的 Agent 按 [工作指令](SKILL.md) 制作，或接自己的图片服务 |
| 动起来 | 提供独立视频，或接兼容的视频 API。要用关键帧时需支持首尾图 |
| 逐镜检查和返工 | 默认生成本地审片板。可交给 Agent、人工或已授权的视觉接口判断 |

**0.2 新功能**　角色参考图、连续镜头共用关键帧、两种本地配乐、逐镜审片、限次返工。试试 [红围巾小鸭分镜](examples/pond.plan.json)，把同一条参考片换成另一种演法。第一次用 Agent 请看 [五张图如何完成三镜](docs/native.md)。

## 自己运行

准备 Python 3.10+（推荐 3.12）、Git 和带 libx264、AAC 的 FFmpeg，确保能直接执行 `ffprobe`。下面以 macOS 或 Linux 为例。

```sh
git clone https://github.com/Jacksonfan000820/shot-remake.git
cd shot-remake
python3 -m venv .venv
. .venv/bin/activate
python -m pip install ".[links]"
shot-remake doctor
shot-remake demo --out runs/first
```

打开 `runs/first/review.html`，点第三张分镜卡，比较最后一跳。按空格播放，点声音按钮切换试听。第二次运行请换个目录名或省略 `--out`。只处理本地文件和直链时可用 `python -m pip install .`。安装后在其他目录也可使用 `shot-remake`。

**第一次试链接，直接用本仓库的原创短片。**

```sh
shot-remake run 'https://raw.githubusercontent.com/Jacksonfan000820/shot-remake/main/examples/seed.mp4' --local --out runs/link
```

这一步只下载指定视频并拆镜。打开 `runs/link/reference.jpg` 和 `reference.json` 看候选切点。没有网络时可以把链接换成 `examples/seed.mp4`。

**零密钥也能把刚才拆出的片子剪完。** 以下命令使用 demo 已经独立绘制的夜景镜头，仅适用于上面的种子样片。

```sh
cp examples/plan.json runs/link/plan.json
cp runs/first/clips/*.mp4 runs/link/clips/
shot-remake resume runs/link --local
```

## 从一条链接到成片

| 手头的工具 | 工作方式 |
| --- | --- |
| 只想看看怎么拆 | 带 `--local` 运行。得到切点、带时间戳的联系表、试听音频和分镜模板 |
| Agent 能看图或已经会生成视频 | 让它按模板写 `plan.json`，把新镜头按顺序放在 `clips/01.mp4`、`02.mp4` …，本地 `resume` 即可 |
| 只有视频 API | 由 Agent 填分镜，运行 `shot-remake resume 工程目录 --render` |
| 已有看图和视频 API | 配置兼容服务后运行下方命令，或在私人配置中分别授权自动看图和生成 |

```sh
# 确认有权处理这条视频，并且允许传送联系表和使用生成额度后执行
shot-remake run 'https://example.org/your-video.mp4' --vision --render
```

看图接口接收抽帧联系表和时长。视频接口接收分镜文字，可选接收自制首尾帧。默认关闭两种调用。使用纯文生视频时，按 [接口配置](docs/providers.md) 启用 `allow_frames` 和 `auto_render` 以后，日常命令可缩短成 `shot-remake run '链接'`。视频与看图服务可能计费。**不含密钥、模型或免费额度。**

## 希望从角色图开始生成

- **用 Agent 自带的绘图工具**　把 SKILL.md 交给它。Agent 声明本次可用工具后，CLI 给出下一步要做的事和每张图片的描述，Agent 自行调用生图工具，用 put 导入。仅安装 CLI 不会获得任何宿主绘图权限。见 [Agent 模式](docs/native.md)。
- **用自己的服务器**　[完整配置文件](config.full.example.json) 支持看图、图片生成与编辑、首尾帧视频、视觉复核。默认关闭所有服务开关。先按 [联跑指南](docs/automation.md) 单项测试。确认上传权限、服务费用和上限后，在本机启用对应开关。启用后，日常只需传一条链接。

```sh
# 以下代码块会使用外部服务，仅在已授权且完成配置后运行
shot-remake run 'https://example.org/your-video.mp4' --vision --images --render --score warm --audit-vision
```

自动重拍另行授权。在上面的命令后加 `--repair-once 1`，明确判退的服务镜头最多自动重做一镜、一轮。动手前会备份初剪。超过授权或只有不确定项时不自动重投。

## 交付目录

| 文件 | 用途 |
| --- | --- |
| `reference.mp4`、`reference.jpg`、`listen.wav` | 仅供本机参考。没有音轨时不产生试听文件 |
| `template.json`、`plan.json` | 初始切分建议与确认后的剧本，见[样例](examples/plan.json) |
| `next.json`、`art.json`、`keyframes/` | 当前步骤、绘图任务和自制角色与首尾图 |
| `audit.json`、`audit/`、`revisions/` | 逐镜判定、对照图、返工前的版本 |
| `clips/`、`jobs/` | 手工导入优先。生成任务按镜头和请求内容缓存 |
| `new.mp4`、`new.jpg`、`caption.txt` | H.264 + AAC 成片，新镜头速览，配文 |
| `review.html`、`report.json` | 同步对看、逐镜定位、解码帧数、变速、近静止和音轨提醒 |

远程主机上跑完，下载 `review.html`、`reference.mp4`、`new.mp4` 到同一个本地目录再打开。只分享新片时拿 `new.mp4` 即可。不要误发整个工程。

## 改一镜，不重跑整片

保留原工程，修改 `plan.json` 里那一镜的 `prompt`，再执行 `shot-remake resume 工程目录 --render`。替换手工素材则直接覆盖对应的 `clips/02.mp4`，用 `--local` 重剪。共享人物描述变化会使相关镜头全部失效。每次 `run` 都建新工程，**中断时用 resume**。相同请求已拿到任务号时优先查询，不明提交不盲目重试。详见[故障处理](docs/providers.md#续跑与故障)。

## 范围与限制

- 默认支持本地 MP4、MOV、WebM 和公开 HTTPS 视频直链。安装 links 扩展后可尝试公开 X 单帖、YouTube 单视频。能否解析取决于地区、平台和下载器。无法读取时请改用有授权的本地视频。没有登录、解锁或绕过限制功能。
- 面向单人使用的命令行工具。单份输入最多 256 MiB、约 0.5–120 秒，最多 24 镜。自动调用另有限额。只处理可信、获授权的素材。不要把命令包装成匿名公网下载站。
- 联系表会漏掉快速动作。看图模型没有听原声，脚本不会自动转写对白。带 --score warm 或 --score playful 可以按分镜生成本地器乐配乐，不调用模型。可用 `--music /path/to/music.wav` 混合独立授权的配乐。没有声音的镜头会补静音。
- 自动校验覆盖文件、分镜、时长与解码。人物是否一致、动作是否完成、音画和素材授权仍要人工确认。不会自动发布。

开发测试用 `python -m unittest discover -s tests -v`。测试用临时文件和本机模拟服务，覆盖图片依赖、两种视频协议、任务恢复、配乐、审片和单镜返工。具体服务请在授权后自行验证。

[MIT License](LICENSE) · 仓库所附示例可随代码使用。第三方素材与服务按各自授权使用。
