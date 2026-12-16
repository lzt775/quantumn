# 本地研究引擎

Quantumn 在此保留上游包名及相对路径。工作目录分别设为 trading 和 rd，两个进程共用根目录的 Python 环境。

| 目录 | 本地 Fork 的基础版本 | 迁移内容 |
|---|---|---|
| trading | TradingAgents-CN 831eacb2bc03aa2aa71908c632ae3fc9d7282a26 | 研究图、角色提示词、查数工具、联合研究 CLI 及本地修改 |
| rd | RD-Agent b92196fe9e40b40abf690ec07065aa69840122df | Qlib 研究循环、因子及模型开发、反馈、实验模板和相关依赖 |

Trading 本地修改包括研究问题传递、行情精度和标准日志适配。两个引擎仅迁入研究所需的子集，未迁入上游完整应用。

保留 [TradingAgents-CN 分层声明](trading/LICENSE) 与 [RD-Agent MIT 许可](rd/LICENSE)。Trading 中 app 和 core 适用专有条款，仅供个人本地使用。此仓库含这些文件，禁止未经许可再分发。对外发布前需排除或替换相应组件并检查历史版本。
