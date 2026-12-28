#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
OceanMist —— 给当前 KDE 主题（CurvedVolatile）镀一层「淡淡的主题色」

做法：
  当前主题的玻璃（面板、弹窗、开始菜单、标题栏）不是矢量填色，而是一堆内嵌的
  base64 PNG。所以这里不动任何形状，只做「图像染色」：

      暗部往主题色偏，亮部（高光、描边）几乎不动；
      **alpha 通道原样保留** —— 所以透明度和现在完全一致，只是多了一层薄雾。

  窗口装饰同理：只染 decoration.svg 里的 20 张玻璃图，按钮图标保持原样。

用法：
  ./make-theme.py [--strength 0.42] [--tint '#3DAEE9']
"""

from __future__ import annotations

import base64
import gzip
import json
import os
import pwd
import re
import shutil
import sys
import xml.etree.ElementTree as ET
from io import BytesIO
from pathlib import Path

# ---------------------------------------------------------------- 可调参数 ---

THEME_ID = "OceanMist"
THEME_NAME = "OceanMist"
THEME_NAME_ZH = "海洋薄雾"
#: Plasma 的主题缓存文件名里带版本号（plasma_theme_<id>_v<ver>.kcache），
#: 改了主题内容就把版本往上抬，免得读到旧缓存
THEME_VERSION = "1.7.0"

#: 主题色：默认紫罗兰（和系统强调色同源），可用 --tint 换
TINT = "#8736E4"
#: 染色浓度：0 = 原样，1 = 完全变成主题色。0.35 起肉眼可辨，0.5 是"淡而可见"
STRENGTH = 0.50

#: 深色底板（tooltip / 关机菜单）的明度与饱和缩放：
#: 色相永远跟着 TINT 走，只是把这些深底压到"深但不糊"的位置
PLATE_DARK = {"tooltip": (0.210, 0.65), "tooltip_alt": (0.185, 0.65),
              "complementary": (0.130, 0.55)}

#: 底色主题名（小姐当前在用的那套）
SOURCE_NAME = "CurvedVolatile"

#: 需要染色的桌面主题文件（背景类；图标/按钮类一律不碰）
PLASMA_FILES = [
    "widgets/panel-background.svg",
    "widgets/panel-background.svgz",
    "widgets/background.svg",
    "widgets/background.svgz",
    "widgets/translucentbackground.svg",
    "widgets/translucentbackground.svgz",
    "widgets/tooltip.svg",
    "widgets/tooltip.svgz",
    "widgets/extender-background.svgz",
    # 下面这些是小组件里的底板：列表项、通用边框、输入框、便签
    "widgets/viewitem.svgz",
    "widgets/frame.svgz",
    "widgets/lineedit.svgz",
    "widgets/lineedit.svg",
    "widgets/notes.svgz",
    "dialogs/background.svg",
    "dialogs/background.svgz",
    "dialogs/krunner.svgz",
]

#: 配色方案里的背景组也要染色 —— 桌面小组件的内容区不是位图，是按这些色组画的，
#: 不染就还是一整片中性灰。值 = 染色浓度（保持亮度，只往主题色偏）。
COLOR_BACKGROUNDS = {
    "Colors:View": 0.45,
    "Colors:Window": 0.60,
    "Colors:Button": 0.45,
    "Colors:Header": 0.45,
    "WM": 0.45,
}

#: 小组件底板（background / translucentbackground）要单独处理：
#: 底本这两张是「26% 的白色高光」，叠在壁纸上就是灰 —— alpha 太低，
#: 光改色相没用。值 = alpha 提升倍率；颜色同时换成从中深度主题色派生的紫，
#: 形状和明暗层次仍由原 alpha 分布决定。
PLATE_FILES = {
    # 面板中心本身也是低 alpha 的中性高光。只做 hue 染色时叠到亮壁纸上
    # 仍然会发灰，因此和通知底板一样提高 alpha 并重建成主题色玻璃。
    "widgets/panel-background.svgz": 2.2,
    "widgets/panel-background.svg": 2.2,
    "widgets/background.svgz": 2.2,
    "widgets/background.svg": 2.2,
    "widgets/translucentbackground.svgz": 2.2,
    "widgets/translucentbackground.svg": 2.2,
    # 通知弹窗和部分右下角浮层使用 tooltip，而不是 background。
    # 原图 alpha 很低，叠在亮壁纸上会退成灰色，因此采用同样的玻璃增透处理。
    "widgets/tooltip.svgz": 1.8,
    "widgets/tooltip.svg": 1.8,
    "dialogs/background.svgz": 1.8,
    "dialogs/background.svg": 1.8,
    "dialogs/krunner.svgz": 1.8,
    "dialogs/krunner.svg": 1.8,
}

# 9 宫格小组件底板需要补中心图，面板自身已经有完整的 center 位图，
# 不要在面板处理后再用原始剖面覆盖掉增强后的主题色。
CENTER_INJECTION_FILES = {
    "widgets/background.svgz", "widgets/background.svg",
    "widgets/translucentbackground.svgz", "widgets/translucentbackground.svg",
    "dialogs/background.svgz", "dialogs/background.svg",
    "dialogs/krunner.svgz", "dialogs/krunner.svg",
}

#: 底板中心区的玻璃不透明度（0-255）。底本的 center 是渲染不出内容的矢量，
#: 中心透明 → Plasma 去模糊壁纸 → 灰。160 ≈ 63%：能看出紫调，又真的透光
#: （太高就像亚克力了）。想让位、怕糊可以把 9 宫格的地方调高。
PLATE_CENTER_ALPHA = 160

#: 窗口装饰：只染这个，按钮图标不染
DECORATION_FILE = "decoration.svg"

#: 主题自带配色（colors）里需要修的前景——底本这两处是"深色玻璃 + 看不见的字"
COMPLEMENTARY_FOREGROUNDS = {
    "ForegroundNormal": "240,234,250",
    "ForegroundInactive": "178,172,195",
    "ForegroundActive": "225,205,255",
    "ForegroundLink": "206,189,242",
    "ForegroundNegative": "255,150,175",
    "ForegroundNeutral": "245,205,140",
    "ForegroundPositive": "140,225,180",
    "ForegroundVisited": "215,170,250",
}

#: [Colors:Tooltip] 里要改写的键（底本: transparent / 太暗的灰 / 偏蓝的紫）
TOOLTIP_FOREGROUNDS = {
    "ForegroundNormal": "240,234,250",
    "ForegroundInactive": "178,172,195",
    "ForegroundActive": "225,205,255",
}


def rgb_to_hsv(rgb: tuple[int, int, int]) -> tuple[float, float, float]:
    r, g, b = (v / 255 for v in rgb)
    mx, mn = max(r, g, b), min(r, g, b)
    d = mx - mn
    if d == 0:
        h = 0.0
    elif mx == r:
        h = 60 * (((g - b) / d) % 6)
    elif mx == g:
        h = 60 * ((b - r) / d + 2)
    else:
        h = 60 * ((r - g) / d + 4)
    s = 0.0 if mx == 0 else d / mx
    return h, s, mx


def hsv_to_rgb(h: float, s: float, v: float) -> tuple[int, int, int]:
    c = v * s
    x = c * (1 - abs((h / 60) % 2 - 1))
    m = v - c
    seg = int(h // 60) % 6
    r, g, b = [(c, x, 0), (x, c, 0), (0, c, x), (0, x, c), (x, 0, c), (c, 0, x)][seg]
    return (int(round((r + m) * 255)), int(round((g + m) * 255)), int(round((b + m) * 255)))


def plate_color(tint: tuple[int, int, int], key: str) -> tuple[int, int, int]:
    """从主题色派生一块深色底板：色相不变，只压暗、收一点饱和度。

    这样换了 --tint，tooltip 和关机菜单的底也跟着变色，不会出现
    "玻璃是紫的、底板还是深蓝"的割裂。
    """
    h, s, _ = rgb_to_hsv(tint)
    v, sat_scale = PLATE_DARK[key]
    return hsv_to_rgb(h, min(1.0, s * sat_scale), v)


def tint_flat(rgb: tuple[int, int, int], tint: tuple[int, int, int],
              strength: float) -> tuple[int, int, int]:
    """给配色方案的背景保留可见的主题色相，同时保持原来的明度。

    旧算法把每个通道乘以一个接近 1 的系数。对粉色、橙色等浅色主题，
    三个系数非常接近，结果几乎还是中性灰，开始菜单和窗口内容区因此看起来
    像没有染色。这里改成在 HSV 中取主题色相，再按原背景的感知明度缩放，
    让低亮度玻璃仍然是深色，但色相不会被抹掉。
    """
    base_lum = 0.2126 * rgb[0] + 0.7152 * rgb[1] + 0.0722 * rgb[2]
    h, tint_sat, _ = rgb_to_hsv(tint)
    if base_lum <= 0 or tint_sat < 0.01 or strength <= 0:
        return rgb
    # 保留一部分浓度可避免低饱和主题再次退化成灰色，strength 仍控制整体力度。
    sat = min(0.72, max(0.30, tint_sat * (0.45 + 0.55 * strength)))
    v = base_lum / 255.0
    out = hsv_to_rgb(h, sat, v)
    out_lum = 0.2126 * out[0] + 0.7152 * out[1] + 0.0722 * out[2]
    if out_lum > 0:
        scale = base_lum / out_lum
        out = tuple(max(0, min(255, int(round(c * scale)))) for c in out)
    return out  # type: ignore[return-value]


def parse_rgb_str(value: str) -> tuple[int, int, int] | None:
    """'50,50,50' → (50,50,50)；'transparent' / '#rrggbbaa' 之类返回 None。"""
    parts = value.split(",")
    if len(parts) < 3:
        return None
    try:
        rgb = tuple(int(p) for p in parts[:3])
    except ValueError:
        return None
    if any(v < 0 or v > 255 for v in rgb):
        return None
    return rgb  # type: ignore[return-value]


def fmt_rgb(rgb: tuple[int, int, int]) -> str:
    return f"{rgb[0]},{rgb[1]},{rgb[2]}"


def complementary_group(tint: tuple[int, int, int]) -> str:
    bg = plate_color(tint, "complementary")
    alt = max(0, bg[0] - 24), max(0, bg[1] - 22), max(0, bg[2] - 24)
    lines = ["[Colors:Complementary]",
             f"BackgroundNormal={bg[0]},{bg[1]},{bg[2]}",
             f"BackgroundAlternate={alt[0]},{alt[1]},{alt[2]}",
             f"DecorationFocus={tint[0]},{tint[1]},{tint[2]}",
             f"DecorationHover={tint[0]},{tint[1]},{tint[2]}"]
    lines += [f"{k}={v}" for k, v in COMPLEMENTARY_FOREGROUNDS.items()]
    return "\n".join(lines)


def tooltip_backgrounds(tint: tuple[int, int, int]) -> dict[str, str]:
    out = {}
    for key, name in (("tooltip", "BackgroundNormal"), ("tooltip_alt", "BackgroundAlternate")):
        c = plate_color(tint, key)
        out[name] = fmt_rgb(c)
    return out


def selection_background(tint: tuple[int, int, int]) -> tuple[int, int, int]:
    """选中项的背景：直接用主题色本身。

    底本是亮蓝 `0,145,255`，不换的话小组件里选中的条目还是蓝的。
    主题色足够深，白字对比 5.7:1，过 AA。
    """
    # 浅色主题色直接作为选中背景时，白字会失去对比度。仅在需要时压暗，
    # 深色主题仍保持用户指定的原色。
    if contrast_with_white(tint) >= 4.5:
        return tint
    h, s, v = rgb_to_hsv(tint)
    for candidate_v in (0.70, 0.62, 0.55, 0.48, 0.42):
        candidate = hsv_to_rgb(h, s, min(v, candidate_v))
        if contrast_with_white(candidate) >= 4.5:
            return candidate
    return hsv_to_rgb(h, s, 0.38)


def contrast_with_white(rgb: tuple[int, int, int]) -> float:
    def channel(v: int) -> float:
        x = v / 255.0
        return x / 12.92 if x <= 0.03928 else ((x + 0.055) / 1.055) ** 2.4
    lum = 0.2126 * channel(rgb[0]) + 0.7152 * channel(rgb[1]) + 0.0722 * channel(rgb[2])
    return 1.05 / (lum + 0.05)


# ------------------------------------------------------------------ 路径 --

def real_home() -> Path:
    """沙箱里 $HOME 会被重定向到临时目录，那里没有真主题。

    逐个候选找"确实装着底本主题"的那个；一个都没有就退回真实家目录。
    """
    cands: list[Path] = []
    env_home = os.environ.get("HOME")
    if env_home:
        cands.append(Path(env_home))
    try:
        cands.append(Path(pwd.getpwuid(os.getuid()).pw_dir))
    except Exception:
        pass
    cands.append(Path.home())

    for cand in cands:
        share = cand / ".local" / "share"
        if (share / "plasma" / "desktoptheme" / SOURCE_NAME).is_dir():
            return cand
    return cands[0]


HOME = real_home()
DATA = HOME / ".local" / "share"
SRC_PLASMA = DATA / "plasma" / "desktoptheme" / SOURCE_NAME
SRC_AURORAE = DATA / "aurorae" / "themes" / SOURCE_NAME

ROOT = Path(__file__).resolve().parent
DIST = ROOT / "dist"


def log(msg: str) -> None:
    print(f"  {msg}")


def hex_rgb(h: str) -> tuple[int, int, int]:
    h = h.lstrip("#")
    return tuple(int(h[i:i + 2], 16) for i in (0, 2, 4))  # type: ignore[return-value]


# ------------------------------------------------------------ 图像染色核心 --

try:
    from PIL import Image, ImageDraw
except ImportError:  # pragma: no cover
    print("[!] 需要 Pillow：pip install --user Pillow / apt install python3-pil")
    raise SystemExit(1)


def tint_plate_image(img: "Image.Image", tint: tuple[int, int, int],
                     alpha_scale: float) -> "Image.Image":
    """小组件底板专用：换成主题色的紫，并把 alpha 提上来。

    底本这两张位图是「26% 的白色高光」——它们本身几乎没有颜色，只是把壁纸
    提亮一点点，所以叠出来是灰的。光改色相没用（26% 的紫仍是灰），必须
    同时提高不透明度。

    做法：
      · 颜色统一换成从中深度主题色派生的紫（`hue_scale` 收一点饱和度、压到
        中等亮度），但按原像素的**相对亮度**缩放，高光还是高光、阴影还是阴影；
      · alpha 乘 `alpha_scale`（上限 255），形状完全由原 alpha 分布决定。
    """
    img = img.convert("RGBA")
    px = img.load()
    w, h = img.size

    # 找出原图的亮度范围，用来保留明暗层次
    lums = []
    for y in range(h):
        for x in range(w):
            r, g, b, a = px[x, y]
            if a > 0:
                lums.append(0.2126 * r + 0.7152 * g + 0.0722 * b)
    if not lums:
        return img
    lmax = max(lums) or 1.0

    th, ts, _ = rgb_to_hsv(tint)
    # 浅色主题本身饱和度很低，直接按原饱和度生成会再次变成灰玻璃。
    # 给玻璃底保留一个最低色度，让 #E8C7FF 这类淡紫在亮壁纸上仍然可见。
    base_sat = min(0.72, max(0.35, ts * 0.75))
    # 中心主体使用浅色玻璃。0.42 会在亮壁纸上形成偏暗的紫框，
    # 0.62 更接近浅紫罗兰，同时仍保留玻璃的透明层次。
    base = hsv_to_rgb(th, base_sat, 0.62)

    out = img.copy()
    opx = out.load()
    for y in range(h):
        for x in range(w):
            r, g, b, a = px[x, y]
            if a == 0:
                opx[x, y] = (0, 0, 0, 0)
                continue
            rel = (0.2126 * r + 0.7152 * g + 0.0722 * b) / lmax
            k = 0.55 + 0.90 * rel          # 暗部压一点、高光提一点
            nr = min(255, int(round(base[0] * k)))
            ng = min(255, int(round(base[1] * k)))
            nb = min(255, int(round(base[2] * k)))
            na = min(255, int(round(a * alpha_scale)))
            opx[x, y] = (nr, ng, nb, na)
    return out


def tint_image(img: "Image.Image", tint: tuple[int, int, int], strength: float) -> "Image.Image":
    """保持亮度不变，只把颜色往主题色偏 —— "淡淡的主题色"该有的样子。

    做法：先把主题色归一化成纯"色度方向"（除以它自身的亮度），再按浓度混合：

        out = 原像素 × ((1 - s) + s × 色度方向)

    这个因子的亮度加权恰好等于 1，所以像素的感知亮度**一点不变**，
    只是色相/饱和度偏向了主题色。玻璃主体原本是中性灰(≈139)，成果就是
    同样亮度的蓝调 —— 不会发暗，也不会像早先那版一样几乎看不出来。
    alpha 全程不碰。
    """
    img = img.convert("RGBA")
    rgb = img.convert("RGB")
    alpha = img.getchannel("A")

    # 淡紫、淡粉这类主题色的原始饱和度很低。直接按亮度方向乘通道时，
    # 标题栏和开始菜单的半透明位图会被壁纸冲成灰色。先保留色相并设置
    # 一个最低色度，让所有玻璃层使用同一条可见的主题色方向。
    tint_h, tint_s, tint_v = rgb_to_hsv(tint)
    if tint_s < 0.35:
        tint = hsv_to_rgb(tint_h, 0.35, tint_v)
    tr, tg, tb = tint
    t_lum = 0.2126 * tr + 0.7152 * tg + 0.0722 * tb
    if t_lum <= 0:
        return img
    chroma = (tr / t_lum, tg / t_lum, tb / t_lum)
    # 中性灰位图的 alpha 通常只有 10%~35%，按原始 strength 染色后叠到
    # 壁纸上几乎看不出颜色。对低饱和玻璃适度放大染色量，让粉色、橙色等
    # 主题在真实桌面上仍然可见，同时保持 strength=1 的上限不变。
    effective_strength = min(1.0, strength * 1.35)
    factor = tuple((1.0 - effective_strength) + effective_strength * c
                   for c in chroma)

    chans = []
    for ch, f in zip(rgb.split(), factor):
        chans.append(ch.point(lambda v, f=f: min(255, int(round(v * f)))))
    out = Image.merge("RGB", tuple(chans))
    out.putalpha(alpha)
    return out


RE_IMAGE_EL = re.compile(r"<image\b[^>]*?/>", re.S)
RE_B64 = re.compile(r"data:image/(?:png|jpe?g|webp);base64,([A-Za-z0-9+/=\s]+)")


GLASS_GRAD_ID = "oceanmist-glass"


def _mix(a: tuple[int, int, int], b: tuple[int, int, int], t: float) -> tuple[int, int, int]:
    return tuple(int(round(a[i] * (1 - t) + b[i] * t)) for i in range(3))  # type: ignore[return-value]


def glass_stops(rgb: tuple[int, int, int], alpha: float) -> list[tuple[float, tuple[int, int, int], float]]:
    """玻璃底板的渐变停靠点：(位置, 颜色, 不透明度)。

    玻璃和亚克力的区别就在这张表：
      · 顶部一条明显的高光带（往白里掺、不透明度拉高），很快衰减；
      · 中段回到基础色；
      · 底部略微变暗 —— 光从上面来，底部自然暗一点。
    亚克力则是整块均匀的实心色。
    """
    light = _mix(rgb, (255, 255, 255), 0.52)
    dark = tuple(int(c * 0.74) for c in rgb)
    a = max(0.0, min(1.0, alpha))
    return [
        (0.000, light, min(1.0, a * 1.34)),   # 顶部高光带，不到全实
        (0.060, light, min(1.0, a * 1.02)),
        (0.220, rgb, a),                       # 回到基础色
        (0.640, rgb, a * 0.98),
        (1.000, dark, a * 0.92),               # 底部微暗
    ]


def draw_glass_png(size: int, radius: int, rgb: tuple[int, int, int],
                   alpha: float) -> "Image.Image":
    """画一块有光泽渐变的圆角玻璃（PNG 版，给 tooltip 底板用）。"""
    from PIL import ImageChops

    stops = glass_stops(rgb, alpha)
    img = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    px = img.load()

    def sample(t: float) -> tuple[tuple[int, int, int], int]:
        for i in range(len(stops) - 1):
            p0, c0, a0 = stops[i]
            p1, c1, a1 = stops[i + 1]
            if p0 <= t <= p1:
                k = 0.0 if p1 == p0 else (t - p0) / (p1 - p0)
                return _mix(c0, c1, k), int(round((a0 * (1 - k) + a1 * k) * 255))
        p, c, a = stops[-1]
        return c, int(round(a * 255))

    for y in range(size):
        col, a = sample(y / max(1, size - 1))
        for x in range(size):
            px[x, y] = col + (a,)

    # 顶部一道细亮边，玻璃感的关键
    d = ImageDraw.Draw(img, "RGBA")
    d.line([(radius, 1), (size - radius, 1)], fill=(255, 255, 255, 110), width=1)

    # 圆角裁切
    mask = Image.new("L", (size, size), 0)
    ImageDraw.Draw(mask).rounded_rectangle((0, 0, size - 1, size - 1), radius=radius, fill=255)
    img.putalpha(ImageChops.multiply(img.getchannel("A"), mask))

    # 一圈极淡的内描边，让边缘从背景里"立"起来
    ImageDraw.Draw(img, "RGBA").rounded_rectangle(
        (0, 0, size - 1, size - 1), radius=radius,
        outline=(255, 255, 255, 46), width=1)
    img.putalpha(ImageChops.multiply(img.getchannel("A"), mask))
    return img


def glass_gradient_svg(w: float, h: float, margin: float,
                       rgb: tuple[int, int, int], alpha: float) -> str:
    """生成一段 <linearGradient>：玻璃光泽（SVG 版，给底板中心用）。

    用 userSpaceOnUse，并且上下端点设在**中心区的边界**（margin 到 h-margin）——
    KSvg 的 9 宫格只会把 center 画在中间伸缩区，这样渐变正好完整覆盖它，
    拉伸时高光也还留在顶部。
    """
    stops = glass_stops(rgb, alpha)
    body = "".join(
        f'<stop offset="{p:.3f}" stop-color="rgb({c[0]},{c[1]},{c[2]})" '
        f'stop-opacity="{a:.3f}"/>'
        for p, c, a in stops)
    return (f'<linearGradient id="{GLASS_GRAD_ID}" gradientUnits="userSpaceOnUse" '
            f'x1="0" y1="{margin:.1f}" x2="0" y2="{h - margin:.1f}">{body}</linearGradient>')


def panel_glass_profile(src_plasma: Path) -> "Image.Image | None":
    """从任务栏的 `panel-background` 里抽出玻璃的垂直剖面。

    任务栏的 `center` 是真正的玻璃位图，而小组件的 `center` 是个渲染不出来的
    矢量 —— 这就是"任务栏像玻璃、小组件像亚克力"的根源。

    这里取任务栏 center 位图的中间一列（避开左右边缘高光），横向复制成一张
    方块图，得到"和任务栏同一种材质"的垂直渐变。后面染色再用。
    """
    for name in ("panel-background.svg", "panel-background.svgz"):
        p = src_plasma / "widgets" / name
        if not p.exists():
            continue
        text = read_any(p)
        for mo in RE_IMAGE_EL.finditer(text):
            el = mo.group(0)
            if not re.search(r'id="center"', el):
                continue
            bm = RE_B64.search(el)
            if not bm:
                continue
            try:
                img = Image.open(
                    BytesIO(base64.b64decode(re.sub(r"\s+", "", bm.group(1))))).convert("RGBA")
                img.load()
            except Exception:
                continue
            w, h = img.size
            col = img.crop((w // 2, 0, w // 2 + 1, h))
            return col.resize((h, h), Image.NEAREST)
    return None


def glass_center_png(profile: "Image.Image", tint: tuple[int, int, int],
                     size: int = 96) -> str:
    """把任务栏的玻璃剖面染成主题色，返回 data URI。"""
    img = profile.resize((size, size), Image.LANCZOS)
    # 中心材质不能只改 hue。原剖面的 alpha 很低，亮壁纸会把它冲成灰，
    # 因此沿用底板的增透染色，同时保留任务栏的明暗剖面。
    img = tint_plate_image(img, tint, 2.0)
    buf = BytesIO()
    img.save(buf, format="PNG", optimize=True)
    return "data:image/png;base64," + base64.b64encode(buf.getvalue()).decode("ascii")


def inject_solid_center(text: str, rgb: tuple[int, int, int], alpha: int,
                        gloss: bool = True, glass_uri: str | None = None) -> tuple[str, bool]:
    """给 9 宫格的中心区塞一块玻璃底板。

    为什么必须这么做：底本的 `widgets/background` 里 8 个边缘位图只是高光，
    中心 `center` 是个渲染不出来的矢量 path —— 等于中心是**透的**。Plasma 的
    applet 容器（`BasicAppletContainer.qml`）在中心透明时会走背景模糊
    （`blurBehindEnabled` 默认 true），模糊后的壁纸看起来就是一片灰。

    优先用 `glass_uri`（从任务栏 `panel-background` 抽出来的真实玻璃材质，
    染色后嵌入）——这样小组件和任务栏是**同一种玻璃**；没有材质时才退回
    自己画的渐变 / 纯色。
    """
    m = re.search(r'<svg[^>]*?width="([\d.]+)"[^>]*?height="([\d.]+)"', text)
    if not m:
        m2 = re.search(r'<svg[^>]*?viewBox="0 0 ([\d.]+) ([\d.]+)"', text)
        if not m2:
            return text, False
        w, h = float(m2.group(1)), float(m2.group(2))
    else:
        w, h = float(m.group(1)), float(m.group(2))

    # 从 hint 读边距，中心区边界就是注入 rect 的范围
    margin = 0.0
    for side in ("top", "bottom", "left", "right"):
        mo = re.search(r'<rect[^>]*\bid="hint-' + side + r'-margin"[^>]*?/?>', text)
        if not mo:
            continue
        el = mo.group(0)
        hgt = re.search(r'height="([\d.]+)"', el)
        wid = re.search(r'width="([\d.]+)"', el)
        v = hgt.group(1) if side in ("top", "bottom") and hgt else (wid.group(1) if wid else None)
        if v:
            margin = max(margin, float(v))

    # 去掉原来的 center（矢量 path / rect，渲染不出内容）
    text = re.sub(r'<[^>]*\bid="center"[^>]*/>', "", text)
    text = re.sub(r'<[^>]*\bid="center"[^>]*>.*?</[^>]+>', "", text, flags=re.S)

    cw, ch = max(0.0, w - 2 * margin), max(0.0, h - 2 * margin)
    a = alpha / 255

    if glass_uri:
        el = (f'<image id="center" x="{margin:g}" y="{margin:g}" '
              f'width="{cw:g}" height="{ch:g}" preserveAspectRatio="none" '
              f'xlink:href="{glass_uri}"/>')
    elif gloss:
        grad = glass_gradient_svg(w, h, margin, rgb, a)
        if "</defs>" in text:
            text = text.replace("</defs>", f"{grad}</defs>", 1)
        else:
            head = re.search(r'<svg[^>]*>', text)
            pos = head.end() if head else 0
            text = text[:pos] + f"<defs>{grad}</defs>" + text[pos:]
        el = (f'<rect id="center" x="{margin:g}" y="{margin:g}" '
              f'width="{cw:g}" height="{ch:g}" style="fill:url(#{GLASS_GRAD_ID});stroke:none"/>')
    else:
        el = (f'<rect id="center" x="{margin:g}" y="{margin:g}" '
              f'width="{cw:g}" height="{ch:g}" '
              f'style="fill:rgb({rgb[0]},{rgb[1]},{rgb[2]});'
              f'fill-opacity:{a:.3f};stroke:none"/>')

    idx = text.rfind("</svg>")
    if idx == -1:
        return text, False
    return text[:idx] + el + "\n" + text[idx:], True


def tint_svg_images(text: str, tint: tuple[int, int, int], strength: float,
                    plate_alpha: float | None = None) -> tuple[str, int]:
    """把 SVG 里所有内嵌位图染色后写回。返回 (新文本, 处理张数)。

    以整个 <image> 元素为单位处理，这样能按 id 跳过遮罩类（mask-*）——
    遮罩只管模糊区域，染色没意义还可能干扰区域判定。

    `plate_alpha` 不为 None 时走 `tint_plate_image`（小组件底板专用：
    换色 + 提不透明度），否则走普通的保亮度染色。
    """
    count = 0

    def repl(mo: re.Match[str]) -> str:
        nonlocal count
        el = mo.group(0)
        idm = re.search(r'id="([^"]+)"', el)
        if idm and idm.group(1).startswith("mask"):
            return el
        bm = RE_B64.search(el)
        if not bm:
            return el
        try:
            img = Image.open(BytesIO(base64.b64decode(re.sub(r"\s+", "", bm.group(1)))))
            img.load()
        except Exception:
            return el                   # 认不出来的就别动
        if plate_alpha is None:
            out = tint_image(img, tint, strength)
        else:
            out = tint_plate_image(img, tint, plate_alpha)
        buf = BytesIO()
        out.save(buf, format="PNG", optimize=True)
        new_uri = "data:image/png;base64," + base64.b64encode(buf.getvalue()).decode("ascii")
        count += 1
        return el[:bm.start()] + new_uri + el[bm.end():]

    return RE_IMAGE_EL.sub(repl, text), count


def read_any(path: Path) -> str:
    """按文件内容(而不是后缀)判断是否 gzip —— CurvedVolatile 里有 .svg 其实是 gzip 的。"""
    raw = path.read_bytes()
    if raw[:2] == b"\x1f\x8b":
        return gzip.decompress(raw).decode("utf-8")
    return raw.decode("utf-8")


def write_any(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.suffix == ".svgz":
        with gzip.open(path, "wt", encoding="utf-8", compresslevel=9) as fh:
            fh.write(text)
    else:
        path.write_text(text, encoding="utf-8")


# --------------------------------------------- PC3 tooltip 的底板（solid/）--

SOLID_TIP_SIZE = 64
SOLID_TIP_RADIUS = 7
SOLID_TIP_MARGIN = 6
SOLID_TIP_ALPHA = 215


def make_solid_tooltip(dst: Path, tint: tuple[int, int, int]) -> Path | None:
    """生成 solid/widgets/tooltip.svgz —— PC3 的 ToolTip 只认这一份。

    为什么要自己画一块：
      · 底本 CurvedVolatile 没有 `solid/` 这一层，于是 KSvg 借用系统默认主题
        的矢量图，那张图的填色由配色方案决定（`28,28,28` 近黑），弹出来就是
        个跟主题无关的黑框；
      · 而底本自己的 tooltip 是 18px 上边距，直接搬进 `solid/` 会让框比原来
        高一大截，像素级 9 宫格在小尺寸下也容易拉花。

    所以这里按标准 9 宫格自己做：圆角底板 + 6px 边距。

    颜色用 tint 直接派生的深底（`plate_color`），和 `[Colors:Tooltip]` 的
    BackgroundNormal 是同一个值 —— 换 `--tint` 时两者一起变，且不受底本
    玻璃原色相的干扰（底本的 tooltip 玻璃偏蓝，跟着它走会染出蓝紫而不是紫罗兰）。
    """
    rgb = plate_color(tint, "tooltip")
    size, radius = SOLID_TIP_SIZE, SOLID_TIP_RADIUS
    margin, alpha = SOLID_TIP_MARGIN, SOLID_TIP_ALPHA / 255

    img = draw_glass_png(size, radius, rgb, alpha)
    buf = BytesIO()
    img.save(buf, format="PNG", optimize=True)
    uri = "data:image/png;base64," + base64.b64encode(buf.getvalue()).decode("ascii")

    # KSvg 的边距靠这几块 hint 色块读出来：上下看高度、左右看宽度
    hints = [
        ("tile-center", 30, 30, 4, 4, "#ff6600"),
        ("top-margin", 30, 0, 4, margin, "#ff00ff"),
        ("bottom-margin", 30, size - margin, 4, margin, "#ff00ff"),
        ("left-margin", 0, 30, margin, 4, "#ff00ff"),
        ("right-margin", size - margin, 30, margin, 4, "#ff00ff"),
    ]
    hint_xml = "".join(
        f'  <rect id="hint-{name}" x="{x}" y="{y}" width="{w}" height="{h}" '
        f'style="fill:{fill}"/>\n'
        for name, x, y, w, h, fill in hints)

    svg = (
        f'<?xml version="1.0" encoding="UTF-8" standalone="no"?>\n'
        f'<svg xmlns="http://www.w3.org/2000/svg" '
        f'xmlns:xlink="http://www.w3.org/1999/xlink" '
        f'width="{size}" height="{size}" viewBox="0 0 {size} {size}">\n'
        f'  <image id="center" x="0" y="0" width="{size}" height="{size}" '
        f'xlink:href="{uri}"/>\n'
        f'{hint_xml}'
        f'</svg>\n')

    out = dst / "solid" / "widgets" / "tooltip.svgz"
    write_any(out, svg)
    log(f"tooltip 玻璃：rgb{rgb} 不透明度 {alpha:.0%} · {margin}px 边距 → solid/widgets/tooltip.svgz")
    return out


# ------------------------------------------------------- 桌面主题（Plasma）--

def patch_theme_colors(path: Path, tint: tuple[int, int, int]) -> list[str]:
    """补齐 / 修正主题自带的 colors 文件，返回改动说明。

    Plasma 自己绘制的弹窗和 tooltip 按这份配色取色，底本（CurvedVolatile）里有两处
    会让人「看不清」：

      · 缺 [Colors:Complementary] 组。Plasma 的 tooltip 与注销/关机对话框都按
        Complementary 色组取前景，缺了就回落到全局配色 —— 全局那组前景是黑的，
        落在深色玻璃上就是黑底黑字；
      · [Colors:Tooltip] 的 ForegroundNormal=transparent、ForegroundInactive=107,104,95，
        在深色 tooltip 玻璃上等于没有文字。
    """
    changes: list[str] = []
    lines = path.read_text(encoding="utf-8").splitlines()
    out: list[str] = []
    group = ""
    has_complementary = False
    fixed: set[tuple[str, str]] = set()

    tooltip_bg = tooltip_backgrounds(tint)
    selection_bg = selection_background(tint)

    def want(g: str, key: str, cur: str) -> str | None:
        if g == "Colors:Tooltip":
            if key in TOOLTIP_FOREGROUNDS:
                return TOOLTIP_FOREGROUNDS[key]
            if key in tooltip_bg:
                return tooltip_bg[key]
        # 小组件内容区等：按底本的值现算，保证"保持亮度、只偏色相"
        if g in COLOR_BACKGROUNDS and key in ("BackgroundNormal", "BackgroundAlternate",
                                              "activeBackground", "inactiveBackground"):
            rgb = parse_rgb_str(cur)
            if rgb is not None:
                new = tint_flat(rgb, tint, COLOR_BACKGROUNDS[g])
                if new != rgb:
                    return fmt_rgb(new)
        if g == "Colors:Selection" and key in ("BackgroundNormal", "BackgroundAlternate"):
            return fmt_rgb(selection_bg)
        # 底本这两处是占位符 / 蓝色，跟着主题色走
        if g in ("Colors:Button", "Colors:Selection", "Colors:View", "Colors:Window") \
                and key in ("DecorationFocus", "DecorationHover") \
                and (cur.startswith("#") or parse_rgb_str(cur) != tint):
            return fmt_rgb(tint)
        if g == "Colors:Selection" and key in ("ForegroundActive", "ForegroundLink"):
            return "255,255,255"
        return None

    for line in lines:
        s = line.strip()
        if s.startswith("[") and s.endswith("]"):
            group = s[1:-1]
            if group == "Colors:Complementary":
                has_complementary = True
            out.append(line)
            continue
        if "=" in s:
            key, value = s.split("=", 1)
            key, value = key.strip(), value.strip()
            new = want(group, key, value)
            if new is not None and new != value and (group, key) not in fixed:
                out.append(f"{key}={new}")
                fixed.add((group, key))
                changes.append(f"[{group}] {key}: {value} → {new}")
                continue
        out.append(line)

    if not has_complementary:
        out += ["", complementary_group(tint)]
        changes.append("[Colors:Complementary] 补齐（深底 + 亮前景）")

    path.write_text("\n".join(out) + "\n", encoding="utf-8")
    return changes


def make_plasma_theme(tint: tuple[int, int, int], strength: float) -> Path:
    dst = DIST / "plasma" / "desktoptheme" / THEME_ID
    if dst.exists():
        shutil.rmtree(dst)
    shutil.copytree(SRC_PLASMA, dst)

    total_imgs = 0
    touched = 0

    # 从任务栏的 panel-background 抽出玻璃材质，小组件底板复用同一种玻璃
    profile = panel_glass_profile(SRC_PLASMA)
    glass_uri = None
    if profile is not None:
        glass_uri = glass_center_png(profile, tint)
        log("玻璃材质：取自 panel-background 的 center（与任务栏同源）")
    else:
        log("⚠ 没找到 panel-background 的玻璃材质，退回自绘渐变")

    for rel in PLASMA_FILES:
        f = dst / rel
        if not f.exists():
            continue
        text = read_any(f)
        new, n = tint_svg_images(text, tint, strength, PLATE_FILES.get(rel))
        if rel in CENTER_INJECTION_FILES:
            # 中心区补上与任务栏同源的玻璃：底本的 center 是渲染不出内容的矢量，
            # 中心透 → Plasma 会去模糊壁纸 → 看着就是灰
            plate_rgb = plate_color(tint, "tooltip")
            new, injected = inject_solid_center(new, plate_rgb, PLATE_CENTER_ALPHA,
                                                glass_uri=glass_uri)
            if injected:
                src = "任务栏同源玻璃" if glass_uri else "自绘渐变"
                log(f"  中心区补玻璃（{src}）  {rel}")
        if n == 0:
            continue
        write_any(f, new)
        total_imgs += n
        touched += 1
        if rel in PLATE_FILES:
            log(f"底板 {n:2d} 张（换色 + alpha×{PLATE_FILES[rel]}）  {rel}")
        else:
            log(f"染色 {n:2d} 张  {rel}")
    log(f"桌面主题：{touched} 个文件 / {total_imgs} 张位图")

    # ---- colors：修好「深色玻璃上看不清的文字」----
    colors_path = dst / "colors"
    if colors_path.exists():
        for change in patch_theme_colors(colors_path, tint):
            log(f"配色 {change}")

    # ---- solid/：PC3 的 tooltip 只认这一份，缺了就借用系统默认主题的黑框 ----
    make_solid_tooltip(dst, tint)

    # ---- metadata.json（Plasma 6 原生格式；底本只有旧式 metadata.desktop）----
    meta = {
        "KPackageStructure": "Plasma/Theme",
        "X-Plasma-API": "5.0",
        "KPlugin": {
            "Id": THEME_ID,
            "Name": THEME_NAME,
            "Name[zh_CN]": THEME_NAME_ZH,
            "Description": "CurvedVolatile 的染色版：一样的透明玻璃，只是多了一层淡淡的主题色",
            "Description[zh_CN]": "CurvedVolatile 的染色版：同样的透明玻璃，多一层淡淡主题色薄雾",
            "Category": "Plasma Theme",
            "EnabledByDefault": False,
            "License": "GPL-3.0",
            "Version": THEME_VERSION,
            "Authors": [
                {"Name": "Linlinxza（CurvedVolatile 原作者）"},
                {"Name": "lanweike（染色与打包）"},
            ],
        },
    }
    (dst / "metadata.json").write_text(
        json.dumps(meta, ensure_ascii=False, indent=4) + "\n", encoding="utf-8")
    return dst


# ------------------------------------------------------ 窗口装饰（Aurorae）--

def make_aurorae(tint: tuple[int, int, int], strength: float) -> Path:
    dst = DIST / "aurorae" / "themes" / THEME_ID
    if dst.exists():
        shutil.rmtree(dst)
    shutil.copytree(SRC_AURORAE, dst)

    # 只染装饰本身，按钮/图标保持原作者的设计
    deco_path = dst / DECORATION_FILE
    text = deco_path.read_text(encoding="utf-8")
    new, n = tint_svg_images(text, tint, strength)
    deco_path.write_text(new, encoding="utf-8")
    log(f"窗口装饰：染色 {n} 张玻璃图（{DECORATION_FILE}）")
    # KWin/Aurorae 的包结构校验要求 decoration.svgz
    with gzip.open(dst / "decoration.svgz", "wt", encoding="utf-8", compresslevel=9) as fh:
        fh.write(new)

    # rc 原样保留 —— 布局、圆角、按钮宽度、文字颜色全都维持现状，
    # 这样"和现在一样"是字面意义上的
    src_rc = SRC_AURORAE / f"{SOURCE_NAME}rc"
    if src_rc.exists():
        shutil.copy2(src_rc, dst / f"{THEME_ID}rc")
    for old in dst.glob(f"{SOURCE_NAME}rc"):
        old.unlink()
    log(f"布局配置：沿用 {SOURCE_NAME}rc（标题栏高度、边框、按钮宽度都没变）")

    meta = f"""[Desktop Entry]
Name={THEME_NAME}
Name[zh_CN]={THEME_NAME_ZH}
Comment=CurvedVolatile 染色版：半透明标题栏 + 淡淡的主题色
Comment[en]=Tinted variant of CurvedVolatile: translucent titlebar with a soft accent tint
X-KDE-PluginInfo-Name={THEME_ID}
X-KDE-PluginInfo-Author=Linlinxza (original CurvedVolatile) / lanweike (tint)
X-KDE-PluginInfo-Email=
X-KDE-PluginInfo-Website=
X-KDE-PluginInfo-Version={THEME_VERSION}
X-KDE-PluginInfo-License=GPL v3
X-KDE-PluginInfo-Category=
X-KDE-PluginInfo-Depends=
X-KDE-PluginInfo-EnabledByDefault=false
"""
    for f in dst.glob("metadata.desktop"):
        f.unlink()
    (dst / "metadata.desktop").write_text(meta, encoding="utf-8")
    return dst


# ---------------------------------------------------------------- 预览图 --

def build_preview(tint: tuple[int, int, int], strength: float) -> Path | None:
    try:
        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
        import sys as _sys
        from PyQt6.QtCore import QBuffer, QByteArray
        from PyQt6.QtGui import QGuiApplication, QImage, QImageReader
        from PIL import ImageDraw, ImageFilter
    except Exception as exc:  # pragma: no cover
        log(f"⚠  预览图跳过（{type(exc).__name__}）")
        return None

    _app = QGuiApplication.instance() or QGuiApplication([sys.argv[0]])
    W, H = 980, 600

    bg = Image.new("RGB", (W, H))
    px = bg.load()
    for y in range(H):
        t = y / (H - 1)
        for x in range(W):
            u = (x / W) * 0.35 + t * 0.65
            d = ((x - W * 0.70) ** 2 + (y - H * 0.32) ** 2) ** 0.5
            glow = max(0.0, 1.0 - d / (W * 0.45)) ** 2 * 0.6
            px[x, y] = (
                min(255, int(18 + (96 - 18) * u + 130 * glow)),
                min(255, int(50 + (172 - 50) * u + 118 * glow)),
                min(255, int(80 + (208 - 80) * u + 96 * glow)),
            )

    def render(path: Path, strip: str | None = None) -> "Image.Image | None":
        if not path.exists():
            return None
        text = read_any(path)
        text = re.sub(r'<rect[^>]*id="hint-[^"]*"[^>]*/>', "", text, flags=re.S)
        if strip:
            # 同坐标叠了好多状态层，普通人只能看到最上面那层，采样前先摘掉
            text = re.sub(strip, "", text, flags=re.S)
        buf = QBuffer()
        buf.setData(QByteArray(text.encode("utf-8")))
        buf.open(QBuffer.OpenModeFlag.ReadOnly)
        img = QImageReader(buf).read()
        buf.close()
        if img.isNull():
            return None
        img = img.convertToFormat(QImage.Format.Format_RGBA8888)
        ptr = img.constBits()
        ptr.setsize(img.sizeInBytes())
        return Image.frombuffer("RGBA", (img.width(), img.height()), bytes(ptr),
                                "raw", "RGBA", img.bytesPerLine(), 1)

    def dominant(img: "Image.Image | None") -> tuple[int, int, int, int]:
        """按 alpha 加权求平均 —— 玻璃中间是主色，边缘阴影不该拉低结果。"""
        if img is None:
            return (0, 0, 0, 0)
        px = img.load()
        w, h = img.size
        s = [0.0, 0.0, 0.0]
        wa = 0.0
        for j in range(0, h, max(1, h // 64)):
            for i in range(0, w, max(1, w // 64)):
                r, g, b, a = px[i, j]
                if a < 8:
                    continue
                wgt = a / 255.0
                s[0] += r * wgt
                s[1] += g * wgt
                s[2] += b * wgt
                wa += wgt
        if wa == 0:
            return (0, 0, 0, 0)
        return (int(s[0] / wa), int(s[1] / wa), int(s[2] / wa), 150)

    tdir = DIST / "plasma" / "desktoptheme" / THEME_ID
    aroot = DIST / "aurorae" / "themes" / THEME_ID
    panel = render(tdir / "widgets" / "panel-background.svg")
    dialog = render(tdir / "dialogs" / "background.svgz")
    deco = render(aroot / DECORATION_FILE,
                  strip=r'<image[^>]*id="(?:mask-[^"]*|decoration-(?:inactive|maximized)[^"]*)"[^>]*/>')
    close_btn = render(aroot / "close.svg")

    panel_rgba = dominant(panel)
    dialog_rgba = dominant(dialog)
    title_rgba = dominant(deco)

    canvas = bg.convert("RGBA")

    def frosted(box, rgba) -> None:
        nonlocal canvas
        x, y, w, h = box
        region = canvas.crop((x, y, x + w, y + h)).filter(ImageFilter.GaussianBlur(18))
        region.alpha_composite(Image.new("RGBA", (w, h), rgba))
        canvas.alpha_composite(region, (x, y))

    B, TH = 8, 40                      # 与 CurvedVolatile 的边框/标题栏尺度接近
    wx, wy, ww = 478, 92, 430
    wh = TH + 268

    frosted((52, 96, 352, 330), dialog_rgba)
    frosted((0, H - 58, W, 58), panel_rgba)
    frosted((wx, wy, ww, TH), title_rgba)

    draw = ImageDraw.Draw(canvas)
    draw.rectangle([wx + B, wy + TH, wx + ww - B - 1, wy + wh - 1], fill=(38, 38, 38, 255))
    fg, sub = (232, 236, 240), (150, 154, 160)
    draw.text((wx + B + 16, wy + 12), "OceanMist  ·  海洋薄雾", fill=(255, 255, 255))
    for i, txt in enumerate(["General", "Appearance", "Window Decorations", "Shortcuts", "About"]):
        draw.text((wx + B + 20, wy + TH + 22 + i * 26), txt, fill=fg if i == 2 else sub)
    draw.text((wx + B + 20, wy + wh - 40), "内容区由应用绘制，标题栏/面板只负责玻璃", fill=sub)

    if close_btn is not None:
        canvas.alpha_composite(close_btn, (wx + ww - B - 16 - close_btn.width,
                                           wy + (TH - close_btn.height) // 2))
    for i in range(6):
        canvas.alpha_composite(Image.new("RGBA", (26, 26), (255, 255, 255, 34)), (72, 132 + i * 34))
        canvas.alpha_composite(Image.new("RGBA", (170, 12), (255, 255, 255, 42)), (110, 138 + i * 34))
    for i in range(7):
        canvas.alpha_composite(Image.new("RGBA", (28, 28), (255, 255, 255, 48)), (28 + i * 46, H - 58 + 15))

    out = DIST / f"preview-{THEME_ID}.png"
    canvas.convert("RGB").save(out)
    log(f"预览图 → {out.relative_to(ROOT)}")
    log(f"实测玻璃色：面板 rgba{panel_rgba} / 标题栏 rgba{title_rgba}")
    return out


# ------------------------------------------------------------------ 校验 --

def parse_colors(path: Path) -> dict[str, dict[str, str]]:
    """读配色文件成 {组名: {键: 值}}。"""
    groups: dict[str, dict[str, str]] = {}
    cur = ""
    for line in path.read_text(encoding="utf-8").splitlines():
        s = line.strip()
        if s.startswith("[") and s.endswith("]"):
            cur = s[1:-1]
            groups.setdefault(cur, {})
        elif cur and "=" in s:
            k, v = s.split("=", 1)
            groups[cur][k.strip()] = v.strip()
    return groups


def parse_rgb(value: str) -> tuple[int, int, int]:
    parts = [int(v) for v in value.split(",")[:3]]
    while len(parts) < 3:
        parts.append(0)
    return parts[0], parts[1], parts[2]


def contrast(a: tuple[int, int, int], b: tuple[int, int, int]) -> float:
    """WCAG 对比度（1:1 到 21:1）。"""
    def lum(c: tuple[int, int, int]) -> float:
        def ch(v: int) -> float:
            v /= 255
            return v / 12.92 if v <= 0.03928 else ((v + 0.055) / 1.055) ** 2.4
        return 0.2126 * ch(c[0]) + 0.7152 * ch(c[1]) + 0.0722 * ch(c[2])

    la, lb = lum(a), lum(b)
    hi, lo = max(la, lb), min(la, lb)
    return (hi + 0.05) / (lo + 0.05)


def verify() -> bool:
    ok = True
    print("[自检]")
    dp = DIST / "plasma" / "desktoptheme" / THEME_ID
    da = DIST / "aurorae" / "themes" / THEME_ID
    for f in list(dp.rglob("*.svg")) + list(da.rglob("*.svg")):
        try:
            ET.fromstring(read_any(f))
        except (ET.ParseError, UnicodeDecodeError) as exc:
            ok = False
            print(f"  ✗ {f.relative_to(DIST)}: {exc}")
    for f in list(dp.rglob("*.svgz")) + list(da.rglob("*.svgz")):
        try:
            ET.fromstring(read_any(f))
        except ET.ParseError as exc:
            ok = False
            print(f"  ✗ {f.relative_to(DIST)}: {exc}")
    print(f"  SVG 全部 well-formed: {'是 ✓' if ok else '否 ✗'}")

    deco = (da / DECORATION_FILE).read_text(encoding="utf-8")
    need = ["decoration-top", "decoration-center", "decoration-inactive-top"]
    missing = [n for n in need if f'id="{n}"' not in deco]
    print(f"  装饰元素齐全: {'是 ✓' if not missing else '缺 ' + str(missing)}")
    ok = ok and not missing

    for f in (f"{THEME_ID}rc", "metadata.desktop", DECORATION_FILE, "decoration.svgz"):
        if not (da / f).exists():
            print(f"  ✗ 缺 {f}")
            ok = False
            break
    if not (dp / "metadata.json").exists():
        print("  ✗ 缺 plasma metadata.json")
        ok = False

    cols = parse_colors(dp / "colors")
    problems = []
    checked = ("Colors:Tooltip", "Colors:Complementary", "Colors:Button",
               "Colors:View", "Colors:Window", "Colors:Selection")
    for group in checked:
        g = cols.get(group, {})
        fg = g.get("ForegroundNormal")
        bg = g.get("BackgroundNormal")
        if fg is None:
            problems.append(f"{group} 缺前景")
            continue
        if fg in ("transparent", ""):
            problems.append(f"{group} 前景是 transparent")
            continue
        if bg and parse_rgb_str(bg):
            ratio = contrast(parse_rgb(fg), parse_rgb(bg))
            if ratio < 4.5:
                problems.append(f"{group} 对比度只有 {ratio:.1f}:1")
    if "[Colors:Complementary]" not in (dp / "colors").read_text(encoding="utf-8"):
        problems.append("缺 [Colors:Complementary]")
    print(f"  配色对比度全部 ≥4.5:1: {'是 ✓' if not problems else '否 ✗ ' + '；'.join(problems)}")
    ok = ok and not problems

    # 背景有没有真的染上色：任意主题色都适用，不能只检查紫色的 b-r。
    # 粉色、橙色等主题可能是 r 最大，因此检查通道范围即可。
    flat = []
    for group in COLOR_BACKGROUNDS:
        g = cols.get(group, {})
        for key in ("BackgroundNormal", "activeBackground"):
            v = g.get(key)
            rgb = parse_rgb_str(v) if v else None
            if rgb is None:
                continue
            if max(rgb) - min(rgb) < 6:
                flat.append(f"{group}.{key}={v}")
    if flat:
        problems.append("没染上色：" + "、".join(flat))
    print(f"  小组件/窗口底色已染: {'是 ✓' if not flat else '否 ✗ ' + '；'.join(flat)}")
    ok = ok and not flat

    solid_tip = dp / "solid" / "widgets" / "tooltip.svgz"
    print(f"  tooltip 实心版: {'有 ✓' if solid_tip.exists() else '缺 ✗（会借用系统默认主题的黑框）'}")
    ok = ok and solid_tip.exists()

    # 小组件底板中心要有内容（否则 Plasma 会去模糊壁纸，看着就是灰），
    # 且应当是半透明玻璃（任务栏那种 ~33%），不是纯色亚克力
    plate = dp / "widgets" / "background.svgz"
    if plate.exists():
        text = read_any(plate)
        center = re.search(r'<[^>]*\bid="center"[^>]*?/?>', text)
        grad = re.search(r'<linearGradient id="' + GLASS_GRAD_ID + r'".*?</linearGradient>',
                         text, re.S)
        kind, op = "缺", 0.0
        if center:
            el = center.group(0)
            if el.startswith("<image"):
                kind, op = "任务栏同源玻璃", 1.0
            else:
                mo = re.search(r'fill-opacity:([\d.]+)', el)
                if "url(#" in el and grad:
                    for s in re.finditer(r'stop-opacity="([\d.]+)"', grad.group(0)):
                        op = max(op, float(s.group(1)))
                    kind = "自绘渐变"
                elif mo:
                    op = float(mo.group(1))
                    kind = "纯色"
        ok_center = kind != "缺" and op >= 0.2
        print(f"  底板中心玻璃: {kind} ✓" if ok_center
              else f"  底板中心玻璃: 否 ✗（{kind}，不透明度 {op:.0%}）")
        ok = ok and ok_center
    else:
        print("  底板中心玻璃: 缺 background.svgz ✗")
        ok = False
    return ok


# ------------------------------------------------------------------ 主流程 --

def write_installer() -> None:
    (ROOT / "install.sh").write_text("""#!/bin/sh
# 把 dist/ 里的主题装进当前用户目录（幂等，可重复运行）
set -eu
HERE=$(cd "$(dirname "$0")" && pwd)
DEST="${XDG_DATA_HOME:-$HOME/.local/share}"

for d in plasma/desktoptheme aurorae/themes; do
    [ -d "$HERE/dist/$d" ] || continue
    mkdir -p "$DEST/$d"
    for t in "$HERE/dist/$d"/*; do
        [ -d "$t" ] || continue
        name=$(basename "$t")
        rm -rf "$DEST/$d/$name"
        cp -r "$t" "$DEST/$d/$name"
        echo "装好：$DEST/$d/$name"
    done
done

kbuildsycoca6 >/dev/null 2>&1 || true

# Plasma 会按 主题ID+版本号 缓存主题（plasma_theme_<id>_v<ver>.kcache），
# 不清掉的话换了内容也可能还显示旧样子
CACHE="${XDG_CACHE_HOME:-$HOME/.cache}"
rm -f "$CACHE"/plasma_theme_OceanMist*.kcache "$CACHE/ksvg-elements"

cat <<'EOF'

装好了。在「系统设置」里选：
  · 外观 → Plasma 样式 → OceanMist
  · 外观 → 窗口装饰   → OceanMist

或者直接跑 ./apply.sh 立刻切换（需要有正在运行的 Plasma 会话）。

注意：Plasma 不监视主题的 colors 文件，改了配色必须让主题重新加载一次，
否则会出现"框变了、字还是黑的"。./apply.sh 会自动切到别的主题再切回来；
还不行就用 ./apply.sh --restart 重启 plasmashell。
EOF
""", encoding="utf-8")
    (ROOT / "install.sh").chmod(0o755)


def main() -> int:
    global TINT, STRENGTH
    args = sys.argv[1:]
    i = 0
    while i < len(args):
        if args[i] == "--tint" and i + 1 < len(args):
            TINT = args[i + 1]
            i += 2
        elif args[i] == "--strength" and i + 1 < len(args):
            STRENGTH = float(args[i + 1])
            i += 2
        else:
            print(f"[!] 不认识的参数：{args[i]}")
            return 2

    if not SRC_PLASMA.is_dir() or not SRC_AURORAE.is_dir():
        print(f"[!] 找不到底本主题 {SOURCE_NAME}")
        print(f"    期待：{SRC_PLASMA}\n          {SRC_AURORAE}")
        return 1

    tint = hex_rgb(TINT)
    print(f"{THEME_ID} 生成器")
    print(f"  底本：{SOURCE_NAME}（{SRC_PLASMA}）")
    print(f"  主题色 {TINT} {tint}  染色浓度 {STRENGTH}")

    DIST.mkdir(exist_ok=True)
    for sub in ("plasma", "aurorae"):
        p = DIST / sub
        if p.exists():
            shutil.rmtree(p)
    for old in DIST.glob("preview-*.png"):
        old.unlink()

    print(f"\n[{THEME_ID}]")
    make_plasma_theme(tint, STRENGTH)
    make_aurorae(tint, STRENGTH)
    build_preview(tint, STRENGTH)
    ok = verify()
    write_installer()
    print(f"\n{'完成 ✓' if ok else '有告警，见上 ✗'}   ./install.sh 安装，./apply.sh 切换")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
