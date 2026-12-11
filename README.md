# fnOS / 飞牛 NAS 服务器监控（fnos-monitor）

通过 SSH 连接目标 Linux 服务器，抓取 CPU、内存、硬盘、网络与操作系统信息，用 Web 界面查看。支持多服务器、密码/私钥认证、每台服务器独立的抓取间隔。目标服务器**无需安装任何 agent**。

本项目既可以直接以 Python 脚本运行，也可以打包成飞牛 fnOS 的 `.fpk` 应用安装，两种形态共用同一套源码。

---

## 目录结构（先看这里）

```
nas-monitor/
├── app.py                 # Flask Web 应用与 REST API（源码主入口）
├── core/                  # 核心模块（唯一事实来源）
│   ├── collector.py       #   SSH 采集与解析（paramiko）
│   ├── config.py          #   服务器配置持久化（加密落盘）
│   ├── crypto.py          #   Fernet 凭据加解密
│   ├── history.py         #   历史数据（jsonl）
│   └── scheduler.py       #   定时轮询调度
├── static/                # 前端页面（index.html / style.css / app.js）
├── requirements.txt       # Python 依赖（打包时由 NAS 端 pip 安装）
├── build-fpk/             # fnOS FPK 打包工程（见第 4 节）
│   ├── build.py           #   一键编译脚本
│   ├── manifest           #   fnOS 应用清单
│   ├── cmd/               #   生命周期脚本（start/stop/status 等）
│   ├── config/            #   privilege / resource
│   ├── wizard/            #   安装/升级/配置/卸载向导
│   ├── app/               #   运行时源码（由 build.py 从根目录同步，勿手改）
│   ├── ICON.PNG / ICON_256.PNG
│   └── dist/              #   编译产物 fnos-monitor.fpk（gitignore）
└── README.md
```

> 二开原则：**只改根目录的 `app.py`、`core/`、`static/`、`requirements.txt`**。`build-fpk/app/` 是每次构建自动同步的副本，不要直接编辑，否则会被覆盖。

---

## 1. 功能

- 多服务器管理：添加 / 编辑 / 删除，列表状态指示（在线 / 采集失败 / 未采集）
- 认证：密码、私钥（可带口令），凭据使用 Fernet 对称加密保存在 `data/servers.json`
- 监控指标：
  - CPU：核心数、1/5/15 分钟负载、负载百分比
  - 内存：总量 / 已用 / 可用 / 使用率
  - 硬盘：各分区（排除 tmpfs/devtmpfs）总量 / 已用 / 可用 / 使用率
  - 网络：各网卡累计收发字节与数据包
  - 操作系统：主机名、系统名、内核、架构、运行时间
- 每台服务器可设置抓取间隔（最低 5 秒），后台线程自动轮询；也可手动「立即刷新」
- **首页服务器卡片**：以卡片形式展示所有已配置服务器的状态（在线 / 采集失败 / 未采集）与 CPU、内存摘要；点击卡片查看完整详情
- **设置入口**：顶栏设置图标进入设置页，含「服务器维护」（表格增删改）与「全局设置」
- **全局默认抓取时间**：在设置页统一管理新建服务器的默认抓取间隔（保存在 `data/settings.json`），新建服务器未单独指定时自动采用
- 最近 720 个采集点滚动保存在 `data/history/<id>.jsonl`
- 响应式 Web 界面，浏览器访问

---

## 2. 直接运行（源码模式）

适合开发调试，或在任意 Linux / Windows 机器上跑。环境要求：Python 3.10+。

### 2.1 安装依赖

```bash
cd nas-monitor
python3 -m venv venv
source venv/bin/activate          # Windows: venv\Scripts\activate
pip install -r requirements.txt   # Flask / paramiko / cryptography
```

### 2.2 启动

```bash
export NAS_MONITOR_SECRET='请替换为一个随机长字符串'   # 加密主密钥，务必保管好
python3 app.py
```

默认监听 `0.0.0.0:8686`，浏览器打开 `http://<机器地址>:8686`。

### 2.3 环境变量

| 变量 | 说明 | 默认值 |
| --- | --- | --- |
| `NAS_MONITOR_HOST` | 监听地址 | `0.0.0.0` |
| `NAS_MONITOR_PORT` | 监听端口 | `8686` |
| `NAS_MONITOR_DATA` | 数据目录（配置、密钥、历史） | 项目下 `data/` |
| `NAS_MONITOR_SECRET` | 加密主密钥；不设置则首次运行自动生成到 `data/.secret` | 自动生成 |

> 注意：如果 `NAS_MONITOR_SECRET` 丢失或更改，已保存的 SSH 凭据将无法解密，需要重新填写。建议固定设置一个随机字符串并备份。

---

## 3. REST API

| 方法 | 路径 | 说明 |
| --- | --- | --- |
| GET | `/api/servers` | 服务器列表（含状态、最新指标，不含明文凭据） |
| POST | `/api/servers` | 添加服务器 |
| PUT | `/api/servers/<id>` | 更新服务器（凭据留空不修改） |
| DELETE | `/api/servers/<id>` | 删除服务器 |
| POST | `/api/servers/<id>/refresh` | 立即采集一次 |
| GET | `/api/servers/<id>/history?limit=120` | 历史指标点 |
| GET | `/api/settings` | 读取全局设置（如默认抓取间隔） |
| PUT | `/api/settings` | 更新全局设置（如 `{"default_interval":60}`） |
| GET | `/api/health` | 健康检查 |

全局设置示例：

```bash
curl -X PUT http://127.0.0.1:8686/api/settings \
  -H 'Content-Type: application/json' \
  -d '{"default_interval":60}'
```

> `default_interval` 为新建服务器时的默认抓取秒数（最低 5），单独为服务器指定 `interval` 时以该值为准。

添加服务器示例：

```bash
curl -X POST http://127.0.0.1:8686/api/servers \
  -H 'Content-Type: application/json' \
  -d '{"name":"我的服务器","host":"192.168.1.10","username":"root","auth_type":"password","password":"密码","interval":30}'
```

---

## 4. 编译成 fnOS FPK 包（重点）

### 4.1 设计说明：为什么包这么小

FPK 包**不包含 Python 解释器、Flask、paramiko、cryptography 或任何虚拟环境**。原因：

- fnOS 通过应用中心提供 Python 运行时，声明依赖即可，无需也不应把几十 MB 的 Python 塞进包里；
- `build-fpk/manifest` 中 `install_dep_apps=python312` 让 fnOS 在安装本应用前自动装好 Python 3.12；
- 应用首次启动时，`cmd/main` 会在 NAS 上创建 venv 并执行 `pip install -r requirements.txt` 安装纯 Python 依赖；
- 因此 FPK 只有源码 + 图标 + 清单，约 **23 KB**，非常精简，升级也快。

需要其它 Python 版本时，把 `manifest` 的 `python312` 改成 `python311` / `python310` / `python39` / `python38`，并同步修改 `cmd/main` 和 `cmd/install_callback` 里的 `PYTHON_BIN_DIR`（`/var/apps/<版本>/target/bin`）。

### 4.2 编译步骤

编译脚本 `build-fpk/build.py` 会自动完成：同步源码 → 校验结构 → 下载官方 `fnpack` 工具 → 执行打包。

```bash
cd nas-monitor
python build-fpk/build.py
```

输出示例：

```
[build-fpk] 源码已同步到 build-fpk/app/（不含 __pycache__）
[build-fpk] 项目结构校验通过，生命周期脚本与 index.cgi 已设为可执行
[build-fpk] 下载 fnpack: https://static2.fnnas.com/fnpack/fnpack-1.3.4-windows-amd64
[build-fpk] 执行: fnpack.exe build --directory ... --nosign
[build-fpk] 构建完成: build-fpk/dist/fnos-monitor.fpk (25935 bytes)
```

产物：`build-fpk/dist/fnos-monitor.fpk`。

脚本参数：

| 参数 | 说明 |
| --- | --- |
| `--signed` | 使用开发者证书签名（需先 `fnpack cert import -key ... -crt ...`）；正式发布用 |
| `--platform {x86,arm,all}` | 覆盖 manifest 的 platform（默认 `all`，纯 Python 通用） |
| `--fnpack /path/to/fnpack` | 使用本地已有的 fnpack 可执行文件，跳过下载 |

脚本会自动识别 Windows / Linux / macOS 与 x86 / ARM，下载对应的 fnpack 二进制并缓存到 `build-fpk/.fnpack-bin/`。

> `--nosign` 的包仅用于本地调试安装，不能上架应用中心。正式发布需要在飞牛开发者平台申请开发者证书，导入后加 `--signed` 重新构建。

### 4.3 FPK 内部结构（理解打包契约）

`fnpack` 把 `build-fpk/` 目录打成 `.fpk`（本质是 tar.gz），关键文件：

| 文件 | 作用 |
| --- | --- |
| `manifest` | 应用身份、版本、平台、端口、依赖等（INI 格式，**不要改成 JSON**） |
| `app.tgz` | 运行时文件：`app.py`、`core/`、`static/`、`requirements.txt`、`ui/`（Web 入口配置、`index.cgi` 同源反代、图标） |
| `cmd/main` | 服务控制：`start` / `stop` / `status`，退出码 0=正常/运行中，3=未运行；启动时把端口写入 `ui/port.conf` |
| `cmd/install_callback` 等 | 生命周期回调（安装/升级/卸载/配置前后），本应用多数为空实现 |
| `config/privilege` | 运行身份（默认以应用包用户运行，非 root） |
| `config/resource` | 资源声明（本应用为空） |
| `wizard/*` | 安装向导；卸载时询问「保留/删除数据」 |
| `ICON.PNG` / `ICON_256.PNG` | 64×64 / 256×256 应用图标 |

Web 入口：manifest 里 `service_port=8686` 且 `desktop_applaunchname=fnos-monitor.Application`，与 `app/ui/config` 中的 `.url` 条目一一对应。

**同源访问（解决域名打开空白页）**：`app/ui/config` 的入口使用 `port:""` + `url:"/cgi/ThirdParty/fnos-monitor/index.cgi/"`，即点击图标时打开的是飞牛 Web 服务器自身的同源路径（IP 与 HTTPS 域名下都成立）。`app/ui/index.cgi` 是一个 curl 反向代理，把该路径后面的请求原样转发到本机 `127.0.0.1:8686` 的 Flask 服务，并支持 GET/POST、转发 Cookie 与 Content-Type。这样前端页面、静态资源与 API 全部与飞牛页面同源，彻底避开「HTTPS 页面加载 HTTP iframe」被浏览器拦截导致的空白页。前端 `static/app.js` 会根据当前 URL 自动计算 `API_BASE`：直连 `http://ip:8686/` 时请求 `/api/...`，走 CGI 时请求 `/cgi/ThirdParty/fnos-monitor/index.cgi/api/...`，两种形态共用一套代码。

端口来源：`cmd/main` 启动时把实际监听端口写入 `ui/port.conf`（`fnos_monitor_port=8686`）；`index.cgi` 读取该文件，读不到则回退到 8686。若修改了 `service_port`，只需改 manifest 一处，重启应用后 CGI 自动跟随。

### 4.4 安装到飞牛 NAS

把 `fnos-monitor.fpk` 上传到 NAS，然后用应用中心「手动安装」；或在 NAS 上：

```bash
appcenter-cli install-fpk fnos-monitor.fpk
appcenter-cli start fnos-monitor
appcenter-cli status fnos-monitor
```

首次启动会自动装好 Python 依赖，稍等片刻后在应用中心打开「NAS 服务器监控」即可。

### 4.5 数据存储位置（升级不丢数据）

运行期数据放在 `TRIM_PKGVAR`（fnOS 为每个应用分配的持久化目录）下的 `data/`：

- `data/servers.json`：服务器配置（凭据密文）
- `data/settings.json`：全局设置（默认抓取间隔等）
- `data/history/*.jsonl`：历史指标
- `secret.key`：加密主密钥（首次启动生成，升级/重装保留）

卸载时向导可选「保留数据」或「删除数据」。

---

## 5. 二次开发指南

### 5.1 改功能 → 重新出包

1. 修改根目录源码（`app.py` / `core/` / `static/` / `requirements.txt`）。
2. 本地跑一遍（第 2 节）验证功能。
3. 执行 `python build-fpk/build.py`，脚本自动把最新源码同步进包。
4. 在 NAS 上覆盖安装新 FPK；`cmd/upgrade_callback` 会保留数据目录。

### 5.2 改应用元信息

编辑 `build-fpk/manifest`：

- `version`：升版本号（如 `1.0.1`）
- `display_name` / `desc`：应用中心显示的名称与描述（desc 支持 HTML，用 `<br />` 换行）
- `service_port`：改默认端口只需改这一处；`cmd/main` 会把端口写入 `ui/port.conf`，`index.cgi` 自动读取，无需改其它文件
- `platform`：纯 Python 保持 `all`

> 注意：`app/ui/config` 的入口 `port` 必须保持为空（`""`）、`url` 保持 `/cgi/ThirdParty/fnos-monitor/index.cgi/`，否则域名(HTTPS)访问会退回独立 8686 端口而再次出现空白页。这段同源入口配置请勿改动。

### 5.3自定义图标

替换 `build-fpk/ICON.PNG`（64×64）与 `ICON_256.PNG`（256×256），以及 `build-fpk/app/ui/images/icon_64.png` / `icon_256.png`。要求：PNG、sRGB、单个文件 ≤1 MB、圆角矩形构图。

### 5.4 版本化注意事项

- 依赖版本写在 `requirements.txt`，打包不固定死（首次启动 pip 安装）；如需锁定，改为 `Flask==3.1.3` 这类精确版本。
- 加密主密钥一旦生成就不要改，否则历史凭据无法解密。
- 不要提交 `data/`、`.venv/`、`*.fpk`、`.fnpack-bin/`（已配置 `.gitignore`）。

---

## 6. 采集原理

单次 SSH 会话执行一条组合命令，读取 `/proc/loadavg`、`free -b`、`df -PB1`、`/proc/net/dev`、`uname`、`/etc/os-release`、`uptime` 等只读信息，在服务端解析为结构化 JSON。对目标系统无写入、无安装要求。

每条命令的输出都用 `<<<KEY>>>` / `<<<END_KEY>>>` 标记包裹后再解析，因此不受列名、表头行、内核版本差异影响。磁盘分区从 `df -PB1` 的数据行读取（自动跳过表头），网络流量从 `/proc/net/dev` 逐接口读取（跳过回环 `lo`），内存按 `free -b` 的 total/used/free/shared/buff-cache/available 六列正确对齐。

### 6.1 CGI 入口的请求方法转发

同源入口 `index.cgi` 会把带请求体的方法（`POST` / `PUT` / `PATCH`）连同 stdin 一起转发给后端。编辑服务器用的是 `PUT`——若只转发 `POST`，保存时请求体丢失，就会出现「改了 IP 但没更新」的现象。二开时若新增带 body 的 API，请确保前端方法与此处转发规则一致。

## 7. 安全提示

- 本应用会保存 SSH 凭据，请仅部署在可信网络，并通过反向代理 + HTTPS 暴露。
- 目标服务器建议使用只读监控账户（无需 sudo 即可读取上述 /proc 与命令）。
- 凭据在落盘前用 Fernet 加密；主密钥保存在 `secret.key`（权限 600）或环境变量 `NAS_MONITOR_SECRET`。
- FPK 默认以非 root 的应用包用户运行。

---

## 8. 参考文档

- fnOS fnpack 打包：<https://developer.fnnas.com/docs/cli/fnpack/>
- fnOS 应用结构 / Manifest / 生命周期：<https://developer.fnnas.com/docs/core-concepts/>
- fnOS DeepSeek Harness 打包说明：<https://fndsh-doc.tnnevol.cn/build/fnpack>
- CGI 同源反向代理方案：<https://club.fnnas.com/forum.php?mod=viewthread&tid=59220>（snltty）
- 飞牛应用入口 URL 拼接规则：<https://club.fnnas.com/forum.php?mod=viewthread&tid=63278>
- CGI 开发避坑指南（环境变量 / stderr / fetch 路径）：<https://halo.tnnevol.cn/archives/飞牛-fnos-应用开发实战-cgi-html-升级面板避坑指南>

---

# 关于作者

> 源码猿（master336）—— 一个把「踩过的坑」写成「别人脚下的路」的技术作者。

## 一句话介绍

**源码猿（master336）**，现就职于**某公司**，担任**高级技术架构师 / 产品售前专家**（腾讯云开发者社区认证）。长期深耕 Java 后端与分布式架构，近年将主要精力投向 **AI Agent、大模型私有化部署与工程化落地**，坚持用「能跑通、可复现、讲原理」的标准写每一篇文章。

## 身份与平台

| 平台 | 主页 | 身份 / 荣誉 |
| --- | --- | --- |
| CSDN 博客 | [master336.blog.csdn.net](https://master336.blog.csdn.net) | 人工智能领域**新星创作者**，原力等级 **298**，累计获赞 **461** 次、评论 **86** 条 |
| 腾讯云开发者社区 | [cloud.tencent.com/developer/user/1558800](https://cloud.tencent.com/developer/user/1558800) | 认证作者 · 某公司｜高级技术架构师、产品售前专家 |

## 技术视野

作者的写作版图横跨「从底层到应用、从传统工程到 AI 原生」的完整链路：

- **后端与架构**：Java、Spring / SpringBoot / SpringCloud、微服务架构、Maven
- **数据与存储**：MySQL、Redis、PostgreSQL、Greenplum、GaussDB、ETL 与大数据处理
- **运维与基础设施**：Linux、Nginx、操作系统、网络协议（TCP/UDP、HTTP/HTTPS、OSI 七层模型）、RabbitMQ
- **前端与客户端**：JavaScript、CSS、Vue.js、HTML、Android、微信小程序
- **AI 与智能化**：机器学习、NLP、图像处理、数据分析、AIGC
- **AI 工程化（近期主线）**：AI Agent 架构与多智能体协同、Ollama / ComfyUI 私有大模型部署、MCP 协议、Skill 资产化、大模型评测与上下文召回

## 写作风格

不同于「Hello World 式」的速食教程，作者的文章有三个鲜明特点：

1. **讲透原理** —— 不满足于告诉你「怎么做」，更在意解释「为什么这么做」；
2. **给出可落地的工程** —— 完整目录结构、核心代码、硬件选型、避坑清单，拿来就能改；
3. **有数据、有出处** —— 明确区分哪些是实测、哪些是预测、哪些不可横向比较，拒绝拍脑袋结论。

近期在腾讯云开发者社区连续产出《用 CodeArts 把一个自托管云相册真正做完》《Ollama 私有大模型部署与生态配置完全指南》《从零构建 AI Agent：一份写给工程师的深度开发指南》《一次讲透 HTTP 与 HTTPS》等长文，几乎保持日更节奏。

## 联系方式

- CSDN：[https://master336.blog.csdn.net](https://master336.blog.csdn.net)
- 腾讯云开发者社区：[https://cloud.tencent.com/developer/user/1558800](https://cloud.tencent.com/developer/user/1558800)

---

## ☕ 支持作者

看到这里，说明你已经陪我读到了文章的最后。

如果这些文字曾经帮你**少踩一个坑、少熬一个夜、少走一次弯路**，那它就是有价值的。写作这件事，靠的不只是兴趣，还有一台够用的机器、几个付费的实验环境、以及愿意花在查证与实测上的时间。

**你的每一份支持，都会变成下一篇文章里的一个真实实验、一次更深入的拆解。**

> 不用有压力 —— 一杯咖啡的钱，就足够让我开心很久。
> 当然，一个点赞、一条评论、一次转发，同样是最好的鼓励。

### 打赏渠道

<div align="center">

| 微信支付 | 支付宝 |
| :---: | :---: |
| ![微信支付二维码](images/wx.png) | ![支付宝二维码](images/zfb.jpg) |
| *推荐使用微信支付* | *支持信用卡 / 花呗付款* |

</div>

### 不打烊的支持方式

如果不方便打赏，下面这些同样珍贵：

- 👍 **点赞** —— 让更多人看到这篇内容
- ⭐ **收藏** —— 下次要用时能第一时间找到
- 💬 **评论** —— 你的问题常常是下一篇选题的起点
- 🔗 **转发** —— 把有用的东西分享给需要的朋友

感谢每一位读到这里的人。我们下篇文章见。

---

*Made with ❤️ by 源码猿（master336）*
