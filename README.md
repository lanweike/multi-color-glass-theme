# 多颜色玻璃主题

一个适用于 KDE Plasma 的透明玻璃主题生成器。它以 CurvedVolatile 为底本，
将面板、窗口装饰、开始菜单和小组件背景染成指定的主题色，同时保留原有的
玻璃纹理、圆角和透明效果。

## 效果预览

![KDE Plasma 玻璃主题实机截图](images/实机截图.png)

项目内还包含生成器预览图 `dist/preview-OceanMist.png`。

## 黑绿色个人主页

`docs/` 目录包含一个黑绿色科技风 GitHub 个人主页。它会通过 GitHub 公共 API
动态读取 `lanweike` 的公开仓库，并提取每个仓库 README 的首段作为项目介绍。
将 `docs/` 发布为 GitHub Pages 后即可使用。

## 使用方法

需要系统中已经安装 CurvedVolatile Plasma 主题，并安装 Python Pillow。

```bash
python3 -m pip install --user Pillow
./make-theme.py --tint '#75649D' --strength 0.45
./install.sh
./apply.sh
```

`--tint` 接受任意六位十六进制颜色。`--strength` 控制染色浓度，建议从 `0.35`
到 `0.55` 之间开始尝试。玻璃透明度和底本主题的透明纹理会保留，亮壁纸上通常
使用偏深、低饱和的主题色更容易保持文字可读性。

如果 Plasma 仍然显示旧颜色，可以强制重启桌面 Shell：

```bash
./apply.sh --restart
```

## 脚本

- `make-theme.py` 生成 Plasma 主题、Aurorae 窗口装饰和预览图
- `install.sh` 安装到当前用户的 KDE 主题目录
- `apply.sh` 切换 Plasma 样式和窗口装饰
- `check-colors.sh` 检查主题配色和缓存状态
- `fix-global-colors.sh` 修复注销、关机菜单使用的全局前景色
- `uninstall.sh` 删除已安装的 OceanMist 主题

## 许可证

生成器脚本和本项目的修改内容采用 GPL-3.0。底本 CurvedVolatile 的版权和许可
归原作者所有。
