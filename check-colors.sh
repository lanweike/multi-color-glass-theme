#!/bin/sh
# 诊断：tooltip / 关机菜单到底在用哪套颜色。
# 需要在正在运行的 Plasma 会话里的终端执行（会顺带打印一次"新进程看到的颜色"）。
set -eu

VARIANT="OceanMist"
DATA="${XDG_DATA_HOME:-$HOME/.local/share}"
THEME="$DATA/plasma/desktoptheme/$VARIANT"
GLOBAL="${XDG_CONFIG_HOME:-$HOME/.config}/kdeglobals"

echo "=== 1. 当前 Plasma 样式"
kreadconfig6 --file plasmarc --group Theme --key name 2>/dev/null || echo "  （读不到 plasmarc）"

echo
echo "=== 2. 主题 colors 里的 tooltip 组（Plasma 自己画的 tooltip 用这组）"
if [ -f "$THEME/colors" ]; then
    awk '/^\[Colors:Tooltip\]/{f=1;next} f&&/^\[/{f=0} f&&/Foreground|Background/' "$THEME/colors"
else
    echo "  缺 $THEME/colors"
fi

echo
echo "=== 3. 全局配色里的 Complementary 组（关机/注销菜单用这组）"
awk '/^\[Colors:Complementary\]/{f=1;next} f&&/^\[/{f=0} f&&/ForegroundNormal/' "$GLOBAL" 2>/dev/null \
    || echo "  读不到 $GLOBAL"

echo
echo "=== 3b. 主题 colors 里的背景组（桌面小组件的内容区按这些画）"
if [ -f "$THEME/colors" ]; then
    for g in "Colors:Window" "Colors:View" "Colors:Button" "Colors:Selection"; do
        awk -v g="[$g]" '$0==g{f=1;next} f&&/^\[/{f=0} f&&/^BackgroundNormal/' "$THEME/colors" \
            | sed "s/^/  $g /"
    done
fi

echo
echo "=== 4. tooltip 底板文件"
if [ -f "$THEME/solid/widgets/tooltip.svgz" ]; then
    ls -l "$THEME/solid/widgets/tooltip.svgz"
    python3 - "$THEME/solid/widgets/tooltip.svgz" <<'PY' 2>/dev/null || true
import gzip, re, sys
raw = open(sys.argv[1], "rb").read()
t = gzip.decompress(raw).decode() if raw[:2] == b"\x1f\x8b" else raw.decode()
# KSvg 读上下边距看 hint 的 height，读左右边距看 hint 的 width
out = []
for m in re.finditer(r'id="hint-(top|bottom|left|right)-margin"[^>]*?width="(\d+)" height="(\d+)"', t):
    side, w, h = m.group(1), int(m.group(2)), int(m.group(3))
    out.append(f"{side}={(h if side in ('top', 'bottom') else w)}px")
print("  边距:", ", ".join(out))
PY
else
    echo "  缺 solid/widgets/tooltip.svgz（PC3 的 tooltip 会借用系统默认主题的黑框）"
fi

echo
echo "=== 5. 缓存"
ls -l "${XDG_CACHE_HOME:-$HOME/.cache}"/plasma_theme_${VARIANT}*.kcache 2>/dev/null \
    || echo "  （没有 $VARIANT 的主题缓存，下次会被重建）"

echo
echo "结论：如果上面 2 里的 ForegroundNormal 已经是亮色、3 里也是亮色，"
echo "      但你看到的还是黑字，那就是 plasmashell 握着旧调色板 —— 跑："
echo "        ./apply.sh --restart"
