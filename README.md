# surplusdsz

校园熟人之间的闲置算力共享站：每个人用**同一个账号**，既能把自己的机器租出去，也能去约别人的机器。不是平台囤一批机器再往下分，而是点对点互助。预约走日历，对方报备批准后再用。体验参考 [AutoDL](https://www.autodl.com/)，但面向小圈子，不做对外租赁和付费。

典型情况：你有一台多核 CPU 晚上闲着，同时缺一张 GPU 跑训练——把 CPU 挂上去，再去约别人的 GPU 机。两边是同一套账号，没有「只能当机主」或「只能当租客」的分户。

> **当前状态（2026-12）：** 已实现，正在校内机器上运行。除了下面设计里的上架、日历预约和报备批准，还加了 AutoDL 式的按需 GPU 实例，见[已实现：按需 GPU 实例](#已实现按需-gpu-实例)。「它要解决什么」以下是最初的设计文档，细节与代码不一致时以代码为准。

---

## 已实现：按需 GPU 实例

成员在页面上选卡、开实例，通过 SSH 或 Jupyter 进去。不收费（积分制度 2026-12 已去掉），用完关机把资源留给别人。

**节点 agent（`node/surplus_node`）**
- Docker 容器 + HAMi vGPU 切片：显存和 SM 份额都可以自定义大小，按 NUMA 分配 CPU 和 GPU
- 每个实例有独立的磁盘，停止后可以存成镜像
- 监控：每 10 s 采样一次，保留 6 h 曲线
- 内存守护：设置 OOM 优先级，内存紧张时按顺序回收（孤儿容器 → 空闲最久的 → 最新的忙实例）
- CPU 气球：空闲线程借给忙的实例，主人一用就收回
- 内存气球：内存顶到上限的实例临时多借内存（最多再借规格的 100%，按比例，没有绝对上限；`membal_max_factor`），宿主机紧张或有新实例开机时收回。空闲降配：实例 CPU 连续 10 分钟低于 0.05 核时，规格内没用的内存只预留一半，另一半可以作为可收回的借用借给别人；它自己的内存上限不变，一用 CPU（或常驻内存涨了一步）就恢复全额预留，借出的部分按收回规则拿回（`membal_idle_after_s` / `membal_idle_cores` / `membal_idle_keep_frac`）。规则也写在置顶公告里
- CPU 空闲降配：整核实例 CPU 连续 10 分钟低于 0.2 线程时（保留开头 2 个线程，凑整核），其余整核可以分给新开的实例，但只在空闲整核不够时才用（`cpu_idle_after_s`）。原主人的分配不变。原主人一忙，节点下一轮（2 秒）就把新实例在线换到空闲整核（`docker update --cpuset-cpus`，不重启）；暂时没有空闲整核时，新实例在这几个线程上用 cpu.max 限到每线程 0.2（`cpu_squeezed_share`；核心调度下 cpu.weight 几乎不起作用），一有空核就换过去。原主人停机后，这些线程归新实例。实测（8 线程原主人 + 4 线程新实例，同一批核）：原主人空闲时新实例 4.0 核；双方都忙且没空核时，原主人 7.52/8、新实例 0.8；腾出空核后在线换核，双方 8.0 / 4.0
- 奇数线程：1 个以上按整个物理核分配（两个实例不共用一个核的两个超线程）。奇数请求占住最后一个核的两个线程，但 cpuset 里只放请求的线程数，多出的那个超线程空着、记在 `hold` 里不分给别人（`Allocator._odd`），实例里 nproc 等于请求数；它忙到排队时，CPU 气球先把这个空线程借给它。也试过把整核给它、用 cpu.max 限到请求数：nproc 显示 2，1 线程实例跑 2 个进程时总速度只有跑 1 个进程的 0.41，所以没用。
- 小规格：CPU 可以开 0.25 / 0.5 / 0.75 个（1 个以上为整数线程），内存从 0.5 GB 起、按 0.25 GB 递增。不到 1 个 CPU 的实例占用某个物理核的一个线程，用 cpu.max 配额限速（`--cpu-period/--cpu-quota`）；多个小实例挤在同一个核上，配额加起来不超过 1 个 CPU，满了再占一个新的整核。这个核的另一个超线程空着，整核实例不会分到这个核上。小实例不参与 CPU 气球。开机后前 30 秒取消配额、把 cpu.weight 降到 10（同核的邻居忙时它让路），sshd 和 Jupyter 的启动不受配额拖慢：0.25 个 CPU 的 cu126 实例从点开机到 Jupyter 能访问由约 18 s 缩到 3.5 s，之后恢复规格里的配额（节点重启时也会补回）。小实例的磁盘 IO 也按配额限：在存放实例的物理盘上设 cgroup `io.max`，每 1 个 CPU 对应 400 MB/s、4 万 IOPS（0.25 → 100 MB/s、1 万 IOPS），经 loop 镜像的系统盘、数据盘和缓冲回写都算在内；整核实例不限。按权重分（iocost）在这台机器的 SSD 上试过，不生效：盘的 SLC 缓存让成本模型和延迟判断都对不上。实测 0.5 + 0.25 + 0.25 三个实例同时跑满，分别拿到 0.50 / 0.25 / 0.25 个 CPU；512 MB 的实例里一个进程申请 800 MB 时，被杀的只有这个进程，sshd 和 Jupyter 不受影响

- 资源视图隔离：`/proc/{cpuinfo,stat,meminfo,uptime,loadavg,diskstats,swaps}` 由 LXCFS（`lxcfs -l`）按容器 cgroup 回答，`/sys/devices/system/cpu` 由节点为每个容器生成（只含 cpuset 里的线程、从 0 编号、拓扑和缓存信息按新编号改写，CPU 气球借还时同步改写）：htop / free / nproc / lscpu 只看到自己的 CPU 和内存（`node/surplus_node/vcpu.py`）
- NUMA：`/sys/devices/system/node` 也按容器生成，只列实例的 CPU 和内存所在的节点，从 0 编号，`cpulist`/`distance` 跟着改，`meminfo` 用实例的内存上限和用量（CPU 气球每轮刷新）；`/proc/{partitions,zoneinfo,buddyinfo,pagetypeinfo}` 和 sysfs 里的块设备由 AppArmor 配置 `surplus-instance`（`deploy/node/apparmor-surplus-instance`，在 Docker 默认规则上加了这几条）禁止读取，因为 runc 不允许挂载覆盖这些 /proc 文件
- 宿主机硬件和内核信息：同一份 AppArmor 配置还禁止读取温度传感器（hwmon/thermal）、主板 DMI、`/sys/devices/system/memory`、`/proc/{cmdline,modules,kallsyms,iomem,ioports,vmallocinfo,slabinfo,softirqs,schedstat,key-users}`；实例用 OCI 运行时 `surplus`（`deploy/node/surplus-runc`，包在 runc 外面），去掉 runc 给 `/proc/{acpi,asound,scsi}`、`/sys/firmware`、powercap 挂的 tmpfs（大小是宿主机内存的一半，`df` 里会多出 5 行 124G），这几个目录同样由 AppArmor 禁读；只对使用 surplus-instance 配置的容器生效。实例没有 swap（`--memory-swap` 等于 `--memory`）；`systemctl daemon-reload` 会把 Docker 容器的 swap 上限重置成不限，内存气球每秒检查一次并改回 0
- 系统盘硬上限：containerd 的 overlayfs 快照目录挪到带项目配额的 XFS（`deploy/node/rootfs-xfs-migrate.sh`，一个稀疏镜像文件，环回挂载）以后，节点在每次开机前给实例的可写层设一个 XFS 项目配额（`rootfs_soft_limit_gb`，默认 50 GB；已超过的给到已用 +5 GB），实例里 `df /` 显示的就是这个大小，写满报 “No space left on device”（`node/surplus_node/rootquota.py`）。迁移前文件系统是 ext4，这一步什么都不做，50 GB 只是页面上的建议（E5-X99 已于 12-13 迁移）。迁移要停 Docker 和 containerd，所有容器在复制期间停止，脚本会把原来在运行的容器重新启动；旧目录改名保留，回滚步骤在脚本结束时打印；`--test DIR` 可以在一份副本上演练
- 磁盘清理：实例里删掉的文件空间不会自己穿过 loop 镜像还给 SSD。`surplus-trim.timer` 每天 05:10 对系统盘 XFS 和各数据盘跑 fstrim（loop 把它变成镜像文件里的空洞），再 trim 宿主机根分区，IO 优先级为 idle
- 硬盘：E5-X99 的 NVMe（Colorful CN600 1TB）只有几 GB 的 SLC 写缓存，连续直写 30 GB 时前约 3 GB 为 1.2–2.2 GB/s，之后稳定在 88–100 MB/s。实例里看到的 1 GB/s 以上的顺序写是写进缓存的速度，大量连续写入时以约 90 MB/s 为准
- 数据盘文件：实例页面上可以浏览 /root/data 并上传文件或整个文件夹（只有实例主人能用，关机状态也能传）。浏览器按 8 MB 分块经平台 API（`/api/v1/instances/{id}/files`）发给节点，节点从数据盘挂载点逐级用 O_NOFOLLOW 打开目录，不跟随实例里放的符号链接，先写隐藏的 `.surplus-upload.<文件名>`，最后一块到齐再改名；网络出错的分块自动重发（`node/surplus_node/files.py`、`frontend/components/instance-files.tsx`）。经公网中转时速度受中转服务器带宽限制（实测约 0.3 MB/s），内网直连实测 48 MB/s
- GPU：只把分到的卡交给容器；所有 GPU 实例都预加载打过补丁的 HAMi-core（`node/hami/`，补丁 + 构建脚本 + BUILD.md；装在 `/opt/surplus/hami/libvgpu.so`，上一版留作 `.prev`）：nvidia-smi / NVML 只列本实例的进程、利用率只算本实例的，切片卡不显示功耗；切片实例由 HAMi 把显存显示成自己的上限，整卡不设限制；nvidia-smi 进程表格的过滤只核对过驱动 580.196.07，升级驱动后按 BUILD.md 重新核对；宿主机上平台之外的进程占的显存会从可分配量里扣掉，这样的卡也不算整卡空闲

- Jupyter 链接：实例刚开机、Jupyter 还没监听时，nginx 不再给 502，而是返回一个每 3 秒自动刷新的「Jupyter 正在启动」页面（`deploy/surplus-jupyter-proxy.conf`），就绪后直接进入

**平台（`backend/` + `frontend/`）**
- 实例 API：状态同步、定时 / 空闲自动关机、调整规格建议
- 实例分享：仅自己 / 指定成员 / 全体成员
- 加密登录（RSA-OAEP + AES-GCM）、定时关机、个人镜像、账号 SSH 公钥、用量曲线
- 页面：实例列表 / 新建 / 详情（GPU 选择、分享、监控图、定时关机、存镜像）、我的镜像、个人资料里的 SSH 公钥
- 实例页的「关机」按钮先弹确认框（关机会结束正在跑的程序，文件保留），避免开机后原位置的按钮被连点

**管理员（导航「管理」）**
- 成员：设 / 撤管理员、停用（立刻登出，运行中的实例关机）、重置密码（随机新密码只显示一次）
- 实例、机器、预约、镜像：全站列表；管理员可以开关机、释放任何实例，编辑 / 下架任何机器，批准 / 拒绝 / 取消任何预约，删除任何人的镜像
- 邀请码、公告

**工单和待办（导航「待办」）**
- 成员提交工单时选交给谁：「高级用户」（管理员在 管理 → 成员 里授权的熟手，管理员也能处理）或「管理员」（只有管理员能看到）
- 处理人可以认领、回复、标记已解决、驳回（要写原因）、放回待认领；高级用户处理不了可以转给管理员；提交人可以补充、撤销、结束后重新打开
- 「待办」页把预约审批和工单合在一起：待我处理（我能处理的工单 + 我机器上的待审批预约）、我提交的工单、我处理过的工单；导航角标是两者之和

**运维助手（GLM-5.3-Flash，`backend/app/ops_agent`）**
- `surplus-ops.timer` 每 5 分钟跑一轮，以「运维助手」管理员账号、只通过平台 API 做事：回复交给管理员的工单（高级用户 2 小时没接的也接；做不了的转人工），按规则审批管理员名下机器的预约，发现异常（节点掉线、内存紧张、实例出错、系统盘写太多、镜像保存失败）给管理员开工单、恢复后自动关单，关掉长时间空闲却占着 GPU 的实例（实例页留言说明，数据保留），每天写一次空闲时间编排
- 所有动作记在 管理 → 运维助手；配置 `/etc/surplus/ops-agent.toml`（每轮重新读取，`dry_run = true` 只判断不动手），模型密钥 `/etc/surplus/ops-agent.key`（没有这个文件就不运行）
- 手动跑一轮：`sudo systemctl start surplus-ops.service`（日志 `journalctl -u surplus-ops`）；先演练就在配置里写 `dry_run = true` 再跑

**本地软件包缓存（`deploy/pkgcache`，`sudo sh deploy/pkgcache/install.sh`）**
- pip：proxpi（:3141），apt：apt-cacher-ng（:3142，只服务 Ubuntu 软件源），都只监听本机和 docker 网桥地址，上游是清华源
- 实例每次开机时，`surplus-init` 检测到缓存就把 pip 和 apt 默认指过去：一个包任何实例下过一次，以后都从本机磁盘拿；缓存不通时照旧直连清华源
- 网络隔离规则只对这两个端口放行「实例 → 宿主机」
- 常用工具存档：`basic-tools.list` 列了约 70 个常用包（git、vim、tmux、htop、编译工具链、fio、sysbench、ffmpeg、OpenCV 运行库等）。`aptwarm.sh` 给每个 `surplus/base:*` 镜像起一个临时容器，像实例一样经过 apt 缓存，把这些包连同依赖只下载不安装一遍，缓存里就一直有一份，第一个装的实例也从本机拿。`surplus-aptwarm.timer` 每周日凌晨重跑，跟上上游更新；手动跑：`sudo systemctl start surplus-aptwarm.service`

**部署（`deploy/`）**

```bash
# 开发机：构建前端（standalone）并打包
cd frontend && npm run build && cd ..
./deploy/make-bundle.sh                # → dist/surplus-platform.tgz

# 节点（已在运行 surplus-node）：解开包后安装 / 更新 API 和网页
sudo ./deploy/install-platform.sh [PUBLIC_HOST]
# 把本机登记为按需机器
sudo /opt/surplus/api-venv/bin/python deploy/register-node.py --name node1 --hosts 10.0.0.12,node1
```

systemd 单元：`surplus-node`（127.0.0.1:7700）、`surplus-api`（127.0.0.1:8000）、`surplus-web`（:3000），见 `deploy/*.service`。实例的基础镜像在 `images/base`。本地开发用 `./start.sh`。

**权限要点**
- 节点配置（按量实例的节点地址和 token）只有管理员能改；节点 token 为空、为默认值或短于 24 位时节点程序拒绝启动
- 登录失败限流按「邮箱 + 来源地址」和「来源地址」计；只有带着 nginx 加的 `X-Surplus-Edge` 密钥（安装时生成，`/etc/nginx/surplus-web/edge.conf` 和 `/etc/surplus-api.env` 的 `EDGE_SECRET`）时才相信 X-Forwarded-For
- 公网入口 https://surp.ht2.club（derp-bj nginx :443，Let's Encrypt 证书由那台机器上的 acme.sh 自动续期；旧地址 :18300 和 http:// 都 301 跳过来；配置副本 `deploy/relay/surplus-x99.conf`）直接转到 X99 的 :3000，也用同一个密钥头并改写 X-Forwarded-For，所以经公网来的每个人按自己的地址限流；X99 上重新生成 edge.conf 后要同步到 derp-bj 的 `/etc/nginx/surplus-x99/edge.conf`
- 实例 Jupyter 证书：X99 的 nft（`surplus-netiso.nft` 的 `jupyter_ports`，即 30000 起每组三个端口里的第二个）把外面来的 Jupyter 连接转给 nginx :8843。用 surp.ht2.club 访问时给 X99 上 certbot 签的 Let's Encrypt 证书（derp-bj :80 把它自己没有的 ACME 验证请求转给 X99；续期后部署钩子 `surplus-public-cert.sh` 把证书放到 `/etc/nginx/surplus-web/public.*`），用 IP 或 e5-x99 访问时还是自签证书；随后转到实例自己的 Jupyter。两边都不发 HSTS（HSTS 管整个主机名的所有端口，会让自签证书的端口无法点过）
- 改密码 / 重置密码之前签发的登录全部失效（按毫秒比较）
- 预约的连接方式只在预约时段内（提前 30 分钟起）给预约人看；预约备注只给预约人、机主和管理员看；不能预约已经过去的时段
- 实例「换密码」（共享卡片里，收回共享后会提示）：SSH 密码和 Jupyter 令牌一起换，Jupyter 重启；当前密码存在节点的 `instances/<id>/secret/password`，挂到容器 `/run/surplus`，重启后仍是新密码；回答里数出不是机主填的 SSH 公钥
- 管理员下架别人的机器后，机主不能自己重新上架（`machines.admin_disabled`），只有管理员能恢复
- 运维助手的预约审批规则（时长、可预约时段、冲突）由代码把关，模型被用户文字误导也批不出去

**运维**
- 备份：`surplus-backup.timer` 每天 04:10 把平台库和节点状态库做在线备份，做完跑一遍 integrity_check，存到 `/var/backups/surplus/`，每种保留最近 30 份。`/etc/surplus/backup.env` 里写 `BACKUP_GROUP=<用户组>`，这个组的用户就能把备份拉到别的机器上。
- 忘记密码：`sudo /opt/surplus/api-venv/bin/python /opt/surplus/bin/reset-password.py 邮箱` 生成一个随机新密码，并让这个账号的所有登录失效。成员也可以在「资料」页自己改密码，改完后其他设备上的登录会退出。
- 节点掉线：计量循环每分钟连一次节点。连不上时，机器页和实例页顶部会显示「节点程序从某时起连不上」；连续 5 分钟连不上会给机主发一封邮件，恢复时再发一封。邮件需要先在 `/etc/surplus-api.env` 里配好 `SMTP_*`。
- 镜像标签：`surplus.jupyter="1"/"0"` 表示镜像里有没有 JupyterLab。实例页只给有 Jupyter 的镜像显示 Jupyter 链接；`surplus.title` 是新建页镜像列表里显示的名字。

---

## 目录

- [它要解决什么](#它要解决什么)
- [和 AutoDL 差在哪](#和-autodl-差在哪)
- [账号：出租和租用是同一套](#账号出租和租用是同一套)
- [资源分类](#资源分类)
- [核心流程](#核心流程)
- [资源怎么建模](#资源怎么建模)
- [技术栈](#技术栈)
- [目标仓库结构](#目标仓库结构)
- [数据模型草案](#数据模型草案)
- [后端 API](#后端-api)
- [前端页面](#前端页面)
- [关键产品决策](#关键产品决策)
- [分阶段路线图](#分阶段路线图)
- [v1 明确不做](#v1-明确不做)
- [日后本地怎么跑](#日后本地怎么跑)

---

## 它要解决什么

实验室、宿舍、个人工作站经常有闲置 GPU / CPU，也有人临时需要跑实验。熟人之间口头约机器容易撞车、忘记、说不清时段。

surplusdsz 把这件事做成一个小站：

1. 任何人都可以把自己的机器（或 Token）挂上来，写清规格和可预约窗口。
2. 每台机器有独立的预约日历；圈子里的人（包括你自己去约别人的机）选一段时间提交报备。
3. 机主批准（或拒绝）后，双方都看得到时段占用。
4. 同一个人常常**一边提供、一边需要**：提供闲置的 CPU，去租别人的 GPU，或反过来。
5. 后续可以在批准后自动给出 SSH 命令；再往后可以加积分奖励、服务器开关机时刻表。

---

## 和 AutoDL 差在哪

| | AutoDL 一类公有租赁 | surplusdsz |
| --- | --- | --- |
| 谁有机器 | 平台机房，用户只租不供 | 各人自己的机器，账号两边都能走 |
| 账号 | 租客一套；供应侧是运营 | 一个账号既能上架也能预约 |
| 用户范围 | 公开注册、付费 | 邀请码，熟人小圈 |
| 占用 | 即时开通 / 按量计费 | 日历预约 + 报备批准 |
| 接入 | 平台统一发实例 | 先人工约定，后续自动给 SSH |
| 激励 | 钱 | 先靠人情；积分是后续 |

---

## 账号：出租和租用是同一套

没有「机主账号」和「租客账号」两种户头。圈内成员是对等的：上架机器、审批别人的报备、去约别人的机器，都挂在同一个登录身份上。

| 说法 | 指什么 | 和账号的关系 |
| --- | --- | --- |
| 成员 | 用邀请码进来的人 | 唯一的用户类型 |
| 出租 / 机主 | 你**这台机器**的主人 | 行为，不是单独一种账号 |
| 租用 | 你去约**别人的**机器 | 同一账号上的另一面 |
| 管理员 | 少数管邀请码、处理纠纷的人 | 成员上的一个标记，不是中心化机房运营 |

权限按**资源**走，不按角色分户：你拥有的机器，你来改规格、批预约；别人的机器，你只能提交报备。管理员不代替大家持有机器。

---

## 资源分类

机器按**对外好用的算力**分成三类，目录和筛选都按这个走。Token 另算，见下一节。

| 分类 | `kind` | 什么时候挂这一类 | 谁会来约 |
| --- | --- | --- | --- |
| 纯 CPU | `cpu` | 没有能用的 GPU，或不当 GPU 机宣传 | 预处理、编译、多核 CPU 实验 |
| 纯 GPU | `gpu` | 有独立 GPU，但 CPU 核心少 / 较弱，不适合当算力主机用 | 训练、推理；调用方自己别指望这台扛 CPU 重活 |
| 混合 | `mixed` | CPU 和 GPU 都够用，可以当完整工作站 | 两种负载都可能约 |

「纯 GPU」不是「没有 CPU」，而是：**这台的卖点是卡，CPU 明显偏弱**（核数少、主频一般、内存也不按工作站配）。上架时把 CPU 核数、型号和 GPU 都写清楚，避免约到以后才发现编译都费劲。

同一个人完全可以：自己挂一台 `cpu`，同时去约别人的 `gpu`。预约日历是按**机器**互斥，不是按人互斥——你的 CPU 被别人占着时，你仍可以去用别人的 GPU。

---

## 核心流程

```mermaid
sequenceDiagram
    participant A as 成员A
    participant Site as surplusdsz
    participant B as 成员B

    Note over A,B: 两人同一类账号。A 挂了 CPU，B 挂了 GPU。
    A->>Site: 浏览，选中 B 的 GPU 机，选时段
    Site->>Site: 检查窗口与冲突
    A->>Site: 提交报备
    Site->>B: 待审批
    B->>Site: 批准或拒绝
    alt 批准
        Site->>A: 预约生效，占用 B 的日历
        Note over A,B: 同时 A 的 CPU 仍可被别人预约
        Note over A,B: Phase 2：展示 SSH 命令
    else 拒绝或取消
        Site->>A: 时段释放
    end
```

默认路径是「先报备、再批准」。机主可以把**自己的某台机器**改成自动通过。

同一台机器、同一时间，只允许一个**已批准**的预约。待审批可以先占位，避免两人同时交同一时段；超时未批则释放。你自己的其他机器不受影响。

---

## 资源怎么建模

机器和 Token 不要混成一张表硬套日历。机器内部再用 `kind` 区分纯 CPU / 纯 GPU / 混合。

### 机器（按时段占用）

字段大致包括：名称、`kind`（`cpu` | `gpu` | `mixed`）、位置（宿舍/实验室，仅圈内可见）、CPU 型号与核数、内存、GPU 型号与数量（`cpu` 类可为空）、磁盘、系统、备注、时区（默认 `Asia/Shanghai`）、是否自动批准。

每台机器有：

- **可用性窗口**：例如工作日 22:00–08:00、周末全天。预约必须落在窗口内。
- **预约日历**：已批准 / 待审批 / 已取消 用不同状态展示。占用锁在这台机器上，不锁主人整晚「不能再去约别人」。

上架时 `kind` 由机主选，规格必须能撑住这个分类（纯 GPU 也要填 CPU，好让别人判断弱到什么程度）。目录默认按 `kind` 筛选。

### Token（按额度，以后）

按额度或有效期，不是占整机。例如共享一个模型 API 的月配额。日历可选；主模型是配额，不是互斥锁。

Phase 1 以三类机器的日历为主，Token 先留数据形状。

---

## 技术栈

已选定，后续实现按这一套走。

| 层 | 选择 | 用途 |
| --- | --- | --- |
| 前端 | Next.js（App Router）+ TypeScript | 页面、日历交互 |
| UI | Tailwind CSS + shadcn/ui | 熟人站，先干净好用 |
| 日历 | FullCalendar（或同等 React 日历） | 按机器展示周/日视图 |
| 后端 | FastAPI + Pydantic v2 | REST API、校验、权限 |
| ORM / 迁移 | SQLAlchemy 或 SQLModel + Alembic | 表结构版本化 |
| 鉴权 | JWT；邀请码注册 | 不对接校园统一认证（除非以后要加） |
| 数据库 | PostgreSQL | 预约时段用范围类型 + 排斥约束更稳 |
| 部署（以后） | Docker Compose | 前端、后端、Postgres 一起起 |

时区统一按 `Asia/Shanghai` 存、算、展示，避免「约的是晚上十点、存成 UTC 对不上」。

预约冲突：应用层校验 + 数据库约束双保险。PostgreSQL 可用 `tstzrange` + `EXCLUDE USING gist`，保证同一机器上已批准预约不相交。

---

## 目标仓库结构

工程搭起来之后预期是这样。**现在不要创建这些目录**，只把约定写在这里。

```text
surp/
├── README.md                 ← 你正在看的这份
├── docker-compose.yml        ← 以后：web / api / db
├── .env.example
├── frontend/                 ← Next.js App Router
│   ├── app/
│   ├── components/
│   └── lib/                  ← API client、日期工具
└── backend/                  ← FastAPI
    ├── app/
    │   ├── api/v1/           ← 路由
    │   ├── models/
    │   ├── schemas/
    │   └── services/         ← 冲突检测、审批
    └── alembic/
```

前后端分开部署、用 REST 通信。Next.js 不直接连数据库，避免权限和校验散两处。

---

## 数据模型草案

名称可在实现时微调，关系不要变。

```text
users
  id, email, display_name, is_admin, hashed_password, created_at
  bio, contact_email, wechat, wechat_group_nick, contact_other
  notify_by_email
  # 登录邮箱不自动公开；联系方式自愿、圈内可见
  # 没有 host/renter 角色字段；出租或租用看你有没有机器、有没有预约

invites
  id, code, created_by, used_by, expires_at

machines
  id, owner_id, name, kind (cpu|gpu|mixed),
  cpu_model, cpu_cores, memory_gb, gpu_model, gpu_count,  # gpu 类也要填 CPU，好判断有多弱
  specs (jsonb 其余), location, timezone, auto_approve, is_active

availability_windows
  id, machine_id, rrule 或 weekday+start+end, timezone

bookings
  id, machine_id, renter_id, start_at, end_at,
  status (pending|approved|rejected|cancelled|completed),
  note, decided_by, decided_at

# 以后
ssh_profiles     机器维度的用户、端口、跳板说明；批准后拼命令
credits          积分流水（谁因上机/预约获得或消耗）
server_schedules 机主计划开机/可服务的时刻表（和预约窗口可分开）
```

`bookings.status` 流转：

```text
pending ──批准──► approved ──结束──► completed
   │                  │
   │拒绝              │取消
   ▼                  ▼
rejected          cancelled
```

---

## 后端 API

前缀：`/api/v1`。鉴权：除登录/注册外带 JWT。

| 模块 | 方法 | 路径 | 说明 |
| --- | --- | --- | --- |
| 鉴权 | `POST` | `/auth/register` | 邀请码 + 邮箱 + 密码 |
| | `POST` | `/auth/login` | 发 JWT |
| | `GET` | `/auth/me` | 当前用户（含资料、联系方式、通知开关） |
| | `PATCH` | `/auth/me` | 改显示名、简介、公开联系方式、是否接收报备邮件 |
| 主页 | `GET` | `/people/{id}` | 圈内可见的个人主页 + 挂出的机器 |
| 邀请 | `POST` | `/invites` | 管理员生成邀请码 |
| 机器 | `GET` | `/machines` | 目录；可按 `kind=cpu\|gpu\|mixed`、空闲筛 |
| | `POST` | `/machines` | 上架自己的机器 |
| | `GET` | `/machines/{id}` | 详情 + 近期日历 |
| | `PATCH` | `/machines/{id}` | 改规格、自动批准、下架（仅 owner） |
| 窗口 | `GET/PUT` | `/machines/{id}/availability` | 可预约时段（仅 owner） |
| 预约 | `GET` | `/bookings?as=renter` | 我向别人提交的预约 |
| | `GET` | `/bookings?as=host` | 别人约我机器的（含待审批） |
| | `POST` | `/bookings` | 提交报备（不能约自己的机器；冲突则 409） |
| | `POST` | `/bookings/{id}/approve` | 该机 owner 批准 |
| | `POST` | `/bookings/{id}/reject` | 该机 owner 拒绝 |
| | `POST` | `/bookings/{id}/cancel` | 预约人或 owner 取消 |

错误约定：校验失败 `422`，无权限 `403`，时段冲突 `409`。响应用统一 JSON：`{ "detail": "..." }` 或 Pydantic 校验体。

---

## 前端页面

导航按**同一账号的两面**来，不要做成两套后台。

| 路径（建议） | 内容 |
| --- | --- |
| `/login`、`/register` | 登录；邀请码注册 |
| `/` 或 `/machines` | 圈子里的机器目录：一行一条，kind、规格、是否需审批、下一空档、机主 |
| `/machines/[id]` | 规格 + 机主联系方式 + 周视图日历 + 提交预约。自己的机器不显示「预约自己」 |
| `/people/[id]` | 别人的主页：简介、自愿留下的联系方式、挂出的机器 |
| `/me` | 自己的主页：简介、联系方式、通知开关；不是审批后台 |
| `/me/machines` | 上架 / 编辑 / 可用性窗口 |
| `/me/inbox` | 别人约我机器的待审批 |
| `/me/bookings` | 我向别人提交的预约 |
| `/admin/invites` | 生成邀请码（`is_admin`） |

日历是产品中心：空闲、待审批、已占用要一眼能分清。提交前再打一次冲突检查，避免只靠后端报错。

---

## 关键产品决策

写在这里是为了以后开发时少争论。要改，先改文档再改代码。

1. **账号对等，不中心化持有机器。** 一个登录身份既能上架也能预约；平台不囤机、不代租。
2. **没有分户角色。** 不设 host 用户 / renter 用户；`users` 只有 `is_admin`。权限看你是不是这台机器的 owner。
3. **机器三类：`cpu` / `gpu` / `mixed`。** `gpu` 表示卡是卖点、CPU 较弱，不是「没有 CPU」。
4. **占用锁机器、不锁人。** 你的 CPU 被约走时，你仍可以去约别人的 GPU。
5. **不能约自己的机器。** 自己用自己不走预约单。
6. **封闭邀请码。** 不做公开注册，暂不接校园 SSO。
7. **默认需要该机主人批准。** 单机可开「自动通过」。
8. **已批准预约互斥。** 同一机器同一时间只能有一个 approved。
9. **不做支付。** 积分是 Phase 3 的账本，不挡 Phase 1。
10. **SSH 不进 Phase 1。** 批准后先展示机主填写的「如何连接」纯文本；自动拼 `ssh` 命令放 Phase 2。
11. **中国时区。** 存储带时区时间，界面按上海时区。
12. **Token 与机器分模型。** Phase 1 先把三类机器日历做稳。
13. **联系方式自愿、圈内可见。** 登录邮箱只用于登录和报备通知，不自动出现在主页。想给别人看的邮箱、微信、群昵称、其他，在自己主页上选填。
14. **报备可以发邮件给机主。** 邮件发到登录邮箱，可在主页关掉。没配 SMTP 时静默跳过，不挡预约。

---

## 分阶段路线图

### Phase 0 — 文档与仓库

- [x] 本 README（产品说明 + 实现蓝图）
- [ ] `git init`，把本目录做成仓库

### Phase 1 — 能约、能批、不撞车

- [ ] FastAPI 骨架 + Postgres + 迁移
- [ ] 邀请码注册 / 登录
- [ ] 机器上架与目录（纯 CPU / 纯 GPU / 混合）
- [ ] 可用性窗口
- [ ] 按机器的预约日历
- [ ] 报备提交 + 机主审批
- [ ] 时段冲突检测（应用层 + 数据库）
- [ ] Next.js：同一账号下「我提供的 / 我预约的」而不是两套角色后台

### Phase 2 — 批准后给出连接方式

- [ ] 机器上的 SSH 档案（用户、端口、跳板、备注）
- [ ] 预约批准后展示可复制的 `ssh` 命令
- [ ] 报备邮件通知机主（配好 SMTP 后生效；代码已留钩子）
- [ ] （可选）预约到期前提醒

### Phase 3 — 积分奖励

- [ ] 积分账户与流水
- [ ] 上机贡献、履约、爽约怎么加减（规则另开一页讨论）
- [ ] 目录里展示积分，仍不接真钱

### Phase 4 — 时刻表与更完整的跟踪

- [ ] 服务器计划运行时刻表（和预约窗口分开：什么时候机器是开着的）
- [ ] 预约全生命周期跟踪（开始、延长、提前结束、no-show）
- [ ] （可选）机主手动标记「这台现在在线」

---

## v1 明确不做

这些容易把第一版拖死，先砍掉：

- 支付、发票、对公结算
- Kubernetes、自动发容器、和 AutoDL 一样的实例编排
- GPU 利用率探针、自动发现闲置卡
- 公网任意注册、社交登录
- 即时聊天（有事用微信）
- 移动端独立 App（Web 能用即可）

---

## 日后本地怎么跑

以下命令是占位，**现在跑不起来**。工程初始化后再改成真实步骤。

```bash
# 数据库
docker compose up -d db

# 后端（backend/）
uvicorn app.main:app --reload --port 8000

# 前端（frontend/）
npm run dev
```

环境变量以后放 `.env.example`：`DATABASE_URL`、`JWT_SECRET`、前后端 origin。

---

## 许可与圈子

内部熟人项目，默认不对外开源协议、不公开部署。邀请码即准入。
