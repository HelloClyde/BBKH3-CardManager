# 步步高 H3 系统卡管理器

在 Windows 10 / 11 x64 上用读卡器管理 **H3 V2.00 系统 TF 卡**。可以直接浏览 A、B、C、D 四个卷，批量安装 BUA，导入单个文件，导出多个文件或整个目录，也可以打开整卡镜像。

![Windows 应用管理界面，使用合成示例镜像](docs/apps.png)

## 开始使用

1. 在 [Releases](https://github.com/HelloClyde/BBKH3-CardManager/releases) 下载 `H3CardManager-Windows-x64.zip`，解压后运行 `H3CardManager.exe`。无需安装 Python 或在学习机上安装工具。
2. H3 完全关机后取出系统卡，接入读卡器。**若 Windows 提示格式化或修复，请取消。** 点“连接读卡器”，允许管理员请求并核对磁盘编号和容量。
3. 点“安装 BUA”，多选可信的应用文件，核对安装清单。工具检查包格式、编号和重名情况，安装到 B 盘应用目录并同步 H3 的桌面图标。**软件管理已有应用，桌面找不到时，直接点“同步桌面图标”**，无需重装。
4. 首次写卡需选择电脑上的整卡备份位置，预留至少与卡容量相同的空间。校验通过后才会开始安装。写入期间不要拔卡，结束后点“断开设备”并在 Windows 安全弹出。

普通文件请从左栏选择卷。双击文件即可导出，导入或删除前点“手动启用写入”。详见[使用说明和限制](docs/usage.md)及[启动界面](docs/start.png)。

## 从源码构建

使用 Windows x64、NTFS 和带 Tk 的 CPython 3.11 x64。CI 使用 3.11.9。无需 BDA SDK、子模块、系统卡或原厂恢复包。在仓库根目录执行以下 PowerShell 命令。

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install --only-binary=:all: -r requirements-build.txt
.\.venv\Scripts\python.exe -X utf8 build.py
```

构建脚本运行测试、打包、自检并在 `release/` 生成 EXE、ZIP 和 `SHA256SUMS.txt`。可用 `python build.py --verify` 复核产物。直接运行源码用 `python app.py`。

## 验证范围

截图来自 Windows 实际运行的管理器，应用名称与图标为示例。自动测试在临时稀疏镜像和普通文件上运行，覆盖文件操作、安装确认、冲突处理、备份失败和写入回滚。执行 `python -B -X utf8 test_card.py` 可单独复验。

此前在一张 H3 系统卡上验证了 A、B、C 临时文件写入、读回、删除和清理。D 卷写入仅做过镜像测试。自动测试不覆盖真机启动、桌面识别或断电恢复。请妥善保管含个人数据的整卡备份。

项目代码采用 [Apache-2.0](LICENSE)。运行库和素材说明见 [NOTICE](NOTICE)。
