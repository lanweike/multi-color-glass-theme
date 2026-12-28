#!/bin/sh
# 修「关机 / 注销」菜单和 tooltip 的黑底黑字。
#
# 病根：
#   · 关机/注销界面是 Plasma 的 Logout.qml，背景在源码里写死纯黑
#     （color: "black"），文字取配色方案里的 [Colors:Complementary] 色组；
#   · tooltip 走 [Colors:Tooltip] 色组。
#   当前这套配色里，这两处的前景要么是 0,0,3（纯黑），要么直接是 transparent，
#   落在深色半透明玻璃上就等于没有字。
#
# 本脚本只改这两处的前景色（外加按钮上的次要文字），
# 所有背景值、其它色组一概不动，并记下旧值方便 --restore 还原。
#
#   ./fix-global-colors.sh             修
#   ./fix-global-colors.sh --restore   还原
#   ./fix-global-colors.sh <path>      指定别的配色文件（比如主题自带的 colors）
set -eu

CONF="${XDG_CONFIG_HOME:-$HOME/.config}/kdeglobals"
MODE=fix
for a in "$@"; do
    case "$a" in
        --restore) MODE=restore ;;
        -*) echo "不认识的参数：$a"; exit 2 ;;
        *) CONF="$a" ;;
    esac
done

[ -f "$CONF" ] || { echo "找不到 $CONF，先登录一次 Plasma 会话再试"; exit 1; }

CONF="$CONF" MODE="$MODE" python3 - <<'PY'
import json
import os
import pathlib
import time

path = pathlib.Path(os.environ["CONF"])
restore = os.environ["MODE"] == "restore"
undo_path = path.with_name(path.name + ".oceanmist-undo.json")

# 深色玻璃上的亮字
FIX = {
    "ForegroundNormal": "240,234,250",
    "ForegroundInactive": "178,172,195",
    "ForegroundActive": "180,150,255",
    "ForegroundLink": "206,189,242",
    "ForegroundNegative": "255,150,175",
    "ForegroundNeutral": "245,205,140",
    "ForegroundPositive": "140,225,180",
    "ForegroundVisited": "215,170,250",
}
# 没有撤销记录时的兜底旧值（小姐当前这套配色的原值）
ORIG = {
    "ForegroundNormal": "0,0,3",
    "ForegroundInactive": "0,0,3",
    "ForegroundActive": "135,54,228",
    "ForegroundLink": "206,189,242",
    "ForegroundNegative": "0,0,3",
    "ForegroundNeutral": "0,0,3",
    "ForegroundPositive": "0,0,3",
    "ForegroundVisited": "152,85,200",
}
GROUP = "Colors:Complementary"
BUTTON_GROUP = "Colors:Button"
BUTTON_KEY = "ForegroundInactive"


def load_undo() -> dict:
    try:
        data = json.loads(undo_path.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def parse(text: str):
    """拆成 [("raw", 行)] 和 ["section", 组名, [(键, 值)]]，保住空行和顺序。"""
    items: list = []
    for line in text.splitlines():
        s = line.strip()
        if s.startswith("[") and s.endswith("]"):
            items.append(["section", s[1:-1], []])
        elif items and items[-1][0] == "section" and "=" in s:
            k, v = s.split("=", 1)
            items[-1][2].append([k.strip(), v.strip()])
        else:
            items.append(["raw", line])
    return items


def dump(items) -> str:
    lines: list[str] = []
    for it in items:
        if it[0] == "raw":
            lines.append(it[1])
        else:
            lines.append(f"[{it[1]}]")
            lines += [f"{k}={v}" for k, v in it[2]]
    while lines and lines[-1].strip() == "":
        lines.pop()
    return "\n".join(lines) + "\n"


def find(items, name):
    for it in items:
        if it[0] == "section" and it[1] == name:
            return it
    return None


items = parse(path.read_text(encoding="utf-8"))
undo = load_undo()
comp = find(items, GROUP)
button = find(items, BUTTON_GROUP)

if restore:
    target = dict(undo.get("values") or ORIG)
    # 按钮的次要文字：没有撤销记录时回到原来那个偏暗的紫灰
    button_value = undo.get("button_inactive") or "145,131,188"
    drop_group = bool(undo.get("added_complementary"))
    if not undo:
        print("没找到撤销记录，按内置的原值还原。")
else:
    target = dict(FIX)
    button_value = FIX[BUTTON_KEY]
    drop_group = False
    if not undo:
        # 第一次修：现在文件里是什么样就是原值；已经是亮字的那些键
        # （说明之前修过、没留记录）按内置原值记，--restore 才能真的回到黑字
        existing = dict(comp[2]) if comp else {}
        undo = {
            "time": time.strftime("%F %T"),
            "values": {k: (v if v != FIX[k] else ORIG.get(k, v))
                       for k, v in existing.items() if k in FIX},
            "added_complementary": comp is None,
            "button_inactive": dict(button[2]).get(BUTTON_KEY) if button else None,
        }

changes: list[str] = []

if drop_group and comp is not None:
    items.remove(comp)
    comp = None
    changes.append(f"[{GROUP}] 整组移除（当初是补上的）")

if comp is not None:
    kv = comp[2]
    for k, want in target.items():
        for pair in kv:
            if pair[0] == k and pair[1] != want:
                changes.append(f"[{GROUP}] {k}: {pair[1]} → {want}")
                pair[1] = want
                break

if button_value and button is not None:
    for pair in button[2]:
        if pair[0] == BUTTON_KEY and pair[1] != button_value:
            changes.append(f"[{BUTTON_GROUP}] {BUTTON_KEY}: {pair[1]} → {button_value}")
            pair[1] = button_value
            break

if not restore and comp is None and undo.get("added_complementary"):
    while items and items[-1][0] == "raw" and items[-1][1].strip() == "":
        items.pop()
    items.append(["raw", ""])
    items.append(["section", GROUP,
                  [["BackgroundNormal", "0,0,3"], ["BackgroundAlternate", "0,0,3"]]
                  + [[k, v] for k, v in FIX.items()]])
    changes.append(f"[{GROUP}] 整组补齐（深底 + 亮前景）")

if changes:
    path.write_text(dump(items), encoding="utf-8")
    for c in changes:
        print(f"  {c}")
    print(f"改了 {len(changes)} 处。")
else:
    print("已经是目标状态，不用改。")

if restore:
    if undo_path.exists():
        try:
            undo_path.unlink()
            print("撤销记录已删除。")
        except OSError:
            pass
elif changes and not load_undo():
    # 只有真动过文件才记原值；本来就是目标状态时不留记录
    try:
        undo_path.write_text(json.dumps(undo, ensure_ascii=False, indent=2) + "\n",
                             encoding="utf-8")
        print(f"撤销记录：{undo_path}")
    except OSError as exc:
        print(f"[!] 撤销记录没写成（{exc}），--restore 会用内置原值兜底")
PY

kbuildsycoca6 >/dev/null 2>&1 || true

if [ "$MODE" = restore ]; then
    echo "已还原成原值。"
else
    echo "好了。关机菜单是独立进程，下次弹出就用新配色；"
    echo "屏幕上已经开着的那个关掉重开一次（或注销重登）。"
    echo "想还原：./fix-global-colors.sh --restore"
fi
