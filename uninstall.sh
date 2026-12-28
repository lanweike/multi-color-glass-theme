#!/bin/sh
# 卸载 OceanMist，并把窗口装饰恢复到原来的 CurvedVolatile
set -eu
DEST="${XDG_DATA_HOME:-$HOME/.local/share}"

rm -rf "$DEST/plasma/desktoptheme/OceanMist" "$DEST/aurorae/themes/OceanMist"
CACHE="${XDG_CACHE_HOME:-$HOME/.cache}"
rm -f "$CACHE"/plasma_theme_OceanMist*.kcache "$CACHE/ksvg-elements"
echo "已删除 OceanMist 的安装目录"

# 回到原来的主题（CurvedVolatile 是小姐原来的主题）
plasma-apply-desktoptheme CurvedVolatile 2>/dev/null || true
kwriteconfig6 --file kwinrc --group org.kde.kdecoration2 --key library "org.kde.kwin.aurorae.v2"
kwriteconfig6 --file kwinrc --group org.kde.kdecoration2 --key theme "__aurorae__svg__CurvedVolatile"
qdbus6 org.kde.KWin /KWin reconfigure 2>/dev/null || true
kbuildsycoca6 >/dev/null 2>&1 || true

echo "已切回 CurvedVolatile（底本主题没被改动过）"
echo "注意：./fix-global-colors.sh 改的是全局配色，卸载不会还原它；"
echo "      想还原就再跑一次 ./fix-global-colors.sh --restore。"
