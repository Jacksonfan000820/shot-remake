# Shot Remake

Give a short reference video to your agent, design a new scene around the same storytelling device and compare both cuts side by side. Local CLI for Python 3.10+ and FFmpeg with ffprobe, libx264 and AAC.

![Two original procedural clips](demo.gif)

```sh
git clone https://github.com/Jacksonfan000820/shot-remake.git
cd shot-remake
python3 -m venv .venv
. .venv/bin/activate
python -m pip install ".[links]"
shot-remake doctor
shot-remake demo --out runs/first
```

Open `runs/first/review.html`. Both sample animations are drawn in code. No inference credentials or network calls are needed for the demo after installation.

Run `shot-remake run examples/seed.mp4 --local --out runs/test` to inspect the sample. You can also pass a public HTTPS video link or try a supported public post. Only use material you have permission to process. Check the contact sheet and original timing. Write plan.json following [the example](../examples/plan.json). Supply independent clips under clips/01.mp4, clips/02.mp4 and so on, then run `shot-remake resume runs/test --local`.

For an automated workflow, see [config.example.json](../config.example.json) and [API contracts](providers.md). Use a trusted local configuration under ~/.config/shot-remake/config.json. Put secrets in SHOT_VISION_KEY and SHOT_VIDEO_KEY. Explicitly allow sending a reference contact sheet with --vision and submitting potentially billable generation requests with --render. Generated video requests use text and optionally original keyframes. Use resume after interruption. Human review is required before publishing. No automatic posting.

The included tests exercise two video protocols against loopback fixtures. No commercial backend or credits are provided. Current interface and prompts are in Chinese.

[MIT](../LICENSE)

## Version 0.2

Check the capabilities your host actually provides. Set SHOT_AGENT_TOOLS to a comma-separated subset of vision,image,video,audit. Run `shot-remake doctor --json` to see routing and local prerequisites. The agent can follow art.json and use `shot-remake put PROJECT character /path/to/image.png` to supply its own artwork. It must run the host tools itself. See [agent guide](native.md) and [a three-shot example](../examples/pond.plan.json).

[Full configuration](../config.full.example.json) also supports --images for external generation and reference editing, --score warm or playful for local music and --audit-vision for sending new shot boards to a vision model. Authorize each API before use. --repair-once 1 allows a single resubmission of one rejected generated shot and another review. Uncertain results always require a human. Without explicit authorization, local audit produces review boards, no model verdict.
