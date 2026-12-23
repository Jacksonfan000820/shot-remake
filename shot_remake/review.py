"""Static, portable review. No server, injected HTML, remote fonts or tracking."""

from html import escape

from .core import FPS


def review(folder, plan, report, demo=False, audit=None):
    rows = []
    for row, t in zip(plan["shots"], report["timeline"]):
        start = t["start_frame"] / FPS
        mark = ""
        if audit:
            item = audit["shots"][t["shot"] - 1]
            tag = {"pass": "通过", "rework": "建议返工", "uncertain": "待确认"}[item["status"]]
            mark = (
                "<small>"
                + tag
                + "</small>"
                + "".join(
                    "<span>" + escape(item[k]) + "</span>"
                    for k in ("identity", "action", "fix")
                    if item[k]
                )
            )
        rows.append(f"""<button class="shot" data-t="{start:.5f}">
        <small>{t["shot"]:02} &nbsp; / &nbsp; {start:05.2f}s</small>
        <b>{escape(row["beat"])}</b><span>{escape(row["check"])}</span>{mark}</button>""")
    flags = "".join("<p>↳ " + escape(s) + "</p>" for s in report["warnings"])
    if audit:
        origin = {
            "offline": "本机已抽帧，等你看片",
            "manual": "人工审片记录",
            "vision": "视觉模型抽帧建议，需完整复核",
        }[audit["source"]]
        flags = "<p>" + origin + "</p>" + flags
    title = "离线样片 · 程序绘制" if demo else "新片 · 待审"
    page = f"""<!doctype html><html lang="zh"><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; media-src 'self' file:; img-src 'self' file:; style-src 'unsafe-inline'; script-src 'unsafe-inline'">
<title>Shot Remake / 对看</title><style>
*{{box-sizing:border-box}}body{{background:#101414;color:#f2f5ee;font:16px/1.6 system-ui,sans-serif;margin:0 auto;max-width:1320px;padding:3vw}}
header,.bar,.pair{{display:flex;align-items:center;justify-content:space-between;gap:12px}}
header{{border-bottom:1px solid #374140;padding-bottom:14px;flex-wrap:wrap}}header b,small,time,label{{font:600 13px/1.6 ui-monospace,monospace;letter-spacing:.06em;color:#96ddd0}}
h1{{font-size:clamp(22px,2.3vw,34px);line-height:1.4;max-width:36em;margin:24px 0}}
figure{{margin:0;min-width:0;flex:1}}video{{display:block;background:#080b0c;object-fit:contain;width:100%;height:min(32vw,50vh);border-radius:12px}}figcaption{{margin-bottom:8px}}
button{{color:inherit;font:inherit;border:1px solid #394343;background:#1b2223;border-radius:10px;padding:9px 16px;cursor:pointer}}button:focus-visible,button:hover{{border-color:#b1e7db}}
.bar{{margin:18px 0;flex-wrap:wrap}}#play{{background:#9de5d2;color:#0b1814;font-weight:700}}input{{flex:1;min-width:110px;accent-color:#9de5d2}}
.shots{{display:grid;grid-template-columns:repeat(auto-fit,minmax(210px,1fr));gap:12px}}
.shot{{text-align:left;display:flex;flex-direction:column;align-items:flex-start;gap:.55em;padding:17px;overflow-wrap:anywhere}}
.shot.on{{background:#17302e;border-color:#9de5d2}}.shot span,p{{color:#bac7c4;font-size:14px}}aside p{{color:#ffd09a}}details{{margin-top:24px}}summary{{cursor:pointer}}
@media(max-width:680px){{.pair{{flex-direction:column;align-items:stretch}}video{{height:min(50vw,30vh)}}.bar input{{order:5;flex-basis:100%}}}}
</style><header><b>SHOT REMAKE　/　对看</b><small>{report["duration"]:.2f}s　 {report["width"]} × {report["height"]}　 {FPS} fps</small></header>
<h1>{escape(plan["hook"])}</h1>
<div class="pair"><figure><figcaption>参考片</figcaption><video id="ref" muted playsinline preload="auto" src="reference.mp4"></video></figure>
<figure><figcaption>{title}</figcaption><video id="cut" playsinline preload="auto" src="new.mp4"></video></figure></div>
<div class="bar"><button id="play">播放</button><button id="sound">听新片</button>
<input aria-label="定位" type="range" min="0" step="0.01" max="{report["duration"]}" value="0"><time>0.00 s</time></div>
<div class="shots">{"".join(rows)}</div><aside>{flags}</aside>
<details open><summary>导演笔记</summary><p>保留　{escape(plan["keep"])}</p>
<p>新设计　{escape(plan["change"])}</p><p>片尾　{escape(plan["payoff"])}</p></details>
<p id="msg">空格播放或暂停，左右键微调。点分镜回看动作，确认视线、声音与收尾。页面仅在本地运行。</p>"""
    page += """<script>
const q=s=>document.querySelector(s),ref=q('#ref'),cut=q('#cut'),slider=q('input'),play=q('#play'),sound=q('#sound'),msg=q('#msg');
const buttons=[...document.querySelectorAll('.shot')];
function seek(t){t=Math.min(+slider.max,Math.max(0,t));ref.currentTime=t;cut.currentTime=t;update()}
function update(){let t=cut.currentTime;slider.value=t;q('time').textContent=t.toFixed(2)+' s';
let current=buttons.filter(b=>+b.dataset.t<=t+.002).pop();buttons.forEach(b=>b.classList.toggle('on',current===b))}
function stop(){ref.pause();cut.pause();play.textContent='播放'}
async function toggle(){if(!cut.paused){stop();return}if(cut.ended||cut.currentTime>=+slider.max-.02)seek(0);
try{await Promise.all([ref.play(),cut.play()]);play.textContent='暂停'}catch{stop();msg.textContent='无法播放。请检查同目录文件或直接打开两个 MP4。'}}
cut.ontimeupdate=()=>{if(!cut.paused&&Math.abs(ref.currentTime-cut.currentTime)>.11&&!ref.seeking)ref.currentTime=cut.currentTime;update()};
cut.onended=stop;play.onclick=toggle;slider.oninput=()=>seek(+slider.value);
buttons.forEach(b=>b.onclick=()=>seek(+b.dataset.t));
let mode=0;sound.onclick=()=>{mode=(mode+1)%3;ref.muted=mode!==1;cut.muted=mode!==0;sound.textContent=['听新片','听参考','静音'][mode]};
document.onkeydown=e=>{if(['INPUT','BUTTON'].includes(e.target.tagName))return;
if(e.code==='Space'){e.preventDefault();toggle()}if(e.key==='ArrowRight'||e.key==='ArrowLeft'){stop();seek(cut.currentTime+(e.key==='ArrowRight'?1:-1)/24)}};update();
</script></html>"""
    (folder / "review.html").write_text(page, encoding="utf-8")
