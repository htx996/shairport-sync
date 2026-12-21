# UGREEN NAS Shairport Sync AirPlay 2 Panel

这是给 UGREEN NASync DXP4800 Pro（x86_64 / UGOS Pro / Debian 系）准备的非官方 shairport-sync AirPlay 2 接收端容器和 Web 配置面板。

## 交付内容

```text
.
├── docker-compose.yml
├── build/
│   ├── Dockerfile
│   └── entrypoint.sh
├── webui/
│   ├── Dockerfile
│   ├── requirements.txt
│   ├── app.py
│   ├── test_conf.py
│   └── templates/index.html
├── config/
│   ├── shairport-sync.conf
│   └── model.env
├── data/
│   └── settings.json
├── upstream-versions.json
├── DEPLOY.md
├── NOTICE
└── README.md
```

`config/` 和 `data/` 是宿主机运行数据，已经在 `.dockerignore` 里排除，不会被打进镜像。

## 两种部署方式

### 方法一：Docker Compose 部署（推荐）

在 NAS 上创建目录：

```bash
APP_DIR=/volume1/docker/airplay
mkdir -p "$APP_DIR/config" "$APP_DIR/data"
cd "$APP_DIR"
```

创建 `docker-compose.yml`，完整 YAML 见 [DEPLOY.md](DEPLOY.md#方法一docker-compose-部署推荐)。也可以直接使用仓库里的：

```bash
docker compose config
docker compose up -d
```

发布部署默认使用 `airplay`、`airplay-panel` 容器名，面板地址为 `http://NAS_IP:18090`。两个镜像均设置 `pull_policy: always`，两个容器均映射 `/dev/snd`，日志限制为每份 `200k`、保留 `5` 份。声卡识别与设备映射排查见 [部署验证](DEPLOY.md#验证声卡直通和重新部署)。

### 方法二：GUI 图形界面搜索镜像部署

在 UGOS / NAS Docker 图形界面中搜索并下载两个镜像：

```text
hanfu1997/airplay
hanfu1997/airplay-panel
```

创建第一个容器：

```text
容器名：airplay
镜像：hanfu1997/airplay:latest
网络：host
重启策略：unless-stopped / 总是重启
设备：/dev/snd -> /dev/snd
权限：SYS_NICE
挂载：你的持久化目录/config -> /config
挂载：/var/run/dbus -> /var/run/dbus
挂载：/var/run/avahi-daemon/socket -> /var/run/avahi-daemon/socket
环境变量：TZ=Asia/Shanghai
```

创建第二个容器：

```text
容器名：airplay-panel
镜像：hanfu1997/airplay-panel:latest
网络：host
重启策略：unless-stopped / 总是重启
设备：/dev/snd -> /dev/snd
挂载：你的持久化目录/config -> /config
挂载：你的持久化目录/data -> /data
挂载：/var/run/docker.sock -> /var/run/docker.sock
环境变量：TZ=Asia/Shanghai
环境变量：SHAIRPORT_CONTAINER=airplay
环境变量：PANEL_HOST=0.0.0.0
环境变量：PANEL_PORT=18090
```

GUI 方法的完整字段和注意事项见 [DEPLOY.md](DEPLOY.md#方法二gui-图形界面搜索镜像下载部署)。

GUI 部署时不要做桥接端口映射，两个容器都必须使用 host 网络；启动后访问 `http://NAS_IP:18090`。

图标型号不用手工配置环境变量。面板会把选择结果写到 `config/model.env`，接收端启动时读取里面的 `SPS_MODEL`。

## 默认 Compose 启动

`docker-compose.yml` 是唯一的部署配置，直接拉取 Docker Hub 已发布镜像，不在 NAS 上编译源码。在 NAS 上进入项目目录：

```bash
docker compose config
docker compose up -d
```

面板默认监听宿主机 `18090`：

```text
http://NAS_IP:18090
```

首次启动时如果 `config/` 是空目录，AirPlay 容器会自动写入一个可启动的默认 `shairport-sync.conf` 和 `model.env`，默认名称为 `AirPlay`。进面板后再选择音频输出和图标，保存并重启生效。

完整的部署方式、可复制 YAML、UGOS 图形界面“搜索镜像下载部署”步骤见 [DEPLOY.md](DEPLOY.md)。

如果要启用 HTTP Basic 认证，在 `docker-compose.yml` 的 `webui.environment` 里设置：

```yaml
TZ: Asia/Shanghai
PANEL_USER: admin
PANEL_PASSWORD: "换成强密码"
```

## 已发布镜像部署

`docker-compose.yml` 默认使用 Docker Hub 镜像名：

```yaml
hanfu1997/airplay:latest
hanfu1997/airplay-panel:latest
```

发布到 Docker Hub 后可直接运行：

```bash
docker compose config
docker compose up -d
```

如果以后更换镜像仓库，请修改 `docker-compose.yml` 的 `image` 字段。完整部署说明和图形界面部署字段见 [DEPLOY.md](DEPLOY.md)。

## GitHub 编译并推送 Docker Hub

已经提供 GitHub Actions 工作流：

```text
.github/workflows/docker-publish.yml
```

### 正式版自动升级

`.github/workflows/upstream-sync.yml` 每 6 小时检查一次。只有上游发布更高的正式版本才触发升级。开发分支、NQPTP 的变化仅在摘要里报告。版本相同、回退或预发布都不会更新镜像。

1. 记录两个现有 `latest` 的摘要，从当前 `main` 创建独立分支，仅更新 `upstream-versions.json` 中 Shairport Sync 的版本与提交。
2. 在没有发布凭据的作业中编译并测试该提交，用当前正式镜像验证升级后的设备身份。测试完成后打包两个镜像并记录校验值。
3. 确认分支只含预期的版本锁变化、上游版本和目标提交仍然一致、主分支和线上镜像没有变化，再由 GitHub 合并测试过的提交。无需机器人创建或批准 PR。
4. 检查合并后的源码树、压缩包校验值、镜像架构、版本和源码提交。沿用同一次运行中通过测试的镜像，发布带版本与合并提交号的标签，保留回退标签，并更新两个仓库的 `latest` 和 `previous`。

测试或补丁失败时停止合并，定时任务不会重复构建同一基线的失败分支。临时失败可手动运行上游检查重试。若已合并但发布失败，可在原构建产物保留期内重跑失败作业。两个 Docker Hub 仓库无法原子切换，部分失败时会尝试还原本次改动过的 `latest`。每次发布的独立回退标签见运行摘要。

选中 `rehearsal` 可用现有版本演练编译、镜像导出和发布前验证，不合并也不推送。普通 PR 及 main 推送只做测试。保留手动发布入口，需在当前 main 选择 `publish` 并填写两个现有 `latest` 的完整摘要。镜像发布不会主动更新 NAS 容器。

流水线检查 WebUI 与 Compose，编译两个容器，再验证 AirPlay 2 与 NQPTP 的 SMI、Bonjour 公告、D-Bus/MPRIS、重启前后设备 ID、NQPTP 退出处理及 WebUI HTTP。飞牛部署和 Apple 家庭实机验证见 [部署文档](DEPLOY.md#飞牛升级与家庭-app-验证)。

在 GitHub 仓库的 `Settings -> Secrets and variables -> Actions` 添加：

```text
DOCKERHUB_USERNAME=你的 Docker Hub 用户名
DOCKERHUB_TOKEN=你的 Docker Hub access token
```

推送后的镜像名：

```text
docker.io/hanfu1997/airplay:latest
docker.io/hanfu1997/airplay-panel:latest
docker.io/hanfu1997/airplay:previous
docker.io/hanfu1997/airplay-panel:previous
docker.io/hanfu1997/airplay:<version>-<commit前8位>
docker.io/hanfu1997/airplay-panel:<version>-<commit前8位>
```

## 图标机制和限制

AirPlay 选择器不读取你提供的图片，它读取接收端上报的 model identifier，再由 iOS / macOS / tvOS 使用系统内置资源显示图标。

Docker 构建时会把 shairport-sync 源码里的硬编码：

```c
config.model = xstrdup("ShairportSync");
```

改成读取运行时环境变量：

```c
{ const char *_sps_m = getenv("SPS_MODEL");
  config.model = xstrdup((_sps_m && *_sps_m) ? _sps_m : "ShairportSync"); }
```

构建脚本会在 `sed` 前后用 `grep` 自检。没命中会直接失败，并打印 `config.model` 实际所在行，避免静默产出未打补丁的镜像。

可选标识符：

| 标识符 | 显示图标 |
|---|---|
| `ShairportSync` | 通用扬声器 |
| `AirPort10,115` | AirPort Express，推荐首选 |
| `AudioAccessory5,1` | HomePod mini |
| `AudioAccessory1,2` | HomePod 一代 |
| `AudioAccessory6,1` | HomePod 二代 |
| `AppleTV6,2` | Apple TV 4K |

这只是图标伪装，不会让设备变成真正的 HomePod / AirPort Express / Apple TV。不会获得 Siri、HomePod 立体声组队、设为 Apple TV 默认输出等能力。连接后图标有时退回通用扬声器是 Apple 客户端行为，服务端无法强制修复。

AirPlay 1 `_raop._tcp` 的 `am=` 字段仍是编译期静态 TXT 记录。默认不改；确实需要时可传 build arg：

```yaml
args:
  RAOP_AM_MODEL: "AirPort10,115"
```

## 网络和 avahi

AirPlay 2 需要 host 网络：

```yaml
network_mode: host
```

UGOS / 群晖这类 NAS 通常已经有宿主机 `avahi-daemon`。compose 默认挂载：

```yaml
- /var/run/dbus:/var/run/dbus
- /var/run/avahi-daemon/socket:/var/run/avahi-daemon/socket
```

容器启动时：

- 如果检测到 `/var/run/dbus/system_bus_socket`，复用宿主机 D-Bus / avahi，不启动容器内 avahi。
- 如果没有检测到，容器会自己启动 `dbus-daemon` 和 `avahi-daemon`。

启动日志会明确打印走的是哪条路。设备在 AirPlay 列表里时有时无时，先看这里是否出现双 avahi 或 5353 争用。

面板不再要求选择广播网口，也不会写入 `general.interface`。接收端运行在 host 网络下，由宿主机网络栈和 avahi 处理 mDNS 广播。

## 音频输出

DXP4800 Pro 没有 3.5mm 音频口，只能用 USB DAC 或 HDMI。

面板会读取：

```text
/proc/asound/cards
/proc/asound/pcm
```

并列出 `hw:1,0 · USB Audio DAC` 这类播放设备。HDMI 音频只有在 HDMI 那头真的接了显示器、功放或采集设备后才会出现在 ALSA 里。

如果想实时调硬件音量，必须选择当前声卡实际存在的 Mixer 控件，例如：

```text
PCM
Master
Digital
```

WebUI 容器安装了 `alsa-utils`，会用 `amixer` 应用硬件音量。

## 均衡器与 DSP

WebUI 不再提供内置均衡器。之前的实现走 shairport-sync 的 DSP 卷积链路，实际测试会导致 AirPlay 2 播放卡顿，因此正式面板会强制忽略历史保存的 `equalizer_enabled = "yes"`，也不会再自动生成 `dsp` 段或 IR 文件。

如果你确实需要 DSP，可以在“附加配置”里手写 shairport-sync 支持的高级段落，但这会进入实时音频路径，可能影响播放稳定性；建议优先保证 AirPlay 接收端稳定播放。

## 配置生成规则

面板不会用正则修改旧配置，而是每次生成完整 `shairport-sync.conf`。覆盖前会备份为：

```text
config/shairport-sync.conf.bak
```

写入前会做归一化和边界收敛：

- 设备名称最长 50 字符
- 字符串中的 `"` 和 `\` 会转义
- `volume_range_db` 夹到 30-150
- `volume_max_db` 夹到不高于 0
- `ignore_volume_control` 写成 `"yes"` / `"no"`
- 非法机型标识会回退到推荐默认值

附加配置文本框会原样追加到配置文件末尾，适合手动写 mqtt / dsp 等高级段落。这里的内容不做语义解析，请只写合法 libconfig。

## 验证

配置生成测试：

```bash
python3 -m pip install -r webui/requirements.txt pytest
PYTHONPATH=webui pytest webui/test_conf.py
```

compose 语法检查：

```bash
docker compose config
```

启动后看日志：

```bash
docker logs shairport-sync
```

应能看到：

```text
shairport-sync model identifier: AirPort10,115
avahi mode: using host D-Bus/Avahi sockets; container avahi-daemon will not be started
```

在面板里切换图标、保存并重启后，再看日志里的 model identifier 是否跟着变化。

## 已知限制

- 图标由 Apple 客户端决定，服务端只能改变 model identifier。
- 图标伪装不会带来 Apple 专有能力。
- AirPlay 2 依赖 nqptp 独占 UDP 319/320；如果宿主机已有其他 PTP 服务会失败。
- host 网络下不能同时让宿主和容器各跑一套 avahi。
- 面板不绑定指定网口；多网口环境下如果发现 Apple 设备连到错误地址，需要在宿主机网络/avahi 层面处理路由和广播范围。
- HDMI 音频设备不出现时，通常是 HDMI 端没有实际连接。
- 目标机器是 x86_64；Dockerfile 会拒绝非 amd64 构建，避免 QEMU 慢速模拟编译。
