# 让 Agent 接手画面

一次安装后，用户可以只给 Agent 发“复刻”加一条链接。需要宿主支持保存技能或长期指令，并能访问工程目录。CLI 不在后台常驻。装到远程主机时，本地 Agent 仍需具备读写远程工程的能力。

## 三种运行方式

| 方式 | 角色和首尾图 | 新视频 | 怎么选 |
| --- | --- | --- | --- |
| Codex 加本机工具 | 确认当前会话有内置看图和生图工具后，按技能调用 | Agent 可用的视频工具或你自己的接口 | 希望复用现有工具 |
| 通用 Agent | 任何能用参考图继续画的 Agent，按 art.json 交接 | 独立生成的 clips 或服务 | 宿主支持读写文件和执行命令 |
| 自己的服务器 | 配置 image 和 vision 服务 | 开启首尾帧的 jobs 协议 | 需要用一条命令跑完 |

### Agent 操作例子

把 [SKILL.md](../SKILL.md) 交给 Agent。有独立技能目录的宿主可将整个仓库作为技能目录，保持文档相对路径。请让 Agent 先核对工具。普通 Python 进程无法知道聊天窗口开放了哪些原生工具。CLI 读取 Agent 明确声明的能力、本机依赖、配置和变量是否存在，绝不凭可执行文件名称猜测模型权限。

```sh
# 仅示意，按本次实际可用的能力填写
export SHOT_AGENT_TOOLS=vision,image,audit
shot-remake doctor --json
shot-remake run examples/seed.mp4 --out runs/pond --local
cp examples/pond.plan.json runs/pond/plan.json
shot-remake resume runs/pond --local
```

接下来读 `runs/pond/art.json`。这份示例让同一只小鸭连续跳三次。第二镜首帧直接衔接第一镜尾帧，第三镜同理。只需要一张角色图、一张开场和三张落地画面。生成时只把自制图片传给下一次绘图工具。手工给图也可以，下面的路径替换为你刚刚生成的真实文件。

```sh
shot-remake put runs/pond character /path/to/character.png
shot-remake put runs/pond 01-first /path/to/start.png
shot-remake put runs/pond 01-last /path/to/landing1.png
shot-remake put runs/pond 02-last /path/to/landing2.png
shot-remake put runs/pond 03-last /path/to/finale.png
```

put 验证输入、转为 JPEG 并更新衔接帧。原图不改。再次替换同一个画位需加 --replace。手工放入的图优先保存，不会被付费调用自动覆盖。改人物参考后要同步检查已导入的手工画面。无论生图由谁完成，新镜头都需要能接收首尾帧的服务，或直接使用 Agent 生成的视频。

```sh
# 选择一种方式。使用服务前请先核对配置、权限及额度
shot-remake resume runs/pond --render --score playful
# 已有三个独立视频，放入 runs/pond/clips/ 后可纯本地剪辑
shot-remake resume runs/pond --local --score playful
```

### 权限和路线

- 只在相应命令明确带上 --vision、--images、--render、--audit-vision，或打开个人配置里的相应开关时，才会使用服务。
- 已声明的 Agent 工具优先于自动配置。单次显式传入的 API 选项优先于 Agent 声明。--local 禁用所有模型服务，仍可从给定的 URL 下载指定视频。
- `vision` 指看图和规划，`image` 指能创作及参考图编辑，`video` 指生成短片，`audit` 指能复核镜头。能力声明仅指导交接，不等于 CLI 已经调用了宿主的工具。Agent 需继续执行任务，直到输出可审的新片或遇到明确的阻塞。
- 每次成功运行 run 或 resume 后，`next.json` 中 stage 取 plan、images、video 或 review。前面三个状态都还没有交付新片。put 会更新 art.json。非零退出时旧文件可能仍在，先看本次错误，保留原工程。
- 无法生成视频时仍能交付分镜和画面任务清单。视频 API 只有文生视频能力时，请勿授权自动生图联跑。可单独用文字生成，但不能承诺跨镜角色相同。
