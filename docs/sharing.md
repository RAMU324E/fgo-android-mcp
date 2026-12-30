# 把脚手架交给另一个客户端

**同一台电脑**只需为另一个客户端生成 stdio 配置，复用同一份脚本、Python 环境以及同一账号的私有数据目录。**另一台电脑**先分发公开包，再在新机生成配置。账号数据、MaaFGO、本机环境和 Android 截图都不在公开包中。以下命令在仓库根目录或公开包解压目录执行，使用 Python 3.11 或兼容版本。

## 1. 生成公开包

~~~powershell
python -X utf8 -B share.py public --output ../fgo-android-mcp.zip
~~~

这是本地新建文件，不发送到外部。输出文件已存在时会拒绝覆盖，换文件名即可。包内只有 `fgo-android-mcp/`，含脚本、测试、使用说明、内置预设、公开 Atlas 数值快照和 `MANIFEST.json`。后者是相对文件名到 SHA-256 的清单；命令还会输出整个 ZIP 的 SHA-256。不要直接压缩工作目录、上一级目录或客户端配置。命令不依赖 Git，可从已解压包再次生成。

打包使用 `share.py` 顶部的显式白名单。新增模块、文档或预设需先检查内容，再纳入清单。内置 JSON 预设、Atlas 数值快照锁定到审阅过的摘要；预设比较前将 CRLF 规范化为 LF。修改后应重新核实并更新对应摘要，不能将账号导出替换成预设。脚本会拒绝链接、明显本机绝对路径、设备标识和部分敏感值，无法识别所有人为写入的私人信息。分发前仍需核对新增代码、测试样例和文档。项目运行依赖第三方组件，分发时请保留各自的来源和许可要求；MaaFGO 的安装目录或 APK、scrcpy 二进制和游戏图像不随包分发。

## 2. 在接收机器准备资料

示例采用下列相对布局，可换到独立目录。一个账号使用独立的资料根及 MaaFGO 桌面端库存，避免跨账号混用。

~~~text
fgo-android-mcp/  公开包解压所得代码
fgo-env/          客户机新建的 Python 环境
fgo-local/        该账号的数据根 FGO_DATA
MaaFgo/           Windows 版 MaaFGO 解压目录 FGO_MAA
~~~

~~~powershell
python -m venv ../fgo-env
../fgo-env/Scripts/python.exe -m pip install -r requirements.txt
$env:FGO_DATA = [IO.Path]::GetFullPath((Join-Path $PWD '../fgo-local'))
$env:FGO_MAA = [IO.Path]::GetFullPath((Join-Path $PWD '../MaaFgo'))
~~~

- **只用数值工具、日程和面板**：先测试 `python -m unittest test_sharing`、`../fgo-env/Scripts/python.exe console_tools.py --brief`。完整主服务以 Windows 为目标。面板用法见 [console.md](console.md)。
- **连接真实设备**：接收方自行安装 Android Platform Tools、[MaaFGO](https://github.com/xlxyvergil/MaaFgo/releases) Android 与 Windows 包，应用中启用虚拟屏并登录国服。当前验证组合为手机端 2.0.69 与 Windows 2.0.61 的库和模型。确认 `adb devices -l` 里目标设备为 device，设置本机的 `FGO_SERIAL`，再执行 `../fgo-env/Scripts/python.exe setup_local.py --sync`。这一步会连接手机并准备所需运行资源，不能代替标定，也不应与已有战斗并行。
- **设备配置**：可将本机设置保存在 `FGO_DATA/fgo-local.json`，结构如 `{"maa":"本机 MaaFGO 安装目录","serial":"本机设备序列号"}`。此处是占位说明，不要照抄。环境变量优先。通过 GUI 启动的客户端不一定继承终端环境，下节可指定本机私有参数。不要把本机设置文件放入公开包。
- **参考图**：需要对应任务的 `tc-*.png`，通用战斗必须有本机全灭选项参考图 `tc-defeat.png`。参考图来自同一使用者自己的授权设备和界面，新用户应自行标定。缺少材料时先运行下面的 `check` 查看清单，不要用空白图占位。独立采集时按完整 16:9 游戏画面保存为 960×540 或 1280×720 PNG，避开系统 UI 和转场。检测全灭弹窗不需要人为失败；已有同版合规参考图即可。已登录设备也不能跳过关卡、编队和余额核对。
- **账号与数据**：已完成的道具扫描、从者礼装扫描由本机生成，见 [account.md](account.md)。本机自定义作业单独放 `FGO_DATA/recipes`；仓库内的寻常预设是示例，不保证适合别的账号。不可直接将旧机的任务状态、工作进程 PID 或未消费的预览文件复制到运行机。

## 3. 同一使用者换机时，可选私人标定迁移

~~~powershell
python -X utf8 -B share.py calibration --data ../fgo-local --output ../private-calibration.zip
python -X utf8 -B share.py check --data ../fgo-local --maa ../MaaFgo
~~~

两条命令均不访问手机。第一条仅从显式指定的数据目录读取使用到的界面参考图片，公开包和私人包路径不相互引用；私人 ZIP 文件名必须以 `private-` 开头。文件直接位于 ZIP 根目录，并有单独的 `PRIVATE-CALIBRATION.json`。该压缩包未经加密，可能含账号、队伍、好友信息，**只留在自己的受信任设备上，不要与公开包一起分享**。可在另一台私有机器将其解到全新的 `FGO_DATA` 根，已有同名文件须先自行确认适配性。

第二条逐项报告缺失的参考图、错误尺寸或格式、桌面库和运行资料。退出码 0 表示基础文件检查通过，1 表示有缺项。它不检测帐号、焦点、实际匹配效果或登录状态。检查覆盖多种工作流，只用日程和账号查询无需备齐战斗图。独立模板学习结果保存在本机数据库，不在标定包中。程序用静态语法树查找固定图名，循环、别名和回放样本由 `share.references()` 补充；新流程引入变量图名时，请同时更新这个集合。

## 4. 为客户端生成 stdio 配置

用安装过 requirements 的解释器运行生成器，默认将该解释器和当前解压目录的 `server.py` 绝对路径写入**本机片段**。也可传 `--python` 指定另一份已准备好的解释器。命令不会改写客户端配置、注册服务或连接设备。若只想使用已有默认值，省略 `--data`、`--maa` 和 `--serial`；此时不会从本机环境中复制任何变量。只有显式给出 `--data` 才会写入私有环境参数。

~~~powershell
../fgo-env/Scripts/python.exe share.py client --for antigravity --data ../fgo-local --maa ../MaaFgo --output ../antigravity.local.json
../fgo-env/Scripts/python.exe share.py client --for claude --data ../fgo-local --maa ../MaaFgo --output ../claude.local.json
../fgo-env/Scripts/python.exe share.py client --for claude-code --data ../fgo-local --maa ../MaaFgo --output ../claude-code.local.json
../fgo-env/Scripts/python.exe share.py client --for codex --data ../fgo-local --maa ../MaaFgo --output ../codex.local.toml
../fgo-env/Scripts/python.exe share.py client --for stdio --output ../stdio.local.json
~~~

| 客户端 | 用法 |
| --- | --- |
| Antigravity | 只在工作区启用：将 `mcpServers.fgo-android` 合并到项目的 `.agents/mcp_config.json`，在可信工作区检查 /mcp。 |
| Claude Desktop | 在客户端开发者设置打开 MCP 配置，合并同名条目，重启客户端。 |
| Claude Code | 使用带 `type: stdio` 的 `claude-code` 片段合并到本地 MCP 配置；不要提交包含路径的配置。 |
| Codex | 将 TOML 的 `mcp_servers.fgo-android` 节及其可选 `env` 节合入可信项目的 `.codex/config.toml`。同名服务已存在则更新，不能重复定义。 |
| 其他 harness | `stdio` 只输出单一服务器对象。使用其 command 和 args 数组，以 stdio 启动，不能把整条命令当作可执行文件名。 |

初次连接先调用 `get_context()`、`daily_brief()` 和 `list_battles()`，参考 [battle.md](battle.md) 查看具体任务限制。如果要接力，先用 `handoff()`、`get_run` 检查当前任务，确认没有其他客户端或手机任务正在控制设备。各客户端要指向同一账号的同一 `FGO_DATA` 才能共用进度与单实例锁。切换运行机后重新生成片段，不复制旧机绝对路径。

冠位个人肖像需各自标定；杀、弓、枪的可选个人肖像不随公开包或默认私有包传递，详见 [圣杯与冠位盘](grails.md)。
