# Shadow Lab 本地版

## English overview

Shadow Lab reads Hearthstone’s local `Power.log` on Windows and uses a card database and fixed rules to suggest opening swaps, actions and targets. Saved matches can be reviewed offline. The local version makes no remote model calls.

The [decision code](shadow_decisions.py) ranks opening hands by preferring to replace cards costing four or more. This gives a reproducible baseline for future comparisons with model decisions. Token savings and decision quality have yet to be measured.

Read-only mode is the default. Optional mouse input can affect live games. For offline checks, run `py -3 -B -m unittest discover -s tests`. OCR tests are skipped when the OCR component has not been built. Keep personal logs and replays out of shared packages.

## 中文说明

在 Windows 上读取炉石传说的 Power.log，显示起手换牌建议、候选动作、发现选项和目标。可离线回看本机记录。判断使用随包卡表和固定规则，无需登录模型服务。

## 使用

1. 准备 64 位 Windows、带 Tk 的 Python 3.11 或更高版本和 Python 启动器。在本目录运行 `py -3 -m pip install -r requirements.txt`。
2. 如需识别时间线按钮，请安装 Windows 简体中文 OCR 组件，运行 `.\build-ocr.bat`。脚本使用本机 .NET Framework 编译附带的 C# 源码。未编译时，手动选择时间线。
3. 确认客户端已有 Power.log。程序默认查找 32 位程序目录下的 Hearthstone\Logs。自定义安装可在 PowerShell 中运行以下命令，把示例路径换成实际日志目录。设置只对当前终端及其子进程生效。

```powershell
$env:HEARTHSTONE_LOGS = 'X:\Games\Hearthstone\Logs'
.\shadow-play.bat
```

使用默认路径时，打开游戏后双击 shadow-play.bat 即可。监听器会在没有游戏或战网进程时自动退出。双击“打开对局复盘.bat”可单独查看记录。

## 使用边界

- 默认只读。勾选游戏输入后，程序可能自动操作鼠标，在标准天梯和休闲模式尝试第一条本地候选。坐标、窗口布局和日志延迟都会影响执行，使用前请核对游戏规则。建议保持只读。
- 候选顺序由本地规则决定，无法保证最优。卡表为静态快照，版本变化可能导致识别不完整。此版本不加载历史训练结果，也不发起远程推理或深度复盘。
- 运行后会在本机生成 replays 目录、手牌保护记录和 shadow-status.log。日志和复盘可能含有对局信息，分享时请使用干净的发行包。
- 在项目目录运行 `py -3 -B -m unittest discover -s tests` 进行离线验证。未编译 OCR 时会跳过对应测试。
