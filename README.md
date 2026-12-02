# unlens — 卸载残留考古镜

**把一个 .app 拖进废纸篓，macOS 只回收了冰山一角。** 偏好文件、容器、缓存、启动项、
孤儿 helper 还在 ~/Library 里躺着——有的吃几 MB，有的每次开机都在尝试启动一个早已
不存在的二进制。unlens 对着一个应用名，把残留一次列清：六类判决、体积、账面年龄，
最后给你一个「可释放估算」。全程只读，删什么由你决定。

单文件，零依赖，零联网。macOS 通用（Apple Silicon / Intel 都行），Linux 上 LaunchAgents
部分自动跳过、其余照常工作。

```bash
curl -fsSL https://gcore.jsdelivr.net/gh/tomlen045/unlens@main/unlens.py -o unlens.py
python3 unlens.py selftest   # 26/26 PASS 再用
```

## 为什么

macOS 卸载应用的「正规姿势」是把 .app 拖进废纸篓。但一个 App 在磁盘上从来不止
.app 这一个目录：

| 卸载时 | 实际留下的 |
|---|---|
| .app 本体 | ✅ 进废纸篓 |
| ~/Library/Preferences 里的偏好 | ❌ 永远留下 |
| ~/Library/Containers / Application Support | ❌ 永远留下（容器 often 上百 MB） |
| ~/Library/Caches / Saved State / WebKit | ❌ 永远留下 |
| LaunchAgents / LaunchDaemons | ❌ 留下，且 launchd 还会按点启动它 |
| App 目录里的 helper（升级器/服务进程） | ❌ 留下 |

这些文件没有统一的卸载入口，也没有系统工具能一次看全。`mdfind` 只找得到有索引的，
`find` 写起来一长串还容易漏。unlens 把这件事做成一条命令，并给出**判决编号**，
每一类残留一眼可辨。

## 六类判决

| 编号 | 判决 | 扫什么 |
|---|---|---|
| UR-01 | 偏好残留 | ~/Library/Preferences |
| UR-02 | 容器/应用支持 | Containers / Group Containers / Application Support / Application Scripts |
| UR-03 | 缓存残留 | Caches / Saved Application State / WebKit / Logs |
| UR-04 | 启动项残留 | ~/Library/LaunchAgents、/Library/LaunchAgents、/Library/LaunchDaemons（文件名 / label / 程序路径三重匹配） |
| UR-05 | 孤儿 helper | 应用目录里名字命中、但主程序已不在（或主程序在装的升级器备份） |
| UR-06 | 孤儿启动项 | `--all` 模式：plist 指向的二进制已不存在 |
| UR-90/91/92 | 基线漂移 | 新增残留 / 已被清理 / 体积变化 |

## 用法

```bash
# 按应用名考古（已卸载的也查得到——查的就是它留下的东西）
python3 unlens.py V2rayU

# 从已安装同名 App 的 Info.plist 提取 Bundle ID，命中更准
python3 unlens.py SomeApp --deep

# 全盘孤儿启动项：launchd 每次开机都在试图启动、但二进制已经不在了的 plist
python3 unlens.py --all

# 只要 90 天以前的老残留（新文件可能是你刚装的）
python3 unlens.py SomeApp --min-age 90

# 基线闭环：先存快照，清理后复查漂移
python3 unlens.py SomeApp --baseline save
python3 unlens.py SomeApp --baseline check

# JSON 输出（接脚本 / cron）
python3 unlens.py SomeApp --json
```

退出码：`0` 干净、`1` 发现残留、`2` 参数错误——可以直接接 cron。

## 不变量

1. **只读**：绝不删除、移动、修改任何被扫描对象。唯一会写的是自己的基线文件
   （`~/.unlens/`）。
2. **零依赖零联网**：纯 Python 标准库，无任何网络调用。
3. **不读文件内容**：只看路径名、大小、mtime。LaunchAgents plist 的 label /
   程序路径属于配置元数据，是唯一例外；`--deep` 才尝试读 Info.plist。

## 不替你做决定

unlens 的输出是一份「考古报告」：每一处残留给路径、体积、账面年龄、判决编号。
删不删、怎么删，你自己来。清理偏好文件前先退出对应 App；清理 LaunchAgent 前先
`launchctl unload`；容器里可能有你要的数据（浏览器类 App 尤其）。

## 透镜套件

unlens 是本机透镜套件的第十四件：`installens` 考古**装之前**（下载目录里的安装包），
unlens 考古**卸之后**（Library 里的残留）——一头一尾，闭环。

| 透镜 | 管什么 |
|---|---|
| porteye | 端口监听 |
| suidhunt | SUID 提权面 |
| authguard | 登录入口 |
| callhome | 外联流量 |
| freshlens | 近期文件异动 |
| pathlens | PATH 劫持 |
| histlens | shell 历史 |
| niclens | 网卡配置 |
| launchlens | 自启动审计（在跑的） |
| dupehawk | 重复内容 |
| diskhound | 幽灵文件（df-du 差值） |
| installens | 安装包考古 |
| **unlens** | **卸载残留考古（本工具）** |

## 自测

```bash
python3 unlens.py selftest   # 26 项：正反例双向 + 基线闭环 + 只读不变量
```

测试在合成 HOME（临时目录）里进行，不碰真实用户目录；正例保证命中、负例保证不误伤、
只读不变量用全树指纹前后对比验证。

## License

MIT
