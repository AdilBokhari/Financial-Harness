"""Generate the local architecture as an editable SVG and high-resolution PNG.

Run from the repository root:
  uv run --no-project --with pillow python Diagram/generate.py
"""

from __future__ import annotations

import html
import math
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

OUT = Path(__file__).resolve().parent
WIDTH, HEIGHT, SCALE = 2200, 1600, 1.5
INK, MUTED, LINE = "#17212E", "#526170", "#D8DEE5"
ORANGE, PURPLE, BLUE, PINK, TEAL = "#ED7100", "#7850B5", "#2776A6", "#BE3A75", "#168274"
image = Image.new("RGB", (int(WIDTH * SCALE), int(HEIGHT * SCALE)), "white")
draw = ImageDraw.Draw(image)
svg = [f'<svg xmlns="http://www.w3.org/2000/svg" width="{WIDTH}" height="{HEIGHT}" viewBox="0 0 {WIDTH} {HEIGHT}">',
       '<title>Meridian Financial Harness architecture</title>',
       '<desc>AWS-inspired diagram of the actual local Docker Compose app, browser, FastAPI and React, AI harness and MCP, Redis, Celery worker and beat, SQLite, Alpaca, SEC, Gemini and E2B. No AWS deployment is represented.</desc>',
       '<rect width="100%" height="100%" fill="white"/>']
font_cache = {}
text_bounds = []


def font(size, bold=False):
    key = size, bold
    if key not in font_cache:
        names = [Path("C:/Windows/Fonts") / ("segoeuib.ttf" if bold else "segoeui.ttf"),
                 Path("/usr/share/fonts/truetype/dejavu") / ("DejaVuSans-Bold.ttf" if bold else "DejaVuSans.ttf")]
        path = next((p for p in names if p.exists()), None)
        font_cache[key] = ImageFont.truetype(str(path), round(size * SCALE)) if path else ImageFont.load_default(size=round(size * SCALE))
    return font_cache[key]


def rect(x, y, w, h, fill="white", stroke=LINE, radius=0, width=1.5, dash=False):
    attrs = f'x="{x}" y="{y}" width="{w}" height="{h}" rx="{radius}" fill="{fill}" stroke="{stroke}" stroke-width="{width}"'
    if dash:
        attrs += ' stroke-dasharray="9 6"'
    svg.append(f'<rect {attrs}/>')
    box = tuple(round(v * SCALE) for v in (x, y, x + w, y + h))
    draw.rounded_rectangle(box, radius=round(radius * SCALE), fill=fill, outline=stroke, width=max(1, round(width * SCALE)))


def text(x, y, value, size=18, color=INK, bold=False, anchor="start"):
    weight = 650 if bold else 400
    svg.append(f'<text x="{x}" y="{y}" font-family="Segoe UI,Arial,sans-serif" font-size="{size}" font-weight="{weight}" fill="{color}" text-anchor="{anchor}" dominant-baseline="text-before-edge">{html.escape(value)}</text>')
    f = font(size, bold)
    width = draw.textlength(value, font=f) / SCALE
    left = x - width / 2 if anchor == "middle" else x - width if anchor == "end" else x
    draw.text((round(left * SCALE), round(y * SCALE)), value, font=f, fill=color, anchor="lt")
    text_bounds.append((left, y, left + width, y + size * 1.35, value))


def lines(x, y, values, size=18, color=MUTED, leading=29):
    for index, value in enumerate(values):
        text(x, y + index * leading, value, size, color)


def polyline(points, color=BLUE, width=2.6, dashed=False):
    path = " ".join(f"{x},{y}" for x, y in points)
    dash = ' stroke-dasharray="9 6"' if dashed else ""
    svg.append(f'<polyline points="{path}" fill="none" stroke="{color}" stroke-width="{width}" stroke-linejoin="round" stroke-linecap="round"{dash}/>')
    for start, finish in zip(points, points[1:]):
        x, y = start
        dx, dy = finish[0] - x, finish[1] - y
        length = math.hypot(dx, dy)
        if not dashed:
            draw.line([(round(a * SCALE), round(b * SCALE)) for a, b in (start, finish)], fill=color, width=round(width * SCALE))
        elif length:
            for offset in range(0, math.ceil(length), 15):
                end = min(offset + 9, length)
                a = (x + dx * offset / length, y + dy * offset / length)
                b = (x + dx * end / length, y + dy * end / length)
                draw.line([(round(px * SCALE), round(py * SCALE)) for px, py in (a, b)], fill=color, width=round(width * SCALE))


def arrow(points, color=BLUE, both=False, dashed=False):
    polyline(points, color, dashed=dashed)
    tips = [(points[-2], points[-1])]
    if both:
        tips.append((points[1], points[0]))
    for previous, tip in tips:
        dx, dy = tip[0] - previous[0], tip[1] - previous[1]
        length = math.hypot(dx, dy)
        ux, uy = dx / length, dy / length
        vertices = [tip, (tip[0] - ux * 11 - uy * 5, tip[1] - uy * 11 + ux * 5),
                    (tip[0] - ux * 11 + uy * 5, tip[1] - uy * 11 - ux * 5)]
        svg.append(f'<polygon points="{" ".join(f"{x},{y}" for x,y in vertices)}" fill="{color}"/>')
        draw.polygon([(round(x * SCALE), round(y * SCALE)) for x, y in vertices], fill=color)


def icon(x, y, color, kind="compute", size=50):
    rect(x, y, size, size, color, color, 2)
    if kind == "data":
        for offset in (14, 23, 32):
            polyline([(x + 12, y + offset), (x + 38, y + offset)], "white", 2)
        polyline([(x + 12, y + 13), (x + 12, y + 35), (x + 38, y + 35), (x + 38, y + 13)], "white", 2)
    elif kind == "queue":
        for offset in (11, 21, 31):
            rect(x + offset, y + 13, 6, 24, color, "white", 0, 1.5)
    elif kind == "browser":
        rect(x + 9, y + 12, 32, 26, color, "white", 1, 2)
        polyline([(x + 9, y + 19), (x + 41, y + 19)], "white", 2)
    else:
        rect(x + 13, y + 13, 24, 24, color, "white", 1, 2)
        for offset in (18, 25, 32):
            polyline([(x + offset, y + 8), (x + offset, y + 13)], "white", 2)
            polyline([(x + offset, y + 37), (x + offset, y + 42)], "white", 2)


def card(x, y, w, h, color, title, subtitle, detail, kind="compute"):
    rect(x, y, w, h, "white", LINE, 6)
    rect(x, y, w, 5, color, color, 0, 0)
    icon(x + 20, y + 24, color, kind)
    text(x + 84, y + 22, title, 23, bold=True)
    text(x + 84, y + 55, subtitle, 16, color)
    lines(x + 22, y + 100, detail, 17, MUTED, 27)


# Header and runtime boundaries.
rect(44, 42, 8, 76, ORANGE, ORANGE, 0, 0)
text(74, 40, "MERIDIAN / FINANCIAL HARNESS", 16, ORANGE, True)
text(72, 68, "Application architecture", 42, bold=True)
text(74, 126, "AWS-inspired service layout  ·  Actual local implementation  ·  No AWS deployment", 20, MUTED)
rect(350, 200, 1280, 1230, "#F7F8FA", "#AAB5C0", 10, 1.8)
text(376, 221, "LOCAL DOCKER COMPOSE", 18, bold=True)
text(376, 250, "Private service network  /  one app, one worker, one broker, one scheduler", 16, MUTED)
text(1710, 222, "EXTERNAL PROVIDERS", 18, bold=True)
text(1710, 251, "Remote APIs; not hosted in Compose", 16, MUTED)

# Connections are drawn behind service cards.
arrow([(290, 537), (520, 537)], BLUE, both=True)
arrow([(1160, 350), (1710, 350)], PURPLE, both=True)
arrow([(1160, 640), (1400, 640), (1400, 565), (1710, 565)], TEAL, both=True)
arrow([(1160, 715), (1530, 715), (1530, 765), (1710, 765)], TEAL, both=True)
arrow([(640, 760), (640, 1080)], PINK, dashed=True)
arrow([(990, 760), (990, 865)], BLUE, both=True)
arrow([(890, 1165), (1130, 1165)], PINK, both=True, dashed=True)
arrow([(1220, 1080), (1220, 1010)], BLUE, both=True)
arrow([(1345, 1080), (1345, 815), (1100, 815), (1100, 760)], BLUE, both=True)
arrow([(1560, 1165), (1710, 1165)], ORANGE, both=True)
arrow([(705, 1300), (705, 1250)], PINK, dashed=True)

# The frontend is a browser client, not an additional Compose container.
card(40, 450, 250, 175, "#526170", "Browser", "localhost:3000", ["React + TypeScript", "Three product workspaces"], "browser")

# One app container, with explicitly nested in-process components.
rect(520, 300, 640, 460, "white", LINE, 6)
rect(520, 300, 640, 5, ORANGE, ORANGE, 0, 0)
icon(544, 326, ORANGE)
text(610, 323, "App container", 26, bold=True)
text(610, 360, "FastAPI  ·  React bundle served by the app", 18, MUTED)
rect(544, 405, 592, 58, "#F3F6FA", "#E4E9F0", 5)
text(840, 422, "Market desk  /  Research assistant  /  Analysis lab", 18, INK, anchor="middle")
rect(544, 491, 260, 119, "#F7F3FC", "#DDD0EC", 5)
text(564, 508, "AI harness", 22, bold=True)
lines(564, 544, ["Gemini SDK · bounded tools", "Context, citations, permissions"], 16, MUTED, 25)
rect(854, 491, 282, 119, "#F7F3FC", "#DDD0EC", 5)
text(874, 508, "MCP server /mcp/", 22, bold=True)
lines(874, 544, ["Seven permitted tools", "Research + analysis job API"], 16, MUTED, 25)
arrow([(804, 553), (854, 553)], PURPLE, both=True)
text(829, 521, "HTTP", 12, PURPLE, anchor="middle")
lines(544, 647, ["Alpaca / SEC clients + deterministic research calculations", "REST API · live IEX hub · streamed answers · job progress", "Build: Vite frontend + uv.lock → shared Docker image"], 17, MUTED, 30)

# The remaining three Compose services and shared persistent database.
card(920, 865, 390, 145, BLUE, "SQLite + WAL", "market-data named volume", ["Watchlist, cache, threads, jobs, results"], "data")
card(520, 1080, 370, 170, PINK, "Redis", "Celery message broker", ["Task IDs · queue-data volume", "Append-only persistence (AOF)"], "queue")
card(1130, 1080, 430, 170, ORANGE, "Celery worker", "One execution slot", ["Claims, progress, retries, cancellation", "Runs scripts only in remote E2B"], "compute")
rect(520, 1300, 370, 95, "white", LINE, 6)
icon(540, 1323, PINK)
text(607, 1320, "Celery beat", 23, bold=True)
text(607, 1355, "Schedules recovery dispatcher", 16, MUTED)

# External API providers, with the execution trust boundary explicit.
card(1710, 300, 420, 120, PURPLE, "Google Gemini", "Model API", ["Tool decisions + cited synthesis"])
card(1710, 500, 420, 130, TEAL, "Alpaca IEX", "Market data API", ["Nasdaq assets · bars · snapshots · live feed"])
card(1710, 700, 420, 130, TEAL, "SEC EDGAR", "Public company data", ["Company facts · statements · filings"])
card(1710, 1040, 420, 210, ORANGE, "E2B sandbox", "Disposable remote Python environment", ["Upload dataset + exact Python script", "No app keys · outbound internet disabled", "Validated JSON output → worker", "Killed after execution; lifetime bounded"])

# Edge labels. Text is kept off node boundaries and orthogonal turns.
text(405, 488, "HTTP + WebSocket", 17, BLUE, anchor="middle")
text(405, 515, "REST · NDJSON · polling", 15, MUTED, anchor="middle")
text(1435, 318, "Model requests / tool responses", 17, PURPLE, anchor="middle")
text(1548, 530, "REST + one IEX websocket", 17, TEAL, anchor="middle")
text(1345, 680, "Public filings / company facts", 17, TEAL, anchor="middle")
lines(660, 915, ["Publish saved job ID", "after SQLite commit"], 17, PINK, 27)
text(972, 805, "Read / persist", 16, BLUE, anchor="end")
text(1200, 1034, "Claims / progress / results", 16, BLUE, anchor="end")
text(1010, 1129, "Consume / retry", 17, PINK, anchor="middle")
lines(1370, 894, ["Internal REST", "Fetch observed daily prices", "via the existing market API"], 16, BLUE, 26)
text(1635, 1129, "Run / collect", 15, ORANGE, anchor="middle")
text(724, 1266, "Every 30s", 16, PINK)

# Legend and concise trust/correctness notes.
text(42, 764, "READING THE DIAGRAM", 15, bold=True)
for y, color, dashed, label in [(811, BLUE, False, "API / persisted data"), (855, PURPLE, False, "AI / MCP requests"),
                                (899, PINK, True, "Asynchronous job flow"), (943, TEAL, False, "Public market research")]:
    arrow([(44, y + 9), (85, y + 9)], color, dashed=dashed)
    text(99, y, label, 16, MUTED)
rect(40, 1027, 250, 300, "#F8F9FB", "#E4E9F0", 6)
text(59, 1046, "TRUST BOUNDARIES", 15, bold=True)
lines(59, 1080, ["Only the web app is", "published to loopback.", "Redis has no host port.", "", "Keys stay server-side.", "No trading or local", "execution of AI scripts.", "", "SQLite owns durable", "job state and results."], 16, MUTED, 23)

# Footer gives the two principal workflows without duplicating infrastructure.
polyline([(44, 1470), (2130, 1470)], LINE, 1.5)
text(44, 1494, "01  LIVE MARKET", 15, ORANGE, True)
text(44, 1524, "Alpaca IEX ↔ app ↔ browser", 19)
text(650, 1494, "02  CONVERSATIONAL RESEARCH", 15, PURPLE, True)
text(650, 1524, "Question → Gemini ↔ MCP → sourced answer", 19)
text(1370, 1494, "03  BACKGROUND ANALYSIS", 15, PINK, True)
text(1370, 1524, "Saved job → Redis → worker → E2B → SQLite", 19)

for left, top, right, bottom, value in text_bounds:
    if left < 0 or right > WIDTH or top < 0 or bottom > HEIGHT:
        raise ValueError(f"Text lies outside the diagram: {value}")

svg.append("</svg>")
OUT.mkdir(parents=True, exist_ok=True)
(OUT / "architecture.svg").write_bytes(("\n".join(svg) + "\n").encode("utf-8"))
image.save(OUT / "architecture.png", optimize=True)
print(f"Created {OUT / 'architecture.svg'}")
print(f"Created {OUT / 'architecture.png'} ({image.width} × {image.height})")
