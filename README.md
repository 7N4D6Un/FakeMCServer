# FakeMCServer

用 Python 模拟原版 Java 版服务端的对外应答，玩家能在多人游戏列表里看到描述、图标和人数，但不能进入世界。
只用标准库，需要 Python 3.8+。

## 快速开始

```bash
python main.py
```

首次运行会在脚本目录生成 `server.json`，在游戏里添加 `localhost` 或 `127.0.0.1` 即可测试。
外网访问需要公网 IP 加端口转发（或内网穿透），并在防火墙放行对应端口。

## 功能

- 服务器列表查询与 Ping（1.7+），以及 Beta 1.8 ~ 1.6 的旧版查询
- 尝试进服时返回踢出提示
- Query 协议（UDP，可选）
- 局域网广播（可选）

## 配置（server.json）

| 项目 | 默认值 | 说明 |
|---|---|---|
| `server-ip` | `""` | 监听地址，留空为所有 IPv4 地址 |
| `server-port` | `25565` | 监听端口 |
| `motd` | `A Minecraft Server` | 支持 `\n`、`§` 代码或 JSON 文本组件 |
| `max-players` | `20` | 显示的最大人数 |
| `players` | `[]` | 虚构的在线玩家名，数量即在线人数 |
| `hide-online-players` | `false` | 列表中不返回玩家名单（不影响 Query） |
| `icon` | `server-icon.png` | 64×64 PNG |
| `enable-status` | `true` | 是否回应列表查询 |
| `version-name` | `auto` | `auto` 按客户端协议号查表，也可填固定文字 |
| `protocol` | `auto` | `auto` 跟随客户端，也可填固定协议号 |
| `fallback-version` | `26.4.1` | 查不到版本名时使用 |
| `kick-message` | `""` | 进服提示，留空用原版提示 |
| `white-list` | `false` | 进服时提示不在白名单（仅提示） |
| `enforce-secure-profile` | `true` | 状态中声明的安全聊天标记 |
| `enable-query` | `false` | 开启 Query |
| `query.port` | `25565` | Query 的 UDP 端口 |
| `level-name` | `world` | Query 返回的地图名 |
| `lan-broadcast` | `false` | 向局域网广播本服务器 |
| `log-to-file` | `false` | 写入 `access.log` |

`server-ip`、`server-port`、`enable-query`、`query.port`、`lan-broadcast`、`log-to-file` 修改后需要重启，其余保存后即生效。

版本固定示例（两项要对应）：

```json
{ "protocol": 779, "version-name": "26.4.1" }
```

## 说明

- 开启日志文件后会记录访问者 IP 和玩家名，且不会自动清理。
- 没有实现登录、加密、正版验证、游戏内容和 RCON。
