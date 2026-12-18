# 让 Agent 安装、升级或迁移 Nyx

适用于已有 Hermes 档案的单用户主机。用户可以直接对具备本地命令权限的 Agent 说

> 请给当前 Hermes 档案安装或升级 Nyx。先预览变更，保留我的记忆、保险箱和原有权限。发现档案冲突、其他记忆提供方或安全检查失败就停止。完成后确认 Hermes 能加载 Nyx，告诉我是否需要重启。

如已使用独立保险箱，补充“必须验证独立保险箱，不能切换到本地密钥”。助手只需要在本机运行安装器。不要把密码、密钥、Cookie、配置文件或备份上传到聊天。

## Agent 执行流程

用运行 Hermes 的账号、环境和目标档案操作。确保没有其他安装、升级、配置编辑或重启正在进行。先运行预览，确认目标版本及变更在授权范围内，再应用同一版本。

```bash
uvx --from 'nyx-memory==7.32.0' nyx setup --dry-run --json
uvx --from 'nyx-memory==7.32.0' nyx setup --apply --json
```

- 已在独立环境装好目标版本时可直接运行 `nyx setup` 或 `python -m nexsandglass setup`。默认预览。`--auto` 和 `--apply` 等效，均重新制定并检查计划。后续升级使用目标发行版的安装器。
- 档案依次取绝对路径 `--hermes-home`、`HERMES_HOME`、平台默认目录。默认目录存在非默认的 `active_profile` 时必须指定目标。请使用标准 `hermes` 启动器，避免自行强制重定向档案的别名和脚本。
- 已启用本地加密时，预检环境也需具备对应依赖。按现有后端选用 `nyx-memory[vault]==7.32.0` 或 `nyx-memory[vault-keyring]==7.32.0`。如有独立服务要求，两条命令都加 `--require-isolated`。检测到服务配置时自动严格核验。旧宿主无法核验隔离时会停止。
- 新版 Hermes 需要 Git 和支持 `--ref`、`--yes-deps` 的插件安装器。安装时从官方仓库解析发行标签，使用完整提交号，交由 Hermes 管理依赖。预览不下载插件。已有标准版和向量版分别保留对应入口。新装默认标准版。安装器记录自己设置的版本固定信息，后续通过相同入口升级。
- 老版 Hermes 使用原安装器在宿主 Python 安装目标包，并在暂存目录生成插件入口。既有手动安装流程仍然可用。无法识别的宿主和自定义安装应先检查，不能自动回退到强制覆盖。

## 结果判读

先检查退出码和 `schema == "nyx.setup.v1"`。退出码 0 表示该步骤成功，1 表示被拦截或未完成，2 表示参数有误。报告不含任意命令输出、配置原文、所有者 ID 或绝对路径。

| 字段或结果 | Agent 应如何处理 |
| --- | --- |
| `apply=false` | 只预览。检查 `target`、`installed`、`installer`、`plugin` 和 `actions`。预览不会验证在线下载或加载记忆提供方。 |
| `migrate_provider`、`migrate_shim` | 将旧名或已识别的标准转发入口迁到新版 Hermes。保留现有数据位置、编号、密钥和 `nyx.json`。 |
| `ok=true` 且 `verified=true` | 宿主检查通过。若 `next_action=restart_hermes`，安排重启或重新开启终端会话。安装器不会中断当前会话。重启后用 `hermes memory status` 和 `hermes nyx status --json` 复查。 |
| `actions=[]` | 无需重新安装。用 `--apply` 可执行加载核验。 |
| `ok=false` | 阅读 `issues` 和 `warnings`。保留其他提供方、自定义插件、用户固定版本和被禁用的插件。遇到档案变动或版本不一致时重新核对目标。 |
| `recovery=profile_restored` | 已恢复本次管理的档案文件。若 `dependencies_may_have_changed=true`，仍须检查宿主 Python 版本和依赖。 |
| `recovery=review_backup` 或 `unfinished_setup` | 保留现场，停止自动重试。检查下述恢复材料。 |

## 保护与恢复范围

应用变更前会在档案下创建私有的 `.nyx-installing`，备份已有的 `config.yaml`、插件来源记录 `plugins/.install-metadata.json` 和安装器记录 `.nyx-release`，并将原 `plugins/nyx` 移入其中。捕获到安装或核验错误时会尝试恢复原插件和上述文件，保留失败版本供检查。完成后材料放到报告中 `backup` 对应目录的 `snapshot/` 下。备份可能包含敏感配置，按原档案的安全等级保管。

异常断电或恢复失败时可能留下 `.nyx-installing`。先停止相关写入，保留整个现场。由维护者对比目录内原件和当前文件，确认来源与依赖版本，再逐项恢复。安装器不会删除中断现场，也不自动回退共享 Python 依赖、Hermes 生成的缓存或其他运行时文件。进行中请勿并发编辑档案。

本次迁移仅涵盖安装入口和旧提供方名称。不会导入聊天记录、搬迁数据库、执行清理、启用明文取回、创建系统账号或改变保险箱后端。独立服务可另用 [vault-setup](agent-vault-setup.md) 部署。加载验证仅覆盖新进程，实际会话、语音召回与模型调用仍需分别验收。
