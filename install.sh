#!/bin/sh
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
