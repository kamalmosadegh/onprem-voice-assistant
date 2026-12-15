from PIL import Image, ImageDraw, ImageFont

W, H = 1200, 627
BG = (250, 250, 248)
INK = (24, 28, 32)
MUTED = (96, 104, 112)
OURS = (13, 122, 110)      # deep teal
RIVAL = (176, 184, 190)    # neutral gray
GRID = (228, 230, 228)

def font(size, bold=False):
    names = [
        "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf" if bold else "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
        "/usr/share/fonts/truetype/liberation/LiberationSans-Bold.ttf" if bold else "/usr/share/fonts/truetype/liberation/LiberationSans-Regular.ttf",
        "/usr/share/fonts/truetype/noto/NotoSans-Bold.ttf" if bold else "/usr/share/fonts/truetype/noto/NotoSans-Regular.ttf",
    ]
    for n in names:
        try:
            return ImageFont.truetype(n, size)
        except OSError:
            continue
    return ImageFont.load_default()

img = Image.new("RGB", (W, H), BG)
d = ImageDraw.Draw(img)

d.text((64, 48), "On-prem AI voice assistant: requirement-fit score", font=font(36, True), fill=INK)
d.text((64, 98), "Scored against one real employer spec: local-only, Spanish voice, RAG, zero per-minute cost",
       font=font(21), fill=MUTED)

data = [
    ("This build (fully on-prem)", 75, OURS),
    ("Bland AI", 67, RIVAL),
    ("Retell AI", 56, RIVAL),
    ("LiveKit Agents", 56, RIVAL),
    ("Pipecat", 56, RIVAL),
    ("Vapi", 54, RIVAL),
]

x0, x1 = 420, 1080
top, row_h, bar_h = 168, 62, 34
for g in range(0, 101, 25):
    gx = x0 + (x1 - x0) * g / 100
    d.line([(gx, top - 12), (gx, top + row_h * len(data) - 18)], fill=GRID, width=1)
    d.text((gx, top + row_h * len(data) - 8), str(g), font=font(17), fill=MUTED, anchor="ma")

for i, (label, val, color) in enumerate(data):
    y = top + i * row_h
    d.text((64, y + bar_h / 2), label, font=font(23, i == 0), fill=INK if i == 0 else MUTED, anchor="lm")
    d.rounded_rectangle([x0, y, x0 + (x1 - x0) * val / 100, y + bar_h], radius=6, fill=color)
    d.text((x0 + (x1 - x0) * val / 100 + 14, y + bar_h / 2), str(val),
           font=font(26, True), fill=INK if i == 0 else MUTED, anchor="lm")

d.text((64, H - 44),
       "Self-scored rubric, Dec 2026. Cloud platforms lose points on local-only and per-minute cost. Rubric in first comment.",
       font=font(18), fill=MUTED)

img.save("/home/hatch/workspace/voice-assistant/launch-post/benchmark-chart.png")
print("saved")
