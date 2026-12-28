"""Accessible stock states. The art is decorative and has no price meaning."""
from base64 import b64encode
from functools import lru_cache
from html import escape
from pathlib import Path

THEMES = {
    # sky, sun, distant ridge, daylight, shadow, foreground
    "watch": ("#fff0cd", "#ffc362", "#f0c48e", "#df9054", "#ae5c40", "#67414a"),
    "formal": ("#d6f4ed", "#ffdb88", "#95d1c1", "#40a89d", "#23737c", "#16445a"),
    "miss": ("#e0ebf7", "#f9faff", "#b3c9e2", "#83a7cc", "#5e81a5", "#334f71"),
    "empty": ("#e7ecfb", "#ffdcac", "#bec5e6", "#90a5cc", "#687fb0", "#414e79"),
}


STATES = {"empty": "空名單", "miss": "未入選", "watch": "觀察中", "formal": "正式入選"}
ART = Path(__file__).with_name("illustrations")


@lru_cache(maxsize=8)
def scene(state, short=False):
    if state not in STATES:
        raise ValueError("Unknown stock state")
    if short:
        svg = (ART / f"sea-{state}.svg").read_text(encoding="utf-8")
    else:
        svg = mountain(state)
    encoded = b64encode(svg.encode()).decode("ascii")
    return f'<img class="ridge" alt="" src="data:image/svg+xml;base64,{encoded}">'


def mountain(state):
    sky, sun, far, light, dark, near = THEMES[state]
    summit = state == "formal"
    trees = "".join(
        f'<path transform="translate({x} {y}) scale({scale})" d="M0 0l-6 13h3l-7 11h5l-8 13h26l-8-13h5l-7-11h3Z"/>'
        for x, y, scale in [(338, 108, 1.4), (355, 93, 1.9), (374, 115, 1.2),
                             (320, 128, .9), (397, 96, 1.7), (417, 75, 2.4)]
    )
    feature = {
        "formal": """<path stroke="#1f4256" stroke-width="3" d="M252 68V14"/>
            <path fill="#ff8b39" d="M253 14q17 6 37 0l-9 11 9 11q-20 7-37 0Z"/>
            <path fill="#fff" d="M306 30l2 7 7 2-7 2-2 7-2-7-7-2 7-2ZM193 51l2 5 5 2-5 1-2 6-2-6-5-1 5-2Z"/>""",
        "watch": """<path d="M83 174Q111 153 153 148T201 120T244 82" stroke="white" stroke-dasharray="3 6" stroke-width="3" fill="none" stroke-linecap="round"/>
            <circle cx="194" cy="128" r="16" fill="#fff" opacity=".36"/>
            <circle cx="194" cy="128" r="8" fill="#ffbb3f" stroke="white" stroke-width="4"/>
            <path d="M244 80l4-8 4 8-4 8Z" fill="#fff"/>""",
        "miss": """<path fill="#f2f7ff" opacity=".74" d="M40 146q77-31 153-18t121-12q57-16 116 5v59H40Z"/>
            <path fill="#d2e4f3" d="M35 172q81-55 194-18t187-20v46H35Z"/>
            <path stroke="#fff" d="M149 116h91m-61-5h37m39 20h41" stroke-linecap="round" stroke-width="4" opacity=".74"/>""",
        "empty": """<path d="M107 130H430V180H6Z" fill="#a0c8df"/>
            <path d="M110 131h222l-93 38Z" fill="#839fc7"/><path d="M292 132h35l-18 44Z" fill="#ffedc1" opacity=".85"/>
            <path stroke="#e7f5fc" stroke-width="3" stroke-linecap="round" d="M138 141h40m23 9h66m-108 13h72m59-22h55m-42 15h35m-64 14h43"/>""",
    }[state]
    horizon = 66 if summit else 86 if state == "watch" else 102
    return f"""<svg xmlns="http://www.w3.org/2000/svg" aria-hidden="true" class="ridge" viewBox="0 0 430 180" preserveAspectRatio="xMaxYMax meet">
      <circle cx="307" cy="{horizon}" r="63" fill="{sun}" opacity=".22"/>
      <circle cx="307" cy="{horizon}" r="43" fill="{sun}"/>
      <path fill="white" opacity=".9" d="M87 77q4-11 17-10 11-23 29-6 14-3 20 11h17l5 5ZM341 50q6-12 20-9 17-31 35-6 14-1 18 10h16v5Z"/>
      <path d="M147 46q6-3 11 2 3-6 10-6m10-12q5-2 8 2 1-4 6-4" fill="none" stroke="{dark}" stroke-width="2" stroke-linecap="round"/>
      <path fill="{far}" d="M0 180l108-79 27 13 48-30 89 41 103-54 55 30v79Z"/>
      <path fill="{light}" d="M56 180L244 66q8-7 16 0L413 180Z"/>
      <path fill="{dark}" d="M252 62l20 47-17 16 40 55h118L260 66Z"/>
      <path fill="#fff" d="M202 92l42-26q8-7 16 0l34 26-26-8-10 9-15-13-12 12-8-6Z"/>
      <path fill="{dark}" opacity=".74" d="M0 180q73-60 149-34t118-1l163-36v71Z"/>
      {feature}
      <g fill="{near}"><path d="M268 180q94-51 162-38v38Z"/>{trees}</g>
      </svg>"""


def state_guide(short):
    names = (("平靜海面", "淺海礁岩", "海溝邊緣", "深入海溝") if short else
             ("靜湖", "霧藍山谷", "琥珀山腰", "青綠峰頂"))
    direction = "放空 · 深海潛航" if short else "做多 · 登山"
    kind = "ocean" if short else "mountain"
    cards = "".join(
        f'<div class="sample {kind} {state}" style="--sky:{THEMES[state][0]}">'
        f'{scene(state, short)}<span>{STATES[state]}<small>{subtitle}</small></span></div>'
        for state, subtitle in zip(STATES, names)
    )
    return f'<div class="state-guide"><b>{direction}</b>{cards}</div>'


def banner(state, name, sid="", close=None, change="", tone="", focus="", steps=(), *, short=False):
    label = STATES[state]
    kind = "ocean" if short else "mountain"
    badge = f'<strong>{label}</strong>' if state != "empty" else ""
    price = "" if close is None else f'<div class="last-price">{close:,.2f}<span class="{tone}">{change}</span></div>'
    fact = f'<div class="focus">{focus}</div>' if focus else ""
    milestones = ""
    if steps:
        bits = []
        for i, text in enumerate(steps):
            wait = state == "watch" and i == len(steps) - 1
            icon = "◷" if wait else "✓"
            bits.append(f'<span class="{"hold" if wait else "met"}"><i>{icon}</i>{text}</span>')
        milestones = '<div class="milestones">' + '<i></i>'.join(bits) + '</div>'
    return f"""<div class="landscape {state} {kind}" style="--sky:{THEMES[state][0]}">
       {scene(state, short)}
       <div class="identity"><div class="stock-name"><h3>{escape(name)}</h3><span>{escape(sid)}</span>{badge}</div>{price}</div>
       {fact}</div>{milestones}"""


def signal_banner(name, sid, data, change, tone, pattern, watching, *, short=False):
    last = data.iloc[-1]
    steps = ()
    if watching:
        focus = (f'下一交易日收盤需高於<b>{last.High:,.2f}</b>'
                 f'<small>距門檻 {last.High - last.Close:,.2f} 元，仍須符合其他條件</small>')
    elif "拉回支撐" in pattern:
        focus = f'已高於前日高點<b>{data.High.iloc[-2]:,.2f}</b><small>本次回測從今日收盤價起算。</small>'
    else:
        focus = f'符合進場型態<b>{escape(pattern.split()[0])}</b><small>回測自正式入選收盤起算</small>'
    if "拉回支撐" in pattern:
        steps = ("帶量突破", "量縮拉回", "等待轉強" if watching else "收盤轉強")
    return banner("watch" if watching else "formal", name, sid, last.Close, change, tone, focus, steps=steps, short=short)
