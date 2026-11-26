"""HTML/CSS building blocks for the Streamlit UI.

Each function returns an HTML string (render with st.html). No JavaScript and
no external fonts or CDNs, so the page works offline and leaks nothing.

Run on its own to write a static preview page:
    python ui_components.py   ->  out/ui_preview.html
"""
from __future__ import annotations

import base64
import html
import math
import re
from datetime import datetime
from decimal import Decimal

COLORS = {"Matched": "#0E9F6E", "Discrepancy": "#D97706", "Unreconciled": "#E5484D"}

CSS = """
<style>
:root{
  --sl-ink:#0F172A; --sl-muted:#64748B; --sl-line:#E2E8F0; --sl-bg:#F8FAFC; --sl-card:#FFFFFF;
  --sl-accent:#0F766E; --sl-accent-soft:#CCFBF1; --sl-ok:#0E9F6E; --sl-warn:#D97706; --sl-bad:#E5484D;
  --sl-radius:14px; --sl-shadow:0 1px 2px rgba(15,23,42,.06),0 4px 16px rgba(15,23,42,.06);
}
.block-container{padding-top:1.2rem; max-width:1240px;}
header[data-testid="stHeader"]{background:transparent;}
/* ---------- site header ---------- */
.sl-header{display:flex;align-items:center;justify-content:space-between;gap:16px;padding:14px 20px;margin-bottom:14px;
  background:linear-gradient(135deg,#0F766E 0%,#115E59 55%,#134E4A 100%);border-radius:var(--sl-radius);color:#fff;box-shadow:var(--sl-shadow);}
.sl-brand{display:flex;align-items:center;gap:12px;}
.sl-logo{width:38px;height:38px;border-radius:10px;background:rgba(255,255,255,.16);display:grid;place-items:center;font-weight:800;font-size:18px;}
.sl-brand h1{font-size:1.25rem;margin:0;padding:0;color:#fff;font-weight:700;letter-spacing:-.01em;}
.sl-brand p{margin:0;font-size:.82rem;opacity:.85;}
.sl-pills{display:flex;gap:8px;flex-wrap:wrap;}
.sl-pill{font-size:.74rem;padding:5px 10px;border-radius:999px;background:rgba(255,255,255,.14);border:1px solid rgba(255,255,255,.22);white-space:nowrap;}
/* ---------- steps ---------- */
.sl-steps{display:flex;align-items:flex-start;list-style:none;margin:4px 0 18px;padding:16px 18px;background:var(--sl-card);
  border:1px solid var(--sl-line);border-radius:var(--sl-radius);}
.sl-step{flex:1;display:flex;flex-direction:column;align-items:center;position:relative;text-align:center;min-width:0;}
.sl-step:not(:last-child)::after{content:"";position:absolute;top:16px;left:calc(50% + 22px);right:calc(-50% + 22px);height:2px;background:var(--sl-line);}
.sl-step.done:not(:last-child)::after{background:var(--sl-accent);}
.sl-dot{width:32px;height:32px;border-radius:50%;display:grid;place-items:center;font-weight:700;font-size:.9rem;
  border:2px solid var(--sl-line);color:var(--sl-muted);background:#fff;z-index:1;}
.sl-step.done .sl-dot{background:var(--sl-accent);border-color:var(--sl-accent);color:#fff;}
.sl-step.current .sl-dot{border-color:var(--sl-accent);color:var(--sl-accent);box-shadow:0 0 0 5px var(--sl-accent-soft);}
.sl-step-label{margin-top:8px;font-size:.84rem;font-weight:600;color:var(--sl-ink);}
.sl-step-sub{font-size:.74rem;color:var(--sl-muted);}
.sl-step.todo .sl-step-label{color:var(--sl-muted);font-weight:500;}
/* ---------- progress ring ---------- */
.sl-ring-wrap{display:flex;align-items:center;gap:18px;padding:14px 18px;background:var(--sl-card);border:1px solid var(--sl-line);border-radius:var(--sl-radius);}
.sl-ring-text b{display:block;font-size:.95rem;color:var(--sl-ink);} .sl-ring-text span{font-size:.82rem;color:var(--sl-muted);}
/* ---------- bento ---------- */
.sl-bento{display:grid;grid-template-columns:repeat(4,minmax(0,1fr));grid-auto-rows:minmax(118px,auto);gap:14px;margin:6px 0 18px;}
.sl-tile{background:var(--sl-card);border:1px solid var(--sl-line);border-radius:var(--sl-radius);padding:16px 18px;box-shadow:var(--sl-shadow);
  transition:transform .18s ease,box-shadow .18s ease;display:flex;flex-direction:column;justify-content:space-between;min-width:0;}
@media (hover:hover){.sl-tile:hover{transform:translateY(-3px);box-shadow:0 2px 4px rgba(15,23,42,.06),0 12px 28px rgba(15,23,42,.10);}}
.sl-tile.hero{grid-column:span 2;grid-row:span 2;flex-direction:row;align-items:center;gap:22px;}
.sl-tile.wide{grid-column:1/-1;flex-direction:row;align-items:center;justify-content:space-between;gap:16px;}
.sl-tile.wide>div{text-align:right;}
.sl-kicker{font-size:.74rem;text-transform:uppercase;letter-spacing:.06em;color:var(--sl-muted);font-weight:600;}
.sl-big{font-size:1.75rem;font-weight:700;color:var(--sl-ink);line-height:1.15;font-variant-numeric:tabular-nums;}
.sl-small{font-size:.8rem;color:var(--sl-muted);}
.sl-chip{display:inline-flex;align-items:center;gap:6px;font-size:.78rem;font-weight:600;}
.sl-sw{width:10px;height:10px;border-radius:3px;display:inline-block;}
.sl-legend{display:flex;flex-direction:column;gap:10px;}
.sl-legend-row{display:flex;justify-content:space-between;gap:18px;font-size:.88rem;color:var(--sl-ink);}
.sl-bar{height:6px;border-radius:99px;background:var(--sl-line);overflow:hidden;margin-top:8px;}
.sl-bar>i{display:block;height:100%;}
@media (max-width:900px){.sl-bento{grid-template-columns:repeat(2,minmax(0,1fr));}.sl-tile.hero{grid-column:span 2;flex-direction:column;}}
/* ---------- inline alerts / callouts ---------- */
.sl-alert{display:flex;gap:12px;padding:12px 14px;border-radius:12px;border:1px solid;margin:8px 0;font-size:.88rem;line-height:1.45;}
.sl-alert .ic{font-weight:800;width:22px;height:22px;border-radius:50%;display:grid;place-items:center;flex:none;color:#fff;font-size:.8rem;}
.sl-alert b{display:block;margin-bottom:2px;}
.sl-alert.info{background:#F0F9FF;border-color:#BAE6FD;color:#0C4A6E;} .sl-alert.info .ic{background:#0284C7;}
.sl-alert.warning{background:#FFFBEB;border-color:#FDE68A;color:#78350F;} .sl-alert.warning .ic{background:#D97706;}
.sl-alert.error{background:#FEF2F2;border-color:#FECACA;color:#7F1D1D;} .sl-alert.error .ic{background:#DC2626;}
.sl-alert.success{background:#ECFDF5;border-color:#A7F3D0;color:#064E3B;} .sl-alert.success .ic{background:#059669;}
.sl-callout{border-left:4px solid var(--sl-accent);background:#F0FDFA;padding:12px 16px;border-radius:0 12px 12px 0;font-size:.88rem;color:#134E4A;margin:8px 0;}
/* ---------- timeline ---------- */
.sl-timeline{list-style:none;margin:0;padding:4px 0 0 0;}
.sl-tl{position:relative;padding:0 0 16px 28px;}
.sl-tl::before{content:"";position:absolute;left:7px;top:16px;bottom:-2px;width:2px;background:var(--sl-line);}
.sl-tl:last-child::before{display:none;}
.sl-tl .d{position:absolute;left:0;top:3px;width:16px;height:16px;border-radius:50%;border:3px solid #fff;box-shadow:0 0 0 1px var(--sl-line);}
.sl-tl .t{font-size:.72rem;color:var(--sl-muted);font-variant-numeric:tabular-nums;}
.sl-tl .h{font-size:.88rem;font-weight:600;color:var(--sl-ink);}
.sl-tl .x{font-size:.82rem;color:var(--sl-muted);}
/* ---------- chat ---------- */
.sl-chat-scroll{overflow-y:auto;display:flex;flex-direction:column-reverse;padding-right:4px;}
.sl-chat{display:flex;flex-direction:column;gap:10px;padding:6px 2px;}
.sl-msg{display:flex;flex-direction:column;max-width:86%;}
.sl-msg.bot{align-self:flex-start;} .sl-msg.user{align-self:flex-end;align-items:flex-end;}
.sl-bubble{padding:10px 14px;border-radius:16px;font-size:.88rem;line-height:1.5;word-wrap:break-word;}
.sl-msg.bot .sl-bubble{background:#F1F5F9;color:var(--sl-ink);border-bottom-left-radius:4px;}
.sl-msg.user .sl-bubble{background:var(--sl-accent);color:#fff;border-bottom-right-radius:4px;}
.sl-bubble p{margin:0 0 6px;} .sl-bubble p:last-child{margin:0;}
.sl-bubble ol,.sl-bubble ul{margin:4px 0 4px 18px;padding:0;}
.sl-bubble code{background:rgba(15,23,42,.08);padding:1px 5px;border-radius:5px;font-size:.82rem;}
.sl-meta{font-size:.7rem;color:var(--sl-muted);margin-top:3px;padding:0 4px;}
.sl-chat-head{display:flex;align-items:center;gap:10px;padding-bottom:8px;border-bottom:1px solid var(--sl-line);margin-bottom:6px;}
.sl-avatar{width:32px;height:32px;border-radius:50%;background:var(--sl-accent);color:#fff;display:grid;place-items:center;font-weight:700;font-size:.85rem;}
.sl-online{font-size:.72rem;color:var(--sl-ok);}
/* ---------- floating chat launcher (st.popover inside a keyed container) ---------- */
.st-key-chat_fab{position:fixed;right:28px;bottom:26px;z-index:1000;width:auto !important;}
.st-key-chat_fab button{border-radius:999px !important;height:56px;padding:0 20px !important;background:var(--sl-accent) !important;
  color:#fff !important;border:none !important;box-shadow:0 6px 20px rgba(15,118,110,.35) !important;font-weight:600;}
@media (hover:hover){.st-key-chat_fab button:hover{filter:brightness(1.08);transform:translateY(-1px);}}
/* suggestion chips */
.st-key-chips button,.st-key-fab_chips button{border-radius:999px !important;font-size:.8rem !important;padding:2px 12px !important;min-height:30px;}
/* section titles */
.sl-section{font-size:1.05rem;font-weight:700;color:var(--sl-ink);margin:18px 0 6px;display:flex;align-items:center;gap:8px;}
.sl-count{font-size:.75rem;background:var(--sl-accent-soft);color:var(--sl-accent);padding:2px 8px;border-radius:999px;}
</style>
"""


def _svg_img(svg: str, alt: str, size: int) -> str:
    """st.html sanitises inline <svg>; an <img> with a data URI survives and stays crisp."""
    svg = svg.replace("<svg ", '<svg xmlns="http://www.w3.org/2000/svg" ', 1)
    b64 = base64.b64encode(svg.encode("utf-8")).decode()
    return f'<img src="data:image/svg+xml;base64,{b64}" width="{size}" height="{size}" alt="{e(alt)}"/>'


def e(s) -> str:
    return html.escape(str(s), quote=True)


def money(v, ccy: str = "INR") -> str:
    sym = {"INR": "₹", "USD": "$", "EUR": "€", "GBP": "£"}.get(ccy, ccy + " ")
    v = float(v or 0)
    if ccy == "INR":  # Indian digit grouping 12,34,567.89
        neg, v = v < 0, abs(v)
        whole, frac = f"{v:.2f}".split(".")
        head, tail = whole[:-3], whole[-3:]
        head = re.sub(r"(\d)(?=(\d\d)+$)", r"\1,", head) if head else ""
        return f"{'-' if neg else ''}{sym}{head + ',' if head else ''}{tail}.{frac}"
    return f"{sym}{v:,.2f}"


# ------------------------------------------------------------------ header

def site_header() -> str:
    return (
        '<header class="sl-header" role="banner"><div class="sl-brand"><div class="sl-logo" aria-hidden="true">S</div>'
        "<div><h1>SmartLedger</h1><p>Receipt-to-bank reconciliation for small businesses</p></div></div>"
        '<div class="sl-pills"><span class="sl-pill">OCR + rules, no paid AI</span>'
        '<span class="sl-pill">Processed in memory</span><span class="sl-pill">Nothing stored</span></div></header>'
    )


# ------------------------------------------------------------------ steps

def steps(labels: list[tuple[str, str]], current: int) -> str:
    items = []
    for i, (label, sub) in enumerate(labels):
        state = "done" if i < current else "current" if i == current else "todo"
        mark = "&#10003;" if state == "done" else str(i + 1)
        aria = ' aria-current="step"' if state == "current" else ""
        items.append(f'<li class="sl-step {state}"{aria}><span class="sl-dot">{mark}</span>'
                     f'<span class="sl-step-label">{e(label)}</span><span class="sl-step-sub">{e(sub)}</span></li>')
    return f'<ol class="sl-steps" aria-label="Reconciliation progress">{"".join(items)}</ol>'


# ------------------------------------------------------------------ progress ring

def progress_ring(done: int, total: int, title: str, detail: str = "", size: int = 74) -> str:
    pct = 0 if total == 0 else round(done / total * 100)
    r = (size - 10) / 2
    c = 2 * math.pi * r
    off = c * (1 - pct / 100)
    svg = (
        f'<svg width="{size}" height="{size}" viewBox="0 0 {size} {size}">'
        f'<circle cx="{size/2}" cy="{size/2}" r="{r}" fill="none" stroke="#E2E8F0" stroke-width="8"/>'
        f'<circle cx="{size/2}" cy="{size/2}" r="{r}" fill="none" stroke="#0F766E" stroke-width="8" stroke-linecap="round" '
        f'stroke-dasharray="{c:.2f}" stroke-dashoffset="{off:.2f}" transform="rotate(-90 {size/2} {size/2})"/>'
        f'<text x="50%" y="50%" text-anchor="middle" dominant-baseline="central" font-size="16" font-weight="700" '
        f'fill="#0F172A" font-family="system-ui,sans-serif">{pct}%</text></svg>'
    )
    return (
        f'<div class="sl-ring-wrap" role="progressbar" aria-valuemin="0" aria-valuemax="100" aria-valuenow="{pct}" '
        f'aria-label="{e(title)}">{_svg_img(svg, f"{pct}% complete", size)}'
        f'<div class="sl-ring-text"><b>{e(title)}</b><span>{done} of {total} files · {e(detail)}</span></div></div>'
    )


# ------------------------------------------------------------------ donut

def donut(parts: list[tuple[str, float, str]], center_big: str, center_small: str, size: int = 190) -> str:
    total = sum(v for _, v, _ in parts) or 1
    r, sw = size / 2 - 16, 26
    c = 2 * math.pi * r
    gap = 3 if sum(1 for _, v, _ in parts if v) > 1 else 0
    segs, acc = [], 0.0
    for label, v, color in parts:
        if v <= 0:
            continue
        length = c * v / total
        segs.append(
            f'<circle cx="{size/2}" cy="{size/2}" r="{r}" fill="none" stroke="{color}" stroke-width="{sw}" '
            f'stroke-dasharray="{max(length - gap, 0.1):.2f} {c:.2f}" stroke-dashoffset="{-acc:.2f}" '
            f'transform="rotate(-90 {size/2} {size/2})"><title>{e(label)}: {v:g}</title></circle>')
        acc += length
    desc = ", ".join(f"{l} {v:g}" for l, v, _ in parts)
    svg = (
        f'<svg width="{size}" height="{size}" viewBox="0 0 {size} {size}" font-family="system-ui,sans-serif">'
        f'<circle cx="{size/2}" cy="{size/2}" r="{r}" fill="none" stroke="#F1F5F9" stroke-width="{sw}"/>{"".join(segs)}'
        f'<text x="50%" y="46%" text-anchor="middle" font-size="30" font-weight="800" fill="#0F172A">{e(center_big)}</text>'
        f'<text x="50%" y="60%" text-anchor="middle" font-size="12" fill="#64748B">{e(center_small)}</text></svg>'
    )
    return _svg_img(svg, f"{center_big} {center_small}: {desc}", size)


# ------------------------------------------------------------------ bento dashboard

def bento(s: dict, ccy: str) -> str:
    parts = [("Matched", s["matched"], COLORS["Matched"]), ("Discrepancy", s["discrepancy"], COLORS["Discrepancy"]),
             ("Unreconciled", s["unreconciled_receipts"], COLORS["Unreconciled"])]
    legend = "".join(
        f'<div class="sl-legend-row"><span class="sl-chip"><i class="sl-sw" style="background:{c}"></i>{l}</span>'
        f"<b>{int(v)}</b></div>" for l, v, c in parts)
    rate = f"{s['match_rate']:g}%"
    hero = (f'<div class="sl-tile hero">{donut(parts, rate, "match rate")}'
            f'<div class="sl-legend"><span class="sl-kicker">Receipts reconciled</span>'
            f'<div class="sl-big">{s["matched"]} / {s["receipts"]}</div>{legend}</div></div>')

    def tile(kicker, big, small, cls="", bar=None, color="#0F766E"):
        b = (f'<div class="sl-bar"><i style="width:{bar:.0f}%;background:{color}"></i></div>' if bar is not None else "")
        return (f'<div class="sl-tile {cls}"><span class="sl-kicker">{e(kicker)}</span>'
                f'<div><div class="sl-big">{e(big)}</div><div class="sl-small">{e(small)}</div>{b}</div></div>')

    tv = float(s["total_receipt_value"]) or 1
    tiles = [
        tile("Matched value", money(s["matched_value"], ccy), f"{s['matched']} receipts fully explained",
             bar=float(s["matched_value"]) / tv * 100, color=COLORS["Matched"]),
        tile("At stake in discrepancies", money(s["discrepancy_value"], ccy), f"{s['discrepancy']} pairs need a decision",
             color=COLORS["Discrepancy"]),
        tile("Receipts with no bank line", str(s["unreconciled_receipts"]),
             money(s["unreconciled_value"], ccy) + " possibly cash or another account"),
        tile("Total receipt value", money(s["total_receipt_value"], ccy), f"across {s['receipts']} documents"),
        tile("Bank debits without a receipt", f"{s['unreconciled_bank_lines']}  ·  {money(s['unmatched_bank_value'], ccy)}",
             f"Missing paperwork to collect · {s['credits_ignored']} credits set aside", cls="wide"),
    ]
    return f'<section class="sl-bento" aria-label="Reconciliation summary">{hero}{"".join(tiles)}</section>'


# ------------------------------------------------------------------ alerts / callouts

def alert(kind: str, title: str, body: str = "") -> str:
    icon = {"info": "i", "warning": "!", "error": "&times;", "success": "&#10003;"}[kind]
    return (f'<div class="sl-alert {kind}"><span class="ic" aria-hidden="true">{icon}</span>'
            f'<div><b>{e(title)}</b>{e(body)}</div></div>')


def callout(body_html: str) -> str:
    return f'<aside class="sl-callout">{body_html}</aside>'


def section(title: str, count: int | None = None) -> str:
    c = f'<span class="sl-count">{count}</span>' if count is not None else ""
    return f'<div class="sl-section">{e(title)}{c}</div>'


# ------------------------------------------------------------------ timeline

def timeline(events: list[dict]) -> str:
    color = {"success": "#0E9F6E", "warning": "#D97706", "error": "#E5484D", "info": "#0284C7"}
    rows = "".join(
        f'<li class="sl-tl"><span class="d" style="background:{color.get(ev.get("kind"), "#0284C7")}"></span>'
        f'<div class="t">{e(ev["time"])}</div><div class="h">{e(ev["title"])}</div><div class="x">{e(ev.get("detail", ""))}</div></li>'
        for ev in events)
    return f'<ol class="sl-timeline" aria-label="Run log">{rows}</ol>'


# ------------------------------------------------------------------ chat bubbles

def _mini_markdown(text: str) -> str:
    """Escape first, then allow **bold**, `code`, numbered/bullet lists and paragraphs."""
    out, list_kind = [], None
    for raw in e(text).split("\n"):
        line = re.sub(r"\*\*(.+?)\*\*", r"<b>\1</b>", raw)
        line = re.sub(r"`(.+?)`", r"<code>\1</code>", line)
        m_ol, m_ul = re.match(r"^\s*\d+[.)]\s+(.*)", line), re.match(r"^\s*[-*•]\s+(.*)", line)
        kind = "ol" if m_ol else "ul" if m_ul else None
        if kind != list_kind and list_kind:
            out.append(f"</{list_kind}>")
        if kind and kind != list_kind:
            out.append(f"<{kind}>")
        list_kind = kind
        if kind:
            out.append(f"<li>{(m_ol or m_ul).group(1)}</li>")
        elif line.strip():
            out.append(f"<p>{line}</p>")
    if list_kind:
        out.append(f"</{list_kind}>")
    return "".join(out)


def chat_header(provider_label: str) -> str:
    return (f'<div class="sl-chat-head"><div class="sl-avatar" aria-hidden="true">SL</div><div>'
            f'<b>SmartLedger Assistant</b><div class="sl-online">&#9679; {e(provider_label)} · chat is not saved</div></div></div>')


def chat(messages: list[dict], height: int = 400) -> str:
    rows = []
    for m in messages:
        who = "user" if m["role"] == "user" else "bot"
        meta = m.get("time", "")
        if who == "bot" and m.get("source"):
            meta += f" · from help: {m['source']}"
        rows.append(f'<div class="sl-msg {who}"><div class="sl-bubble">{_mini_markdown(m["content"])}</div>'
                    f'<div class="sl-meta">{e(meta)}</div></div>')
    # column-reverse keeps the scroll pinned to the newest message without JavaScript.
    return (f'<div class="sl-chat-scroll" style="height:{height}px" tabindex="0">'
            f'<div class="sl-chat" role="log" aria-live="polite">{"".join(rows)}</div></div>')


def now() -> str:
    return datetime.now().strftime("%H:%M")


if __name__ == "__main__":
    from pathlib import Path

    s = dict(receipts=10, matched=6, discrepancy=3, unreconciled_receipts=1, unreconciled_bank_lines=39, credits_ignored=2,
             match_rate=60.0, matched_value=Decimal("19416.45"), discrepancy_value=Decimal("1104.75"),
             unreconciled_value=Decimal("650"), unmatched_bank_value=Decimal("327125.38"),
             total_receipt_value=Decimal("47012.95"))
    page = CSS + site_header() + steps([("Upload", "files"), ("Extract", "OCR"), ("Review", "fix"),
                                        ("Reconcile", "match"), ("Export", "report")], 2)
    page += progress_ring(7, 10, "Reading receipts", "r08_printpro_stationers.jpg") + bento(s, "INR")
    page += alert("warning", "Totals don't add up", " 619.05 + 30.95 = 650.00 but the total reads 650.02.")
    page += timeline([{"time": "10:02:11", "title": "Inputs loaded", "detail": "10 receipts", "kind": "info"},
                      {"time": "10:02:12", "title": "Pass 1", "detail": "6 matched", "kind": "success"}])
    page += chat([{"role": "assistant", "content": "Hi! **Steps:**\n1. Upload\n2. Extract", "time": "10:00"},
                  {"role": "user", "content": "What is a discrepancy?", "time": "10:01"}])
    out = Path(__file__).parent / "out"
    out.mkdir(exist_ok=True)
    (out / "ui_preview.html").write_text(f"<!doctype html><meta charset='utf-8'><body style='font-family:system-ui;"
                                         f"background:#F8FAFC;padding:24px;max-width:1100px;margin:auto'>{page}")
    print("Wrote", out / "ui_preview.html")
