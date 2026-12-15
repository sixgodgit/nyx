# Nyx 部署预检

从 7.30.1 起，安装或维护 Nyx 的 Agent 可以先检查目标环境。使用者可以直接告诉 Agent

> 请在我的 Hermes 档案里检查 Nyx 能否运行、保险箱是否独立隔离。先报告发现的问题，保留所有已有数据，不要展示密钥或改用更低的安全等级。

## 选择入口

| 目标 | 命令 |
| --- | --- |
| 当前 Hermes 档案 | `hermes nyx status --json` |
| 独立安装 | `nyx status --json` |
| 指定 Python 环境 | `python -m nexsandglass status --json` |
| 为独立命令指定 Hermes 档案 | `nyx status --hermes-home /absolute/profile --json` |
| 核验独立服务 | `hermes nyx status --json --require-isolated` |

从运行 Hermes 的客户端账号和相同环境执行。若机器上有其他同名的 nyx 命令，使用目标 Python 的模块入口。已安装的 Hermes 插件会自动使用当前档案。独立预检依次选用显式档案、`HERMES_HOME` 或独立模式。数据目录优先使用 `NEXSANDBASE_HOME`，其次是档案中的 `data_dir`，最后是用户目录下的 `.neurobase`。指定不存在的档案或损坏的配置会阻止预检。

默认检查进程环境、系统标记、档案的 `nyx.json` 和本地文件元数据。它不会安装依赖、尝试 sudo、启动服务、创建数据目录、打开本地数据库、读取密钥文件或连接模型。JSON 输出不含路径、凭证、账号 ID、模型端点、用户原文和底层异常文本。

## Agent 如何处理结果

先核对 `schema == "nyx.status.v1"`。无法解析 JSON、命令版本过旧或找不到正确档案时，保留原配置，不推断安装成功。返回码 0 表示所选范围内无阻塞问题，1 表示有问题，2 表示命令参数错误。预检不授予任何写入或提权权限。

| 字段 | 含义 |
| --- | --- |
| `environment` | 系统、Python、虚拟环境、容器线索、systemd 运行迹象、命令能否找到。命令存在无法证明服务已运行或有管理员权限 |
| `hermes` | 档案配置能否读取，是否声明主人 ID。身份传递及审批能力需要实际宿主验收 |
| `storage` | 目录来源与状态。新目录通过父目录权限估计，不试写 |
| `vault` | 保险箱开关、请求的后端、密钥文件权限线索、本地数据库存在性、独立服务检查状态。依赖可发现仍需验证能否实际加载 |
| `issues` / `warnings` | 固定的问题代码和提醒。检查 `environment_overrides_profile`，避免误用别的档案 |
| `next_action` / `review_by` | 下一步建议及需要谁复核。`operator` 表示配置负责人，`administrator` 表示系统管理员，`none` 表示可继续诊断 |
| `unverified` | 尚未实测的记忆一致性、提供方激活、审批界面、模型调用和语音召回 |

### 常见处理

- `review_profile`、`review_permissions`、`review_dependencies` 分别要求核对档案、文件访问权限和依赖。不要使用新建空库来掩盖读取错误。
- `preserve_vault_and_review` 表示客户端可能残留本地密钥、数据库或 WAL 文件，或已有文件库缺少密钥。先保留现场、核对备份，不能直接删除文件或新建主密钥。
- `probe_service` 表示已配置服务但尚未联系。添加 `--probe-service` 仅请求本机服务的 doctor 接口。该操作可能产生服务审计记录，不提交任何凭证核验。
- 要求隔离时，使用 `--require-isolated`。只有退出码为 0、`requires_isolation` 为真且 `vault.service == "verified"` 才通过。核验涵盖 Linux 对端身份、客户端和管理 UID 分离、档案匹配和至少七天的隔离策略。它依赖可信的服务端配置，无法排除其他位置的密钥副本。
- `plan_isolated_service`、`review_service` 或 `review_platform_support` 表示需要核对[隔离部署](vault-service.md)。本版仍使用固定 UID，不会自动创建账号、转移数据库或降级到进程内模式。
- `prepare_store` 表示目标尚未初始化。`verify_runtime` 表示可以继续检查实际宿主。`review_issues` 或 `review_warnings` 时先阅读相应代码并确认目标。

原有 `hermes nyx status` 文本输出和聊天里的 `/nyx status` 保持兼容。需要检查实际数据一致性时，使用 `hermes nyx doctor` 或独立模式的 `nyx doctor`。深度自检会读取数据且可能同步索引，输出可能包含本地路径。独立 doctor 使用独立运行时的数据目录，在 Hermes 档案内请使用 Hermes 入口。
