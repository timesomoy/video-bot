"""
avx_motion_html.py - turns a STORYBOARD (JSON) plus the voice timings into ONE html page whose whole animation is a pure
function of time:  seek(t).  Chrome screenshots it frame by frame (deterministic, no timers, no dropped frames).

Look (like the reference video): paper-grain background, mono labels, big grotesk titles with a serif-italic accent word,
brutalist browser windows (thick border, hard shadow) that fill with animated rows, numbered step badges, a checklist bar,
rotated stickers, and bottom caption pills with the spoken word highlighted.

Canvas: 360 x 640 CSS px (rendered at 2x = 720x1280).
"""
import html
import json
import re

THEMES = {
    "paper": dict(bg="#e8e5de", ink="#111111", muted="#6d695f", card="#ffffff", line="#111111", accent="#e5341d", accent2="#2f64f0", ok="#1f9d55", warn="#ffd23f", grain=".07"),
    "dark": dict(bg="#101216", ink="#f4f4f2", muted="#9b9b95", card="#1b1e25", line="#f4f4f2", accent="#ff5a44", accent2="#5b8cff", ok="#3ddc84", warn="#ffd23f", grain=".05"),
    "mint": dict(bg="#d9f3e8", ink="#0b3a30", muted="#4c7a6d", card="#ffffff", line="#0b3a30", accent="#0e8c6e", accent2="#2f64f0", ok="#0e8c6e", warn="#ffd23f", grain=".05"),
    "sunset": dict(bg="#ffe2d2", ink="#35102c", muted="#8a5a75", card="#fffaf6", line="#35102c", accent="#d6336c", accent2="#6b3fd1", ok="#1f9d55", warn="#ffd23f", grain=".05"),
}

CSS = """
@font-face{font-family:'AVInter';src:url('fonts/Inter-ExtraBold.otf');font-weight:800}
@font-face{font-family:'AVPoppins';src:url('fonts/Poppins-Bold.ttf');font-weight:700}
@font-face{font-family:'AVLora';src:url('fonts/Lora-Variable.ttf');font-weight:400 700}
*{box-sizing:border-box;margin:0;padding:0}
html,body{width:360px;height:640px;overflow:hidden;background:var(--bg)}
body{position:relative;font-family:'AVInter','Noto Sans Devanagari','Noto Sans Bengali',Inter,'Segoe UI',sans-serif;font-weight:800;color:var(--ink)}
#bg{position:absolute;inset:0;background:var(--bg)}
#grain{position:absolute;inset:0;opacity:var(--grain);mix-blend-mode:multiply;pointer-events:none;z-index:50}
.scene{position:absolute;inset:0;display:none}
.mono{font-family:'DejaVu Sans Mono','Noto Sans Mono',ui-monospace,monospace;font-weight:700}
.label{position:absolute;top:12px;left:0;right:0;text-align:center;font-size:7.5px;letter-spacing:.14em;text-transform:uppercase;color:var(--muted)}
.title{position:absolute;left:18px;right:18px;text-align:center;line-height:1.02;text-transform:uppercase;letter-spacing:-.01em}
.title .ln{display:block;overflow:hidden}
.title .acc{font-family:'AVLora',Georgia,serif;font-style:italic;font-weight:600;text-transform:none;color:var(--accent);letter-spacing:0}
.sub{position:absolute;left:18px;right:18px;text-align:center;font-size:8px;letter-spacing:.12em;text-transform:uppercase;color:var(--muted)}
.badge{position:absolute;width:30px;height:30px;border-radius:50%;background:var(--accent);color:#fff;border:2px solid var(--line);box-shadow:2px 2px 0 var(--line);display:flex;align-items:center;justify-content:center;font-size:15px}
.win{position:absolute;left:22px;right:22px;background:var(--card);border:2px solid var(--line);border-radius:9px;box-shadow:4px 4px 0 var(--line);overflow:hidden}
.bar{height:20px;border-bottom:2px solid var(--line);display:flex;align-items:center;gap:4px;padding:0 7px;background:var(--bg)}
.dot{width:5px;height:5px;border-radius:50%;background:var(--line);opacity:.85}
.url{flex:1;margin:0 4px;height:11px;border:1.5px solid var(--line);border-radius:6px;background:var(--card);font-size:5.6px;line-height:9px;padding:0 5px;overflow:hidden;white-space:nowrap;color:var(--muted)}
.tag{font-size:5.6px;letter-spacing:.08em;padding:1px 6px;border:1.5px solid var(--line);border-radius:6px;background:var(--accent2);color:#fff;white-space:nowrap}
.body{padding:9px 10px;display:flex;flex-direction:column;gap:7px}
.r{display:block}
.r-input .lab{font-size:6.2px;letter-spacing:.1em;text-transform:uppercase;color:var(--muted);margin-bottom:3px}
.r-input .row{display:flex;gap:6px;align-items:center}
.field{flex:1;height:22px;border:2px solid var(--line);border-radius:6px;background:var(--card);font-size:8.4px;line-height:18px;padding:0 6px;white-space:nowrap;overflow:hidden}
.field i{display:inline-block;width:1px;height:9px;background:var(--ink);margin-left:1px;vertical-align:middle}
.btn{height:20px;padding:0 8px;border:2px solid var(--line);border-radius:6px;background:var(--accent);color:#fff;font-size:7px;line-height:16px;white-space:nowrap}
.btn.big{height:34px;line-height:30px;font-size:15px;padding:0 20px;border-radius:9px;box-shadow:3px 3px 0 var(--line)}
.r-status{display:flex;align-items:center;gap:7px}
.chip{border:2px solid var(--line);border-radius:6px;padding:2px 7px;font-size:7px;background:var(--ok);color:#fff;white-space:nowrap}
.chip.bad{background:var(--accent)}
.prog{flex:1;height:8px;border:2px solid var(--line);border-radius:5px;background:var(--card);overflow:hidden}
.prog b{display:block;height:100%;width:0;background:var(--accent2)}
.r-code{background:#14161b;color:#d8f5c8;border-radius:6px;padding:8px 9px;font-size:7.8px;line-height:1.55;white-space:pre;overflow:hidden;font-weight:700}
.r-code .c{color:#7a8aa0}
.r-banner{background:var(--accent);color:#fff;border:2px solid var(--line);border-radius:6px;padding:6px 8px;text-align:center;font-size:9.5px;letter-spacing:.02em;text-transform:uppercase}
.r-banner.warn{background:var(--warn);color:#111}
.r-list{display:flex;flex-direction:column;gap:5px}
.r-list .it{display:flex;align-items:center;gap:7px;font-size:9.4px}
.r-list .bx{width:13px;height:13px;border:2px solid var(--line);border-radius:3px;display:flex;align-items:center;justify-content:center;font-size:9px;background:var(--card);color:#fff}
.r-list .bx.on{background:var(--ok)}
.r-list .bx.off{background:var(--accent)}
.r-cards{display:flex;gap:6px;justify-content:center}
.card{flex:1;min-width:0;border:2px solid var(--line);border-radius:7px;background:var(--bg);text-align:center;padding:6px 3px;font-size:7px}
.card .em{font-size:17px;display:block;margin-bottom:2px;font-weight:400}
.r-icons{display:flex;gap:9px;justify-content:center}
.ic{width:34px;height:34px;border:2px solid var(--line);border-radius:9px;background:var(--card);box-shadow:2px 2px 0 var(--line);display:flex;align-items:center;justify-content:center;font-size:17px;font-weight:400}
.r-text{font-size:9px;line-height:1.4;font-weight:700}
.r-tree{position:relative;height:96px}
.node{position:absolute;border:2px solid var(--line);border-radius:6px;background:var(--card);font-size:7.2px;padding:2px 6px;white-space:nowrap;translate:-50% 0;text-align:center}
.node.root{background:var(--accent);color:#fff}
.r-tree svg{position:absolute;inset:0;overflow:visible}
.r-tree path{fill:none;stroke:var(--line);stroke-width:2;vector-effect:non-scaling-stroke}
.sticker{position:absolute;padding:4px 9px;border:2px solid var(--line);border-radius:6px;background:var(--warn);color:#111;font-size:9px;letter-spacing:.03em;box-shadow:2px 2px 0 var(--line);white-space:nowrap;text-transform:uppercase;z-index:8}
.sticker.red{background:var(--accent);color:#fff}
.stat{position:absolute;left:0;right:0;text-align:center;font-size:92px;line-height:1;letter-spacing:-.03em;color:var(--accent)}
.statcap{position:absolute;left:30px;right:30px;text-align:center;font-size:15px;line-height:1.15;text-transform:uppercase}
.cmp{position:absolute;top:128px;left:16px;right:16px;display:flex;gap:10px}
.cmp .col{flex:1;border:2px solid var(--line);border-radius:9px;background:var(--card);box-shadow:3px 3px 0 var(--line);overflow:hidden}
.cmp .hd{padding:6px 4px;text-align:center;font-size:9px;letter-spacing:.06em;color:#fff;background:var(--accent);border-bottom:2px solid var(--line)}
.cmp .col.good .hd{background:var(--ok)}
.cmp .bd{padding:9px 8px;display:flex;flex-direction:column;gap:7px;font-size:8px}
.cmp .it{display:flex;gap:5px;align-items:flex-start;line-height:1.2}
.steps{position:absolute;left:0;right:0;top:536px;display:flex;align-items:center;justify-content:center;gap:5px}
.steps .tx{font-size:6px;letter-spacing:.14em;color:var(--muted);margin-right:4px}
.steps .sq{width:15px;height:15px;border:2px solid var(--line);border-radius:4px;background:var(--card);font-size:7.5px;display:flex;align-items:center;justify-content:center}
.steps .sq.done{background:var(--ink);color:var(--bg)}
.steps .sq.cur{background:var(--accent);color:#fff}
.cap{position:absolute;left:0;right:0;top:572px;display:flex;justify-content:center;z-index:20}
.cap span.p{display:inline-block;max-width:330px;border:2px solid var(--line);border-radius:9px;background:var(--card);box-shadow:3px 3px 0 var(--line);padding:6px 11px;font-size:13.5px;line-height:1.15;white-space:nowrap;letter-spacing:-.005em}
.cap .hl{color:var(--accent)}
.cta{position:absolute;left:0;right:0;display:flex;justify-content:center}
.linkpill{position:absolute;left:34px;right:34px;border:2px solid var(--line);border-radius:7px;background:var(--card);font-size:7.5px;padding:5px 8px;display:flex;justify-content:space-between;align-items:center}
.linkpill b{background:var(--ok);color:#fff;border-radius:4px;padding:1px 5px;font-size:6.5px}
"""

JS = r"""
const E=(t,a,b)=>Math.min(1,Math.max(0,(t-a)/Math.max(1e-6,b-a)));
const easeOut=x=>1-Math.pow(1-x,3);
const easeBack=x=>{const c=1.70158;return 1+(c+1)*Math.pow(x-1,3)+c*Math.pow(x-1,2)};
function seek(t){
  for(const sc of SCENES){document.getElementById(sc.id).style.display=(t>=sc.t0&&t<sc.t1)?'block':'none';}
  for(const el of document.querySelectorAll('[data-at]')){
    const sc=el.closest('.scene'); if(sc.style.display==='none') continue;
    const at=+el.dataset.at, dur=+(el.dataset.dur||0.45), kind=el.dataset.anim||'up', t1=+sc.dataset.t1, t0=+sc.dataset.t0;
    const raw=E(t,at,at+dur), p=easeOut(raw), out=1-E(t,t1-0.22,t1)*(t1-t0>0.5?1:0);
    const rot=el.dataset.rot?+el.dataset.rot:0;
    if(kind==='fade'){el.style.opacity=p*out;}
    else if(kind==='up'){el.style.opacity=p*out;el.style.transform='translateY('+((1-p)*14)+'px)';}
    else if(kind==='pop'){const b=easeBack(raw);el.style.opacity=Math.min(1,raw*3)*out;el.style.transform='rotate('+rot+'deg) scale('+(0.5+0.5*b)+')';}
    else if(kind==='reveal'){el.style.opacity=out;el.style.transform='translateY('+((1-p)*100)+'%)';}
    else if(kind==='win'){const b=easeBack(raw);el.style.opacity=Math.min(1,raw*3)*out;el.style.transform='translateY('+((1-p)*26)+'px) scale('+(0.94+0.06*b)+')';}
    else if(kind==='type'){const s=el.dataset.text||'';const n=Math.floor(p*s.length);el.style.opacity=out;
      const tgt=el.querySelector('.typed');tgt.textContent=s.slice(0,n);const c=el.querySelector('i');if(c)c.style.opacity=(raw<1||Math.floor(t*2)%2===0)?1:0;}
    else if(kind==='bar'){el.style.opacity=p*out;el.style.transform='translateY('+((1-p)*10)+'px)';const b=el.querySelector('.prog b');if(b)b.style.width=(easeOut(E(t,at+0.15,at+dur+0.9))*(+el.dataset.to||100))+'%';}
    else if(kind==='lines'){const L=(el.dataset.lines||'').split('\u2016');const n=Math.ceil(p*L.length);el.style.opacity=p>0?out:0;el.querySelector('.cd').innerHTML=L.slice(0,n).join('\n');}
    else if(kind==='count'){el.style.opacity=Math.min(1,raw*4)*out;el.textContent=(el.dataset.pre||'')+Math.round(p*(+el.dataset.to||0))+(el.dataset.suf||'');el.style.transform='scale('+(0.9+0.1*easeBack(raw))+')';}
    else if(kind==='draw'){el.style.opacity=out;el.querySelectorAll('path').forEach(pa=>{const l=pa.getTotalLength();pa.style.strokeDasharray=l;pa.style.strokeDashoffset=(1-p)*l;});}
    else if(kind==='check'){const b=easeBack(raw);el.style.opacity=out;el.style.transform='scale('+(0.2+0.8*b)+')';el.style.visibility=raw>0?'visible':'hidden';}
  }
  // captions
  const cap=document.getElementById('cap');let page=null;
  for(const c of CAPS){if(t>=c.t0&&t<c.t1){page=c;break;}}
  if(page){let h='';for(let i=0;i<page.w.length;i++){const on=(t>=page.s[i]&&t<page.e[i]);h+=(i?' ':'')+(on?'<span class="hl">'+page.w[i]+'</span>':page.w[i]);}
    cap.innerHTML='<span class="p">'+h+'</span>';cap.style.opacity=1;}else{cap.innerHTML='';}
}
"""


def esc(s):
    return html.escape(str(s), quote=True)


def _title_html(title, at):
    """title: list of lines; a word wrapped in *stars* becomes the italic accent word."""
    lines = title if isinstance(title, list) else [str(title)]
    out = []
    for k, ln in enumerate(lines):
        t = esc(ln)
        t = re.sub(r"\*(.+?)\*", r'<span class="acc">\1</span>', t)
        out.append(f'<span class="ln"><span class="rv" data-anim="reveal" data-at="{at + 0.12 * k:.2f}" data-dur="0.5" style="display:inline-block">{t}</span></span>')
    return "".join(out)


def _rows_html(rows, t_rows, cue_times):
    """Render window rows. t_rows[k] = appear time of row k."""
    out = []
    for k, r in enumerate(rows):
        at = f"{t_rows[k]:.2f}"
        kind = r.get("kind", "text")
        if kind == "input":
            btn = f'<div class="btn">{esc(r["button"])}</div>' if r.get("button") else ""
            out.append(f'<div class="r r-input" data-anim="type" data-at="{at}" data-dur="1.1" data-text="{esc(r.get("text", ""))}">'
                       f'<div class="lab mono">{esc(r.get("label", ""))}</div><div class="row"><div class="field mono"><span class="typed"></span><i></i></div>{btn}</div></div>')
        elif kind == "status":
            bar = r.get("bar")
            inner = (f'<div class="prog"><b></b></div>' if bar else "") + f'<div class="chip{"" if r.get("ok", True) else " bad"} mono">{esc(r.get("text", ""))}</div>'
            out.append(f'<div class="r r-status" data-anim="bar" data-at="{at}" data-dur="0.5" data-to="{int(bar or 0)}">{inner}</div>')
        elif kind == "code":
            lines = [re.sub(r"^(#.*)$", r'<span class="c">\1</span>', esc(x)) for x in (r.get("lines") or [])[:7]]
            out.append(f'<div class="r r-code mono" data-anim="lines" data-at="{at}" data-dur="{0.35 * max(1, len(lines)):.2f}" data-lines="{"\u2016".join(lines).replace(chr(34), "&quot;")}"><div class="cd"></div></div>')
        elif kind == "banner":
            out.append(f'<div class="r r-banner{" warn" if r.get("warn") else ""}" data-anim="win" data-at="{at}" data-dur="0.5">{esc(r.get("text", ""))}</div>')
        elif kind == "list":
            items = (r.get("items") or [])[:5]
            mode = r.get("mode", "check")
            its = "".join(f'<div class="it" data-anim="up" data-at="{t_rows[k] + 0.28 * j:.2f}" data-dur="0.35"><span class="bx {"on" if mode == "check" else "off"}">{"✓" if mode == "check" else "✗"}</span><span>{esc(x)}</span></div>' for j, x in enumerate(items))
            out.append(f'<div class="r r-list">{its}</div>')
        elif kind == "cards":
            cs = "".join(f'<div class="card" data-anim="pop" data-at="{t_rows[k] + 0.18 * j:.2f}" data-dur="0.45"><span class="em">{esc(c.get("emoji", "⭐"))}</span>{esc(c.get("text", ""))}</div>' for j, c in enumerate((r.get("cards") or [])[:4]))
            out.append(f'<div class="r r-cards">{cs}</div>')
        elif kind == "icons":
            cs = "".join(f'<div style="text-align:center"><div class="ic" data-anim="pop" data-at="{t_rows[k] + 0.2 * j:.2f}" data-dur="0.45">{esc(c.get("emoji", "✦"))}</div></div>' for j, c in enumerate((r.get("icons") or [])[:4]))
            out.append(f'<div class="r r-icons">{cs}</div>')
        elif kind == "tree":
            kids = (r.get("children") or [])[:4]
            root = esc(r.get("root", "HOME"))
            n = max(1, len(kids))
            parts = [f'<div class="node root" style="left:50%;top:2px" data-anim="pop" data-at="{at}" data-dur="0.4">{root}</div>']
            paths = []
            for j, kid in enumerate(kids):
                x = (j + 0.5) / n * 100
                parts.append(f'<div class="node" style="left:{x:.1f}%;top:66px" data-anim="pop" data-at="{t_rows[k] + 0.3 + 0.2 * j:.2f}" data-dur="0.4">{esc(kid)}</div>')
                paths.append(f'<path d="M 50 22 L 50 44 L {x:.1f} 44 L {x:.1f} 64" />')
            svg = (f'<svg viewBox="0 0 100 96" preserveAspectRatio="none" width="100%" height="96" data-anim="draw" data-at="{t_rows[k] + 0.2:.2f}" data-dur="0.8">'
                   + "".join(paths) + "</svg>")
            out.append(f'<div class="r r-tree">{svg}{"".join(parts)}</div>')
        else:
            out.append(f'<div class="r r-text" data-anim="up" data-at="{at}" data-dur="0.45">{esc(r.get("text", ""))}</div>')
    return "".join(out)


def _window(win, top, t0, t_rows, tag=None, height=None):
    url = esc((win or {}).get("url", ""))
    tg = f'<span class="tag mono">{esc((win or {}).get("tag"))}</span>' if (win or {}).get("tag") else ""
    rows = _rows_html((win or {}).get("rows", []), t_rows, None)
    st = f"top:{top}px" + (f";height:{height}px" if height else "")
    return (f'<div class="win" style="{st}" data-anim="win" data-at="{t0:.2f}" data-dur="0.55">'
            f'<div class="bar"><span class="dot"></span><span class="dot"></span><span class="dot"></span><span class="url mono">{url}</span>{tg}</div>'
            f'<div class="body">{rows}</div></div>')


def _steps_bar(n_total, cur, at):
    sq = "".join(f'<div class="sq mono {"done" if i + 1 < cur else ("cur" if i + 1 == cur else "")}" data-anim="pop" data-at="{at + 0.05 * i:.2f}" data-dur="0.3">{"✓" if i + 1 < cur else i + 1}</div>' for i in range(n_total))
    return f'<div class="steps"><span class="tx mono">CHECKLIST</span>{sq}</div>'


def _cue_time(word, words, default):
    """Absolute time of the first narration word that matches `word` (case/punct-insensitive), else default."""
    w = re.sub(r"[^\w]", "", str(word or "").lower())
    if not w:
        return default
    for tx, s, e in words:
        if re.sub(r"[^\w]", "", tx.lower()).startswith(w[:5]):
            return s
    return default


def scene_html(i, sc, t0, t1, v0, words, n_steps):
    """words: [(text, abs_start, abs_end)] of the narration of this scene (absolute video time)."""
    typ = sc.get("type", "step")
    D = t1 - v0
    parts = []
    label = esc(sc.get("label", ""))
    parts.append(f'<div class="label mono" data-anim="fade" data-at="{t0 + 0.05:.2f}" data-dur="0.4">{label}</div>')
    rows = (sc.get("window") or {}).get("rows", [])
    # row appear times: spread over the narration, snapped to cue words when the storyboard gives them
    base0 = t0 + 0.95
    span = max(0.6, (v0 + D * 0.78) - base0)
    t_rows = []
    for k, r in enumerate(rows):
        default = base0 + span * (k / max(1, len(rows)))
        t_rows.append(max(base0 - 0.3, _cue_time(r.get("cue"), words, default)) if r.get("cue") else default)
    if typ == "hook":
        parts.append(f'<div class="title" style="top:110px;font-size:{sc.get("size", 44)}px">{_title_html(sc.get("title", ["HELLO"]), t0 + 0.15)}</div>')
        parts.append(_window(sc.get("window"), 318, t0 + 0.8, t_rows or [t0 + 1.2]))
    elif typ == "stat":
        num = re.sub(r"[^\d.]", "", str(sc.get("number", "90"))) or "0"
        pre, suf = ("", "%") if "%" in str(sc.get("number", "")) else ("", "")
        pre = str(sc.get("prefix", "")) or pre
        suf = str(sc.get("suffix", "")) or suf
        parts.append(f'<div class="stat" style="top:150px" data-anim="count" data-at="{t0 + 0.3:.2f}" data-dur="1.0" data-to="{num}" data-pre="{esc(pre)}" data-suf="{esc(suf)}">0</div>')
        parts.append(f'<div class="statcap" style="top:268px" data-anim="up" data-at="{t0 + 0.9:.2f}" data-dur="0.5">{esc(sc.get("caption", ""))}</div>')
        if rows:
            parts.append(_window(sc.get("window"), 350, t0 + 1.3, t_rows))
    elif typ == "compare":
        L, R = sc.get("left", {}), sc.get("right", {})
        def col(c, good):
            its = "".join(f'<div class="it" data-anim="up" data-at="{t0 + 1.0 + 0.45 * j + (0.25 if good else 0):.2f}" data-dur="0.4"><span>{"✓" if good else "✗"}</span><span>{esc(x)}</span></div>' for j, x in enumerate((c.get("items") or [])[:4]))
            return f'<div class="col{" good" if good else ""}" data-anim="win" data-at="{t0 + (0.55 if good else 0.35):.2f}" data-dur="0.5"><div class="hd mono">{esc(c.get("title", "GOOD" if good else "BAD"))}</div><div class="bd">{its}</div></div>'
        parts.append(f'<div class="title" style="top:56px;font-size:21px">{_title_html(sc.get("title", [""]), t0 + 0.1)}</div>')
        parts.append(f'<div class="cmp">{col(L, False)}{col(R, True)}</div>')
    elif typ == "recap":
        items = (sc.get("items") or [])[:6]
        parts.append(f'<div class="title" style="top:50px;font-size:21px">{_title_html(sc.get("title", ["POORI *CHECKLIST*"]), t0 + 0.1)}</div>')
        its = "".join(f'<div class="it" data-anim="up" data-at="{t0 + 0.9 + 0.42 * j:.2f}" data-dur="0.35"><span class="bx on">✓</span><span>{esc(x)}</span></div>' for j, x in enumerate(items))
        parts.append(f'<div class="win" style="top:112px" data-anim="win" data-at="{t0 + 0.5:.2f}" data-dur="0.5"><div class="bar"><span class="dot"></span><span class="dot"></span><span class="dot"></span><span class="url mono">checklist</span></div><div class="body"><div class="r r-list">{its}</div></div></div>')
        parts.append(f'<div class="cta" style="top:{max(380, 140 + 30 * len(items) + 60)}px" data-anim="pop" data-at="{t0 + 1.2 + 0.42 * len(items):.2f}" data-dur="0.5"><div class="btn big mono">{esc(sc.get("cta", "FOLLOW FOR MORE"))}</div></div>')
        if sc.get("link"):
            parts.append(f'<div class="linkpill mono" style="top:{max(380, 140 + 30 * len(items) + 60) + 52}px" data-anim="up" data-at="{t0 + 1.6 + 0.42 * len(items):.2f}" data-dur="0.4"><span>🔗 {esc(sc["link"])}</span><b>OPEN ↗</b></div>')
    else:                                                          # "step" (default)
        num = sc.get("num")
        has_badge = num is not None
        badge = f'<div class="badge mono" style="position:static;flex:none;margin-top:1px" data-anim="pop" data-at="{t0 + 0.12:.2f}" data-dur="0.4">{esc(num)}</div>' if has_badge else ""
        sub = f'<div class="sub mono" style="position:static;text-align:{"left" if has_badge else "center"};margin-top:6px;padding:0" data-anim="fade" data-at="{t0 + 0.55:.2f}" data-dur="0.4">{esc(sc["sub"])}</div>' if sc.get("sub") else ""
        parts.append(f'<div style="position:absolute;left:18px;right:18px;top:58px;display:flex;gap:9px;align-items:flex-start">{badge}'
                     f'<div style="flex:1;min-width:0"><div class="title" style="position:static;text-align:{"left" if has_badge else "center"};padding:0;font-size:{sc.get("size", 21)}px">'
                     f'{_title_html(sc.get("title", [""]), t0 + 0.2)}</div>{sub}</div></div>')
        parts.append(_window(sc.get("window"), 158, t0 + 0.75, t_rows or [t0 + 1.2]))
        if num is not None and n_steps:
            try:
                parts.append(_steps_bar(n_steps, int(num), t0 + 0.6))
            except ValueError:
                pass
    if sc.get("sticker"):
        pos = sc.get("sticker_pos") or ("left:196px;top:262px" if typ == "hook" else "left:200px;top:128px")
        ts = _cue_time(sc.get("sticker_cue"), words, t0 + 1.8)
        parts.append(f'<div class="sticker mono{" red" if sc.get("sticker_red") else ""}" style="{pos}" data-anim="pop" data-rot="{sc.get("rot", 6)}" data-at="{ts:.2f}" data-dur="0.5">{esc(sc["sticker"])}</div>')
    return f'<div class="scene" id="s{i}" data-t0="{t0:.3f}" data-t1="{t1:.3f}">{"".join(parts)}</div>'


def caption_pages(show_words, times, max_chars=24, per=4):
    """show_words: list of display words; times: list of (start, end) absolute per word. -> pages of <= per words / max_chars."""
    pages, cur, cur_len = [], [], 0
    for w, (s, e) in zip(show_words, times):
        add = len(w) + (1 if cur else 0)
        if cur and (len(cur) >= per or cur_len + add > max_chars):
            pages.append(cur)
            cur, cur_len = [], 0
            add = len(w)
        cur.append((w, s, e))
        cur_len += add
        if re.search(r"[.!?,;:।]$", w):
            pages.append(cur)
            cur, cur_len = [], 0
    if cur:
        pages.append(cur)
    out = []
    for k, pg in enumerate(pages):
        t1 = pg[-1][2] + 0.15
        if k + 1 < len(pages):
            t1 = min(t1, pages[k + 1][0][1])
        out.append({"t0": pg[0][1] - 0.03, "t1": max(t1, pg[-1][2]), "w": [esc(x[0]) for x in pg], "s": [x[1] for x in pg], "e": [x[2] for x in pg]})
    return out


def build_html(sb, scenes_timing, theme="paper"):
    """scenes_timing: list of dicts {t0,t1,v0,words:[(text,start,end)] abs, show:[(word,start,end)] abs}"""
    th = THEMES.get(theme, THEMES["paper"])
    n_steps = max([int(s.get("num")) for s in sb["scenes"] if str(s.get("num", "")).isdigit()] or [0])
    scenes_html, caps = [], []
    for i, (sc, tm) in enumerate(zip(sb["scenes"], scenes_timing)):
        scenes_html.append(scene_html(i, sc, tm["t0"], tm["t1"], tm["v0"], tm["words"], n_steps))
        caps += caption_pages([w[0] for w in tm["show"]], [(w[1], w[2]) for w in tm["show"]])
    caps.sort(key=lambda c: c["t0"])
    scenes_js = json.dumps([{"id": f"s{i}", "t0": tm["t0"], "t1": tm["t1"]} for i, tm in enumerate(scenes_timing)])
    grain = ("<svg width='0' height='0'><filter id='n'><feTurbulence type='fractalNoise' baseFrequency='.9' numOctaves='2' stitchTiles='stitch'/>"
             "<feColorMatrix values='0 0 0 0 0  0 0 0 0 0  0 0 0 0 0  0 0 0 .9 0'/></filter></svg>")
    vars_css = ":root{" + ";".join(f"--{k}:{v}" for k, v in th.items()) + "}"
    doc = (f"<!doctype html><html><head><meta charset='utf-8'><style>{vars_css}{CSS}</style></head><body>"
            f"<div id='bg'></div><div id='grain' style=\"background:url(&quot;data:image/svg+xml;utf8,<svg xmlns='http://www.w3.org/2000/svg' width='200' height='200'><filter id='f'><feTurbulence type='fractalNoise' baseFrequency='.85' numOctaves='2'/></filter><rect width='200' height='200' filter='url(%23f)'/></svg>&quot;)\"></div>"
            f"{grain}{''.join(scenes_html)}<div id='cap' class='cap'></div>"
            f"<script>const SCENES={scenes_js};const CAPS={json.dumps(caps)};{JS}</script></body></html>")
    return doc, scenes_html
