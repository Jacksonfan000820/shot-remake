---
name: shot-remake
description: 用户发送“复刻 + 视频链接”、本地短片或要求按创意重拍、改一镜、恢复任务时使用。通过 Shot Remake 拆镜、独立改编、生成、剪辑及审片。
---

先确认已安装 shot-remake，若未安装，按同仓库 README.md 与 AGENTS.md 在独立环境部署。工作区内保留工程路径。无需公网端口。仅处理有权使用的媒体。

- 读本仓库的 AGENTS.md。调用 `shot-remake doctor`。没有外发画面或额度授权时始终传 `--local`。密钥只通过用户环境变量提供。
- 首次用 `shot-remake run '链接或文件'`，中断或改稿用 `shot-remake resume 工程目录`。用参数数组传入来源。不要重复提交旧任务。
- 如由你拆片，请查 docs/directing.md。看真实首尾、接镜与参考联系表，依据可验证的动作填写 plan.json。内置看图和生成需要各自授权，详情见 docs/providers.md。
- 逐镜复看，并打开新片检查整段。报告仅代表技术核验。按 AGENTS.md 交付，未生成视频时明确当前阶段。禁止擅自发帖。
