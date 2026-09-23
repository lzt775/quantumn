# Qlib A 股日频研究项目

本项目使用 [Microsoft Qlib](https://github.com/microsoft/qlib) 做 A 股日频数据分析和因子研究。当前示例只读取数据、计算因子，不连接银河证券，也不会下单。

## Python 环境

使用项目根目录现有的 Python 3.12 环境：`E:\quantumn\.venv\Scripts\python.exe`。在 PyCharm 中为 **quantumn** 项目选择此解释器。

```powershell
uv pip install --python .venv\Scripts\python.exe -r requirements-qlib.txt
```

若下载依赖时要走 Clash（当前本机端口为 `7897`），先在终端设置：

```powershell
$env:HTTPS_PROXY = 'http://127.0.0.1:7897'
$env:HTTP_PROXY = 'http://127.0.0.1:7897'
```

## 数据

Qlib 官方预制数据暂时停用。本项目使用[社区 A 股日频数据包](https://github.com/chenditc/investment_data/releases/tag/2026-09-23)，固定为 `2026-09-23` 发布版。下载 `qlib_bin.tar.gz`（约 540 MiB）放在项目根目录，即 `E:\quantumn\qlib_bin.tar.gz`。压缩包和解压后的数据均被 Git 忽略。

运行校验和解压脚本，默认解压到 `E:\quantumn\qlib_data\cn_data`：

```powershell
.\setup_qlib_data.ps1 -ProxyUrl http://127.0.0.1:7897
```

脚本从同一发布版本获取校验文件，核对压缩包大小和 SHA256 后才解压。它不会覆盖已有数据。若 PowerShell 阻止本地脚本，可用 `powershell -ExecutionPolicy Bypass -File .\setup_qlib_data.ps1 -ProxyUrl http://127.0.0.1:7897`。

## 因子示例

```powershell
.\.venv\Scripts\python.exe .\qlib_factor_demo.py
```

默认显示 `SH600000` 在 2025 年一季度的收盘价、日收益率和相对 5 日均价的偏离。可用 `--symbol`、`--start`、`--end` 和 `--data-dir` 修改参数。例如：

```powershell
.\.venv\Scripts\python.exe .\qlib_factor_demo.py --symbol SH600519 --start 2024-01-01 --end 2024-12-31
```

数据包由社区维护。用于正式回测前，应检查复权、停牌、退市股票和历史成分股数据。
