# 部署指南

本文档面向 UGREEN NASync DXP4800 Pro / UGOS Pro，也适用于能运行 Docker Compose 的 x86_64 Debian 系 NAS。

## 镜像

当前发布镜像：

```text
hanfu1997/airplay:latest
hanfu1997/airplay-panel:latest
```

两个镜像职责不同：

- `hanfu1997/airplay`：AirPlay 2 接收端，包含 nqptp 和打了 `SPS_MODEL` 补丁的 shairport-sync。
- `hanfu1997/airplay-panel`：Web 配置面板，负责生成配置、调硬件音量、重启接收端。

## 两种部署方式

- 方法一：Docker Compose 部署。推荐，配置最完整，也最容易复现。
- 方法二：GUI 图形界面搜索镜像部署。适合只想在 NAS Docker 管理器里操作的情况，但必须手动补齐 host 网络、设备、挂载、权限和环境变量。

## 方法一：Docker Compose 部署（推荐）

先在 NAS 上创建一个持久化目录。下面用 `/volume1/docker/airplay` 举例；如果你的 UGOS 实际路径不同，把它替换成你自己的真实路径。

```bash
APP_DIR=/volume1/docker/airplay
mkdir -p "$APP_DIR/config" "$APP_DIR/data"
cd "$APP_DIR"
```

创建 `docker-compose.yml`：

```yaml
services:
  shairport-sync:
    image: hanfu1997/airplay:latest
    pull_policy: always
    container_name: airplay
    platform: linux/amd64
    network_mode: host
    restart: unless-stopped
    cap_add:
      - SYS_NICE
    devices:
      - /dev/snd:/dev/snd
    volumes:
      - ./config:/config
      - /var/run/dbus:/var/run/dbus
      - /var/run/avahi-daemon/socket:/var/run/avahi-daemon/socket
    environment:
      TZ: Asia/Shanghai
    logging:
      options:
        max-size: "200k"
        max-file: "5"

  webui:
    image: hanfu1997/airplay-panel:latest
    pull_policy: always
    container_name: airplay-panel
    platform: linux/amd64
    network_mode: host
    restart: unless-stopped
    devices:
      - /dev/snd:/dev/snd
    volumes:
      - ./config:/config
      - ./data:/data
      - /var/run/docker.sock:/var/run/docker.sock
    environment:
      TZ: Asia/Shanghai
      SHAIRPORT_CONTAINER: airplay
      PANEL_HOST: 0.0.0.0
      PANEL_PORT: "18090"
      # PANEL_USER: admin
      # PANEL_PASSWORD: "请替换为你自己的密码"
    depends_on:
      - shairport-sync
    logging:
      options:
        max-size: "200k"
        max-file: "5"
```

部署前先检查 YAML：

```bash
docker compose config
```

启动：

```bash
docker compose up -d
```

查看日志：

```bash
docker compose logs -f
```

打开面板：

```text
http://NAS_IP:18090
```

第一次进入面板后建议按顺序设置：

1. 选择 AirPlay 图标。
2. 选择 ALSA 输出设备，例如 `hw:1,0 · US05 · USB Audio`。
3. 如果要播放端控制音量，保持 `忽略 iOS 音量` 关闭。
4. `音量范围` 建议先用 `60 dB`；如果播放端音量归零后仍能听到，可以改成 `90 dB`。
5. 点击保存并重启。

## 环境变量说明

AirPlay 接收端容器：

```text
TZ=Asia/Shanghai
```

Web 面板容器：

```text
TZ=Asia/Shanghai
SHAIRPORT_CONTAINER=airplay
PANEL_HOST=0.0.0.0
PANEL_PORT=18090
```

可选认证：

```text
PANEL_USER=admin
PANEL_PASSWORD=换成强密码
```

不要在 compose 或 GUI 里手工配置 `SPS_MODEL`。图标型号由 Web 面板写入 `config/model.env`，接收端启动时读取它。

## 方法一补充：使用仓库自带 compose 文件

如果你是从 GitHub 克隆本仓库，也可以直接使用：

```bash
git clone https://github.com/htx996/shairport-sync.git
cd shairport-sync
docker compose config
docker compose up -d
```

`docker-compose.yml` 默认使用：

```text
hanfu1997/airplay:latest
hanfu1997/airplay-panel:latest
```

## 验证声卡直通和重新部署

USB 声卡先连接 NAS，并用宿主机的 `aplay -l` 确认已识别。再检查两个容器的实际设备映射和声卡列表：

```bash
docker inspect airplay airplay-panel --format '{{.Name}} devices={{json .HostConfig.Devices}}'
docker exec airplay aplay -l
docker exec airplay-panel aplay -l
```

两个容器的设备映射都应包含 `/dev/snd`。只有 `/dev/fuse` 不代表已映射音频设备。如果宿主机能识别 USB 声卡，但容器看不到，请确认两个服务都有 `devices: ["/dev/snd:/dev/snd"]`，再在原项目目录重新创建容器：

```bash
docker compose config --quiet
docker compose up -d --force-recreate --pull never --no-build
```

先确认第一条校验成功，再执行第二条。这次使用已下载的镜像，短暂重启服务；保持原项目目录以及 `./config`、`./data` 挂载路径不变，在 `docker-compose.yml` 所在目录执行。只点“重启”不会应用修改后的设备映射。

GUI 部署也应在设备设置中添加 `/dev/snd -> /dev/snd`，重新创建后使用上述命令核实。容器识别声卡后刷新 Web 页面，按设备名称选择 USB 音频输出；编号可能随插拔或重启变化，不要固定沿用旧编号。

## 更新镜像

上游检查工作流每六小时检查正式版本。新正式版在独立分支通过测试后自动合并到 `main`，并发布同一批接收端和面板镜像。日常 PR 或主分支上的其他改动不会自动发布。详见[正式版自动升级](README.md#正式版自动升级)。

如果上游没有变化，不会重复编译。如果上游改动导致 `SPS_MODEL` 补丁匹配失败，Actions 会失败并停止发布，避免推送不可用镜像。

发布配置为两个镜像设置了 `pull_policy: always`，部署时会检查并拉取远端镜像。仅修复设备映射、使用本地镜像时，可使用上面的 `--pull never --no-build` 命令覆盖本次拉取策略。

进入 compose 所在目录：

```bash
docker compose pull
docker compose up -d --force-recreate
```

注意：更新镜像不会覆盖你已经保存过的 `config/` 和 `data/`。如果旧配置里已经写入过不想要的高级段落，进入 Web 面板点一次保存并重启，让面板重新生成配置。

确认配置里没有启用 DSP 卷积：

```bash
grep -nE 'dsp|convolution|equalizer' ./config/shairport-sync.conf
```

正常情况下应没有输出。

## 方法二：GUI 图形界面搜索镜像下载部署

如果你想在 UGOS / NAS Docker 图形界面里直接搜索镜像，也可以，但必须把网络、设备、挂载和容器名配置完整。只下载镜像不会自动创建可用服务。

先在镜像页面搜索并下载：

```text
hanfu1997/airplay
hanfu1997/airplay-panel
```

### 容器一：AirPlay 接收端

创建容器：

```text
容器名：airplay
镜像：hanfu1997/airplay:latest
网络：host
重启策略：unless-stopped / 总是重启
平台：linux/amd64
```

环境变量：

```text
TZ=Asia/Shanghai
```

设备：

```text
/dev/snd -> /dev/snd
```

权限：

```text
SYS_NICE
```

如果图形界面没有单独的 `SYS_NICE` 选项，首选改用 Compose 部署；有些 NAS UI 的“特权模式”也能绕过这个问题，但权限范围更大，不作为首选。

目录挂载：

```text
你的持久化目录/config -> /config
/var/run/dbus -> /var/run/dbus
/var/run/avahi-daemon/socket -> /var/run/avahi-daemon/socket
```

### 容器二：Web 面板

创建容器：

```text
容器名：airplay-panel
镜像：hanfu1997/airplay-panel:latest
网络：host
重启策略：unless-stopped / 总是重启
平台：linux/amd64
```

设备：

```text
/dev/snd -> /dev/snd
```

目录挂载：

```text
你的持久化目录/config -> /config
你的持久化目录/data -> /data
/var/run/docker.sock -> /var/run/docker.sock
```

环境变量：

```text
TZ=Asia/Shanghai
SHAIRPORT_CONTAINER=airplay
PANEL_HOST=0.0.0.0
PANEL_PORT=18090
```

可选认证：

```text
PANEL_USER=admin
PANEL_PASSWORD=换成强密码
```

启动两个容器后访问：

```text
http://NAS_IP:18090
```

## 必须满足的运行条件

- 必须使用 host 网络，否则 AirPlay 2 / mDNS 发现容易失败。
- `/dev/snd` 必须直通，否则容器看不到 USB DAC / HDMI 音频设备。
- `shairport-sync` 容器需要 `SYS_NICE`，否则音频线程可能提不了优先级。
- `/var/run/dbus` 和 `/var/run/avahi-daemon/socket` 建议挂载宿主机路径，避免 host 网络下双 avahi 抢 UDP 5353。
- `nqptp` 需要独占 UDP 319 和 320。
- Web 面板需要挂载 `/var/run/docker.sock`，否则不能一键重启 `shairport-sync` 容器。

## 常用排查命令

检查播放设备：

```bash
aplay -l
```

查看接收端日志：

```bash
docker logs -f --tail=120 airplay
```

查看 Web 面板日志：

```bash
docker logs -f --tail=120 airplay-panel
```

检查是否生成配置：

```bash
ls -l ./config
cat ./config/shairport-sync.conf
cat ./config/model.env
```

检查图标标识：

```bash
docker logs --tail=80 airplay | grep 'model identifier'
```

检查 avahi 模式：

```bash
docker logs --tail=80 airplay | grep 'avahi mode'
```

## 飞牛升级与家庭 App 验证

已有单实例继续使用原 Compose、`./config` 和 `./data`。容器默认复用检测到的宿主 D-Bus，并等 Avahi 真正响应后再启动。宿主已运行 Avahi 的飞牛设备可显式设 `AVAHI_MODE=host`。只有在宿主没有 Avahi 的部署中使用 `AVAHI_MODE=container`，并移除 Compose 中的两条宿主 D-Bus/Avahi 挂载。mDNS 仍使用 UDP 5353。

接收器首次启动会把当前网卡用于设备识别的地址保存到 `config/airplay-device-id`，后续启动复用。该文件应和配置一起备份。已经在家庭 App 注册的设备应在原网络模式下首次启动新版，原实例没有配置 ID 偏移时，也可以先往该文件写入原来的 6 段冒号分隔设备 ID。上游配置中显式设置的 `general.airplay_device_id` 仍拥有优先权。

多实例共用一套 Avahi 和 NQPTP。每台 NAS 只允许一个 NQPTP 占用 UDP 319/320。若由宿主或独立容器运行 NQPTP，AirPlay 容器设 `ENABLE_NQPTP=0`，共享 `ipc: host` 或相同 IPC 命名空间，并确保两端支持 smi11。给每个接收器独立的名称、端口或 IP、配置目录和声卡输出。多实例升级前先记录当前 `deviceid`，已有自定义端口或绑定 IP 的实例尤其需要比对。5.6.3 会为显式配置端口或地址的实例按名称派生 ID，旧实例可以通过 `general.airplay_device_id` 固定原来的 48 位 ID（例如按格式 `0xAABBCCDDEEFFL`）。不要在两个同时上线的实例复用同一个 ID。

接收器镜像的 DNS-SD、家庭控制和音频输出仍按下面的步骤验收。Docker 的健康状态用于检查接收器进程和私有 D-Bus 的响应，可用 `docker inspect --format '{{.State.Health.Status}}' airplay` 查看。

### 配对和播放验收

1. 备份现有 `config/`、`data/`，记录运行镜像的 digest 和 Bonjour `_airplay._tcp` 的 `deviceid`、`pi`、`pk`、`psi`、型号和端口。
2. 使用 PR 的 `nas-stable` 测试镜像，保留原主机网络、名称、接口、型号及挂载。先停止原接收器再启动测试接收器，避免同一身份和 PTP 端口同时上线。
3. 对比 Bonjour 身份，验证已有的家庭房间与扬声器条目、iPhone 和 Mac 播放、Harman Kardon 对应的 ALSA 输出、音量、重启后的发现和再次播放。升级过程无需先删除家庭里的扬声器。上游稳定版的 HomeKit 控制器配对记录保存在进程内存；沿用本项目的配置目录可以保留原设置，无法让上游内存记录跨进程持久化。
4. 先从设备 A 推送音乐，检查设备 B 的控制中心，再到 Apple 家庭 App 的扬声器详情检查歌名、封面、换曲、播放／暂停和音量，最后验证 Siri。稳定和实验镜像都启用 MRP Relay 并使用大写 `psi`。家庭 App 和 Siri 仍需真机验证。 [上游大写 `psi` 测试报告](https://github.com/mikebrady/shairport-sync/discussions/2181#discussioncomment-20303263)
5. 如果原有家庭条目或 Siri 识别出现回归，接收器可通过 `SPS_LEGACY_PSI=1` 恢复小写 `psi`。环境变量变更后需要重建该接收器容器，并沿用原网络和挂载。其他回归可在原配置挂载上恢复步骤 1 记录的镜像版本。

#### 试验 `pi` 配对标识和 HomeKit 状态位

5.9 正式版默认包含 MRP Relay 和大写 psi，保留 #2181 可选实验。给独立测试接收器设置 `SPS_EXPERIMENTAL_HOME_CONTROL=1`，启动时会公布 HomeKit 状态 bit 10，`pair-setup` 和 `pair-verify` 会使用 `pi` 作为协议标识。签名密钥和 Bonjour `pk` 沿用原设备 ID 派生方式。实验开关默认关闭，稳定通道保持原行为。

使用独立配置目录和新的设备身份测试，避免改动原有家庭条目。验证时由家庭中枢 HomePod 发起播放，查看家庭 App 是否出现封面和控件，并检查播放／暂停与音量。切换已有接收器的协议标识仍可能需要重新添加家庭条目。 [维护者实验反馈](https://github.com/mikebrady/shairport-sync/discussions/2181#discussioncomment-20314530)

### Metadata、D-Bus 与 MPRIS

稳定和实验镜像都编译 Metadata FIFO、原生 D-Bus 和 MPRIS 支持；本地媒体接口默认留在接收器的私有会话总线上，Avahi 继续使用系统总线。这两套接口的播放控制取决于当前 AirPlay 源类型和上游实现。已有手工使用 `general.dbus_service_bus` 或 `general.mpris_service_bus` 的配置仍可显式选择总线；使用宿主系统总线时，需要宿主安装相应策略。

```bash
docker exec airplay dbus-send --bus=unix:path=/run/shairport-sync/media-bus \
  --print-reply --dest=org.mpris.MediaPlayer2.ShairportSync /org/mpris/MediaPlayer2 \
  org.freedesktop.DBus.Properties.Get string:org.mpris.MediaPlayer2.Player string:PlaybackStatus
```

WebUI 保留 LAN 访问方式和可选 Basic Auth。由于面板挂载宿主 Docker API 并能写接收器配置，生产环境应设置 `PANEL_PASSWORD`，并通过可信局域网或带认证的 HTTPS 反代访问。

## WebUI 实时调音

接收端和面板都需要支持实时均衡器，沿用 Compose 的共享 `/config` 和面板 `/data` 挂载。
升级两个容器可能短暂中断播放。升级完成后，打开「音频 → 实时调音」即可在播放时调整，无需保存重启。

- 初次使用默认原声。选择平直、低音、人声、温暖、明亮，或拖动任意滑块即可开启。关闭开关可以对比原声，重新开启会恢复之前的参数。
- 从低到高共七段，60 Hz、150 Hz、400 Hz、1 kHz、2.4 kHz、6 kHz、12 kHz。每段 ±12 dB，步长 0.5 dB。建议从小幅调整开始。曲线展示各段的设定值，实际频响受相邻滤波器影响。
- 调整自动保存到 `/config/live-eq.v1`。点击「保存为我的预设」会覆盖面板 `/data/favorite-eq.v1` 的一个独立收藏，所有浏览器共享。切换其他预设后点「我的预设」即可恢复。
- 仅处理立体声。提升时自动预衰减最高正增益的 1.3 倍，减少削波，因此切回原声可能变响。播放中变更参数使用 25 ms 渐变，实际听到的时间还取决于设备缓冲。
- 此功能不启用旧的卷积均衡器。独立文件不改动接收端配置、硬件音量、设备标识或配对数据。旧镜像会忽略这两个文件。面板提示保存成功表示参数已写入，共享目录和接收端必须正常才能听到变化。
