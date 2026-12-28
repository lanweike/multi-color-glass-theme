#!/bin/sh
# 在正在运行的 Plasma 会话里切到 OceanMist（需要有 GUI 会话；headless 下会静默跳过）
set -eu

VARIANT="OceanMist"
HERE=$(cd "$(dirname "$0")" && pwd)
DEST="${XDG_DATA_HOME:-$HOME/.local/share}"

[ -d "$HERE/dist/plasma/desktoptheme/$VARIANT" ] || { echo "还没生成，先跑 ./make-theme.py"; exit 1; }
[ -d "$DEST/plasma/desktoptheme/$VARIANT" ] || { echo "还没安装，先跑 ./install.sh"; exit 1; }

# ---- Plasma 样式 ----------------------------------------------------------
# 关键：Plasma 只监视 plasmarc，**不监视主题的 colors 文件**（见 libplasma 的
# theme_p.cpp：只有 plasmarc 变化或应用调色板变化才会重建 KColorScheme）。
# 也就是说"主题名字没变"时再 apply 一次，配色根本不会重新读，改了 colors
# 也看不到效果 —— 而 SVG 是会跟着文件变的，于是出现"框变了、字还是黑的"。
# 所以同名时要先切到别的主题、隔一会儿再切回来，强制走一遍 setThemeName()。
# 两次写入之间必须留间隔：KConfigWatcher 是异步的，连着写会被合并成一次。
CUR=$(kreadconfig6 --file plasmarc --group Theme --key name 2>/dev/null || echo "")
if [ "$CUR" = "$VARIANT" ]; then
    ALT="default"
    [ "$CUR" = "default" ] && ALT="breeze-light"
    echo "→ 当前已经是 $VARIANT，先切到 $ALT 再切回来（强制重读主题配色）"
    plasma-apply-desktoptheme "$ALT" >/dev/null 2>&1 || true
    sleep 2
fi
echo "→ Plasma 样式：$VARIANT"
plasma-apply-desktoptheme "$VARIANT" 2>/dev/null || \
    echo "  （当前没有可用的 Plasma 会话，跳过）"

if [ "${1:-}" = "--restart" ]; then
    # plasmashell 在 Plasma 6 里由 systemd 用户服务托管，重启它最干净：
    # 换掉进程就会重新读主题 colors，tooltip 的文字颜色才会真正更新。
    echo "→ 重启 plasmashell（面板会闪一下）"
    if command -v systemctl >/dev/null 2>&1 && \
       systemctl --user is-enabled plasma-plasmashell.service >/dev/null 2>&1; then
        systemctl --user restart plasma-plasmashell.service || true
    else
        kquitapp6 plasmashell >/dev/null 2>&1 || killall plasmashell >/dev/null 2>&1 || true
        sleep 1
        setsid plasmashell >/dev/null 2>&1 </dev/null &
    fi
    sleep 2
fi

# 注意：窗口装饰用的是 aurorae.v2 插件，主题 ID 要带 __aurorae__svg__ 前缀。
# 这几个值就是从你现在的 kwinrc 里抄的，只把主题名换掉。
echo "→ 窗口装饰：$VARIANT"
kwriteconfig6 --file kwinrc --group org.kde.kdecoration2 --key library "org.kde.kwin.aurorae.v2"
kwriteconfig6 --file kwinrc --group org.kde.kdecoration2 --key theme "__aurorae__svg__$VARIANT"

# Aurorae / Plasma 的 SVG 会被 KSvg 缓存住，不清掉的话改了内容也看不出变化
CACHE="${XDG_CACHE_HOME:-$HOME/.cache}"
rm -f "$CACHE"/plasma_theme_OceanMist*.kcache "$CACHE/ksvg-elements"

qdbus6 org.kde.KWin /KWin reconfigure 2>/dev/null || true
kbuildsycoca6 >/dev/null 2>&1 || true

# 配色（tooltip / 关机菜单那些字）由主题的 colors 文件提供，切完再广播一次
qdbus6 org.kde.KGlobalSettings /KGlobalSettings org.kde.KGlobalSettings.notifyChange 3 0 2>/dev/null || true

echo "完成。"
echo "· 标题栏/面板的形状没变？→ 注销重登一次。"
echo "· tooltip 还是黑字？说明 plasmashell 握着旧配色："
echo "    ./apply.sh --restart     # 重启 plasmashell，强制重读主题 colors"
echo "· 关机菜单是独立进程，注销重登一次最稳。"
echo "· 想确认磁盘上的值对不对：./check-colors.sh"
