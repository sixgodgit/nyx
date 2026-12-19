# Agent 部署 Linux 独立保险箱

Nyx 7.32.0 支持自动创建服务和操作员账号、初始化加密保险箱、安装并启动 systemd 服务、验证服务身份，最后将 Hermes 客户端绑定到服务。只有客户端检查通过才会写入绑定。普通升级不会开启这套流程。

可以直接告诉 Agent

> 请先检查这台 Linux 主机是否能部署 Nyx 独立保险箱。保留现有记忆和保险箱，按官方文档预览并部署。禁止把密钥、凭证原文或备份发到对话中。权限不足、发现旧库或隔离验证失败时停止，并报告阻塞原因。不要切回本地密钥。

## 先确定边界

- 需要 Linux、以 systemd 为 PID 1 的主机及可用的 `systemd-sysusers`。服务端、操作员和 Hermes 共享网络命名空间。客户端和服务端均使用 Nyx 7.32.0 或后续兼容版本。
- 一个客户端 Linux UID 绑定一套保险箱和一个档案。该 UID 下其他档案的保险箱请求会被拒绝。已有多档案共享账号时先评估影响。不要把 Hermes、插件或聊天工具加入管理员组或授予免密 sudo。
- 安装需主机管理员权限。普通 Agent 可做预检。已有授权的管理员自动化可以执行后续操作。安装器不会自行提权。管理员、运行服务的代码和获准的模型供应商属于信任范围。
- 选定无敏感参数的 HTTPS 模型端点和模型 ID。仅用于经两次审批的凭证格式核验。普通安装和检查不会请求模型。
- 先停止旧的写入进程。已有保险箱时先按[离线快照要求](vault-service.md#部署前的准备)完成备份、校验和安全转移。保留原始编号和密文，主密钥与备份分开保管。**不要把旧库丢在客户端，也不要直接删除它。** 钥匙串、缺少密钥校验记录或尚未固定模型策略的旧库需单独处理。

## 准备目标

1. 在目标 Hermes 账号下完成 [Nyx 安装](agent-setup.md)。用该账号的 `id -u` 确认客户端 UID。记录档案和数据目录的绝对规范路径。设置 `nyx.json` 中的 `owner_ids`、`vault` 为 `"on"` 和绝对路径 `data_dir`。未指定数据目录时使用该账号的 `~/.neurobase`。不要在服务验证前启动旧客户端。
2. 核对运行环境和机密管理器，确保 Hermes 不持有主密钥、模型 API 密钥、原库和备份。清理冲突的后端选择和旧服务地址。预检不会扫描所有历史副本或读取 Hermes 的机密配置。
3. 管理员在受信任的系统 Python 下为服务准备专用虚拟环境。如果已存在，先检查来源和权限。以下新装命令在管理员环境执行。

```bash
set -eu
mkdir -m 0755 /opt/nyx-vault
python3 -I -m venv /opt/nyx-vault
/opt/nyx-vault/bin/python -I -m pip install 'nyx-memory[vault]==7.32.0'
mkdir -m 0755 /etc/nyx-vault
mkdir -m 0700 /etc/nyx-vault/inputs /etc/nyx-vault/inputs/personal
```

不要修改旧版私有目录的权限。若已有手工部署占用了这些路径，保留其配置并单独规划迁移。解释器、安装环境、上级目录和 systemd 配置必须由可信管理员维护，Hermes 不得写入。

4. 通过本机机密管理器在 `/etc/nyx-vault/inputs/personal/` 安全放置下列文件。目录归 root 且权限 0700，文件归 root 且权限 0600，不使用链接。不要把值放在参数、环境变量、脚本或聊天中。

| 文件 | 用途 |
| --- | --- |
| `provider.key` | 必需。单行的模型 API 密钥。 |
| `vault.db`、`vault.key` | 仅离线导入。完整的文件加密快照与对应主密钥。必须显式加 `--from-snapshot`。 |

不要把正在使用的 SQLite 文件直接复制进来。检测到 WAL、SHM 或回滚日志时拒绝导入。快照的模型策略须与下面的档案、模型和端点完全相同。安装器只修改专用副本。暂存区同时含有密文和密钥，核验后由管理员按备份策略分别妥善保管。

## 预览和应用

管理员在干净的 Bash 环境运行。以下是示例参数，替换为实际路径、UID 和已授权的模型。名称用小写字母开头，最多 20 个小写字母、数字和短横线。路径使用 ASCII 字母、数字、点、下划线、短横线和斜杠。

```bash
vault_setup=(/opt/nyx-vault/bin/python -I -m nexsandglass vault-setup
  --name personal --client-uid 1201
  --hermes-home /srv/hermes/profile --client-store /srv/hermes/memory
  --endpoint https://models.example/v1/chat/completions --model approved-model --json)
# 导入已准备好的快照时，先执行下一行
# vault_setup+=(--from-snapshot)
"${vault_setup[@]}" --dry-run
"${vault_setup[@]}" --apply
```

默认只预览。预览检查目标、账号冲突、输入文件和客户端条件，实际密钥与模型策略在应用时由服务账号校验。执行会创建禁止登录的 `nyxsvc-personal` 和 `nyxop-personal`。服务使用固定 UID，连接时由内核的 `SO_PEERCRED` 核对身份。服务端核对客户端 UID、档案和数据目录。旧版手工指定 `UID:name` 的客户端继续可用。

| 位置 | 内容 |
| --- | --- |
| `/etc/systemd/system/nyx-vault-personal.service` | systemd 服务单元，不含密钥值 |
| `/var/lib/nyx-vault/personal/` | 托管数据库和审计 |
| `/etc/nyx-vault/personal/` | 服务专用的主密钥和模型凭证 |
| `/etc/nyx-vault/personal.json` | 管理员持有的部署记录 |
| `/etc/nyx-vault-clients/1201` | 受管理员保护的服务目标，供客户端自动发现 |

## 验收和故障处理

核对退出码 0、`schema=nyx.vault-setup.v1`、`ok=true`、`apply=true` 和 `verified=true`。该检查以内核切换后的客户端 UID 执行。还需在真实 Hermes 运行环境中检查

```bash
hermes nyx status --require-isolated --json
hermes memory status
```

仅在服务为 `verified` 且记忆提供方可用后恢复业务。安装器不会重启 Hermes。管理操作在独立、可信的管理员终端执行。例如在该终端以 root 运行

```bash
runuser -u nyxop-personal -- /opt/nyx-vault/bin/python -I -m nexsandglass.vault_service \
  --target "$(id -u nyxsvc-personal):personal" pending
```

人工审批、隔离、至少七天后逐条销毁和恢复的步骤见[服务管理](vault-service.md#核验与管理)。安装成功不证明手机审批或远程模型可用。

- `administrator_required`、`trusted_runtime_required`、`systemd_required` 表示主机条件不足。停止安装，保留当前配置。
- `client_not_ready` 时检查客户端账号、路径、主人配置、保险箱开关和旧文件。`snapshot_present` 或 `snapshot_not_offline` 时保留现场，核对快照。
- `service_not_verified` 时不新增绑定。先检查服务和权限，保留原部署记录，用相同参数重试。已绑定服务停止时，客户端会拒绝本地访问。重跑可启动原服务，重复执行不会重建库或更换密钥。
- 失败可能留下已创建的系统账号、目录或服务。安装器不删除任何已有材料。缺少部署记录、账号冲突、配置变化或意外的 systemd 覆盖项都会阻止自动接管。由管理员检查现场，切勿通过删除绑定、重置密钥或重建空库来绕过错误。

## 仅修复已有服务

管理员可在原来的 `nyx vault-setup` 参数上加 `--repair --dry-run --json`。确认后将 `--dry-run` 换为 `--apply`。保留相同的服务名、客户端 UID、档案、模型路线和原来的 `--from-snapshot` 标志。无需重新提供导入材料。

修复模式要求原有管理员部署记录、账号和 UID 一致。它让服务账号检查已有私有目录、数据库和密钥文件。仅在原 unit 确实缺失、systemd 没有冲突定义时，才按已核对的记录补回 unit。应用后会按需启用、启动、核验并绑定服务。缺失 unit 的预览只列重建文件，实际启动状态须在重建后检查。

如果缺少部署记录、数据库或密钥，或发现其他 unit、覆盖配置、身份或模型路线变化，请停止并保留现场。修复不会重新初始化保险箱、覆盖现有 unit、重新生成密钥、清理账号或从快照覆盖当前记录。不要为了修复而删除绑定或切换本地后端。
