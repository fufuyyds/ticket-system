# 管理中心服务器配置

超级管理员在「管理中心 → 服务器配置」设置阿里云账号和后续审批创建实例的默认参数。可以保存多个账号及各自的服务器配置，B站与CPP共用当前启用的账号；代理视角不能查看或修改。

1. 填写账号备注、阿里云 AccessKey ID 和 AccessKey Secret。这里使用 API 凭据，不使用阿里云网站登录密码。留空保留现有凭据；更换 ID 时需同时填写 Secret。
2. 点击「连接并读取资源」，查询该账号下的地域、可用区、可用 x86 实例规格、镜像、交换机、安全组、系统盘类型和 SSH 密钥对。
3. 选择创建配置。更换地域或可用区会清空关联选择；安全组按交换机所属 VPC 筛选。基础镜像留空时自动选择 Ubuntu 24.04，预装镜像用于对应 Worker 程序。
4. 点击「验证并保存」。后台检查地域、可用区、网络、规格、镜像、磁盘的兼容性，成功后后续创建使用新配置。已有实例保留原账号与地域，继续支持启动、停止和释放。

「切换账号」会重新验证已保存账号的权限和所选资源，成功后启用该账号的整套配置。验证失败继续使用原账号。表单有未保存修改时，切换前提示是否丢弃修改。

点击「添加账号」可录入另一个账号。新账号必须填写完整 AccessKey，并重新选择网络、规格和镜像，避免沿用其他账号的私有资源。点击「保存并使用此账号」后保存并启用，原账号保留在下拉列表中。旧的单账号配置自动显示为已有账号，读取页面不会改写原配置。

AccessKey 需要查询 ECS/VPC 资源、创建实例和管理实例生命周期的权限。页面不回显密钥，浏览器不持久化凭据。保存失败保留表单，避免重复输入。

配置使用 AES-GCM 加密，默认文件为 `config/cloud_servers.json`，加密密钥为 `config/cloud_servers.json.key`；文件权限为 `0600`，两者均不进入 Git。备份与迁移时必须同时保留这两个文件，配置中还包含旧实例对应的配置版本。不要单独删除旧版本或替换加密密钥。

可通过 `CLOUD_SERVER_SETTINGS_PATH` 更换存储路径，API、B站 provisioner 和 CPP provisioner 必须使用同一路径并具备读写权限。首次保存前使用部署环境的 ECS 参数；Redis、Worker 启动包与超时等运行参数仍由部署环境管理。

## 抢票实例的系统更新

新建抢票云实例会在下载运行包和启动 Worker 前暂停 Ubuntu 自动更新，覆盖 B站的 BHYG、Biliticket 和 CPP，以及公共镜像、预装镜像两种启动方式。设置仅应用于这些临时云实例，网站/API 主服务器保持原有更新策略。

初始化脚本写入 `/etc/apt/apt.conf.d/99-ticket-worker-no-auto-updates`，关闭 APT 定期更新、自动安装更新和更新后的自动重启；同时屏蔽 `apt-daily.timer`、`apt-daily-upgrade.timer` 及其两个服务，立即停止的只有定时器。若实例开机时已开始自动更新，脚本等待现有更新事务正常结束，不强杀 apt/dpkg；等待达到 `CLOUD_WORKER_BOOT_TIMEOUT` 后停止初始化并报告原因，避免边更新边启动 Worker。

该策略在实例保留期间持续有效，任务结束后按原流程释放实例。系统安全补丁应在维护基础镜像时安装并验证，再供新实例使用；长期保留的实例应在无任务时安排维护。手动包安装仍可使用。Ubuntu 官方对自动更新开关、启动时补跑更新和自动重启的说明见 [Automatic updates](https://ubuntu.com/server/docs/how-to/software/automatic-updates/)。

需要恢复某台空闲实例的默认自动更新时，可删除上述专用配置文件，解除这四个单元的屏蔽，再启用定时器：

```bash
sudo rm /etc/apt/apt.conf.d/99-ticket-worker-no-auto-updates
sudo systemctl unmask apt-daily.timer apt-daily-upgrade.timer apt-daily.service apt-daily-upgrade.service
sudo systemctl enable --now apt-daily.timer apt-daily-upgrade.timer
```
