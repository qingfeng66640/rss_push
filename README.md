# RSS 推送插件

多源 RSS 订阅监控与智能推送插件，支持三种推送模式、多源独立配置、关键词过滤、命令管理。

## 功能特性

- **多源管理** — 同时监控多个 RSS/Atom 订阅源，每个源可单独配置
- **三种推送模式** — 定时批量推送、实时推送、关键词兴趣推送
- **关键词过滤** — 只推送你关心的话题，支持多关键词匹配
- **命令管理** — 通过 `/rss` 命令动态增删源、切换模式、管理推送目标
- **配置文件管理** — 所有源和目标直接写在 TOML 配置中，重启不丢失
- **GUID 去重** — 自动追踪已推送条目，避免重复推送

## 推送模式说明

| 模式 | 说明 | 适用场景 |
|------|------|----------|
| `scheduled_batch`（定时一起推送） | 按固定间隔汇总所有新条目，一次性批量推送 | 资讯日报、博客汇总，减少打扰 |
| `real_time`（有更新时推送） | 每次检查发现新条目立即推送 | 版本发布、安全公告、突发新闻 |
| `keyword_interest`（按关键词判断兴趣） | 只推送标题或描述含有关键词的条目 | 只关注特定话题（如 AI、开源项目） |

## 快速开始

### 1. 启用插件

将插件放入 `plugins/` 目录，确保已安装依赖：

```bash
pip install feedparser aiohttp
```

重启机器人，插件自动加载。

### 2. 编辑配置

打开 `config/plugins/rss_push/rss_push_config.toml`，添加订阅源和推送目标：

```toml
[general]
default_push_mode = "scheduled_batch"    # 默认推送模式
default_check_interval = 300             # 默认检查间隔（秒）
max_items_per_push = 5                   # 每次推送最大条数
fetch_retry_count = 2                    # RSS 抓取失败后的重试次数
fetch_retry_interval = 5                 # 每次 RSS 抓取重试前等待的秒数
chatter_retry_count = 2                  # 自然话术生成失败后的重试次数
chatter_retry_interval = 10              # 每次话术重试前等待的秒数

[[sources]]
name = "知乎日报"
url = "https://daily.zhihu.com/rss"
enabled = true

[[sources]]
name = "V2EX"
url = "https://v2ex.com/feed.xml"
enabled = true
push_mode = "keyword_interest"
keywords = ["Python", "Linux", "程序员"]

[[push_targets]]
stream_id = "qq_group_123456"
enabled = true

[[push_targets]]
stream_id = "qq_user_789"
enabled = true
```

也可在聊天中通过命令管理，不需要手动编辑配置。

### 3. 订阅推送

在需要接收 RSS 推送的聊天中发送：

```
/rss subscribe
```

就会将当前聊天加入推送目标列表。

### 4. 添加订阅源

```
/rss add 知乎日报 https://daily.zhihu.com/rss
```

## 命令参考

### 源管理

| 命令 | 说明 |
|------|------|
| `/rss list` | 列出所有 RSS 源及状态（启用、模式、最后检查时间） |
| `/rss add <名称> <URL>` | 添加新的 RSS 源 |
| `/rss remove <名称>` | 删除 RSS 源 |
| `/rss on <名称>` | 启用 RSS 源 |
| `/rss off <名称>` | 禁用 RSS 源（不删除配置） |

### 推送模式

| 命令 | 说明 |
|------|------|
| `/rss mode <名称> scheduled_batch` | 设为定时一起推送 |
| `/rss mode <名称> real_time` | 设为有更新时推送 |
| `/rss mode <名称> keyword_interest` | 设为按关键词判断兴趣 |
| `/rss keyword <名称> <关键词...>` | 设置关键词过滤（空格分隔多个词） |

### 推送目标

| 命令 | 说明 |
|------|------|
| `/rss subscribe` | 将当前聊天加入推送目标 |
| `/rss unsubscribe` | 将当前聊天移出推送目标 |

### 手动操作

| 命令 | 说明 |
|------|------|
| `/rss push` | 手动检查所有源并推送新条目 |
| `/rss push <名称>` | 手动检查指定源并推送 |
| `/rss help` | 显示帮助信息 |

## 配置详解

配置文件位于 `config/plugins/rss_push/rss_push_config.toml`。

### `[general]` — 全局设置

```toml
[general]
# 默认推送模式，各源可单独覆盖
# scheduled_batch  — 定时一起推送（推荐）
# real_time        — 有更新时推送
# keyword_interest — 按关键词判断兴趣
default_push_mode = "scheduled_batch"

# 全局默认检查间隔（秒），最短 60 秒
# 300   = 5分钟（适合新闻类）
# 600   = 10分钟（适合博客/论坛）
# 1800  = 30分钟（适合更新较慢的源）
# 3600  = 1小时（适合极少更新的源）
default_check_interval = 300

# 每次推送每个源最多包含的条目数，防止刷屏
# 范围 1~20，推荐 5
max_items_per_push = 5

# RSS 源抓取失败后的重试次数
# 0 = 不重试
fetch_retry_count = 2

# RSS 源抓取失败后的重试等待时间（秒）
fetch_retry_interval = 5

# RSS 自然话术生成失败后的重试次数
# 固定使用 model.toml 中的 model_tasks.actor，不切换其他小模型
# 0 = 不重试
chatter_retry_count = 2

# RSS 自然话术生成失败后的重试等待时间（秒）
# 每次失败后等待该时间再重试，全部失败才回退到默认格式
chatter_retry_interval = 10
```

### `[[sources]]` — 订阅源

可添加多个 `[[sources]]` 块：

```toml
[[sources]]
name = "源名称"           # 唯一标识，用于命令管理
url = "https://..."       # RSS/Atom 订阅地址
proxy = ""                # （可选）该源单独使用的代理，留空直连
enabled = true            # 是否启用
push_mode = "..."         # （可选）覆盖全局推送模式
check_interval = 300      # （可选）覆盖全局检查间隔
keywords = ["AI", "GPT"]  # （可选）keyword_interest 模式下的关键词
```

### `[[push_targets]]` — 推送目标

可添加多个 `[[push_targets]]` 块：

```toml
[[push_targets]]
stream_id = "qq_group_123456"  # 聊天流 ID
enabled = true                 # 是否启用
```

## 单源代理配置

如果某个 RSS 源无法直连访问，可以只给这个源配置代理，不影响其他源：

```toml
[[sources]]
name = "GitHub Trending"
url = "https://github.com/trending.rss"
proxy = "http://127.0.0.1:7890"
enabled = true
```

代理字段支持 HTTP/HTTPS 代理地址。没有写协议头时会自动按 HTTP 代理处理，例如：

```toml
proxy = "http://127.0.0.1:7890"
proxy = "127.0.0.1:7890"
proxy = "http://user:pass@127.0.0.1:7890"
```

留空或不写 `proxy` 表示该源直连。

## 完整配置示例

```toml
[general]
default_push_mode = "scheduled_batch"
default_check_interval = 300
max_items_per_push = 5
fetch_retry_count = 2
fetch_retry_interval = 5
chatter_retry_count = 2
chatter_retry_interval = 10

[[sources]]
name = "知乎日报"
url = "https://daily.zhihu.com/rss"
enabled = true

[[sources]]
name = "V2EX"
url = "https://v2ex.com/feed.xml"
enabled = true
push_mode = "keyword_interest"
keywords = ["Python", "Linux", "程序员"]

[[sources]]
name = "GitHub Trending"
url = "https://github.com/trending.rss"
proxy = "http://127.0.0.1:7890"
enabled = true
check_interval = 600
push_mode = "real_time"

[[sources]]
name = "少数派"
url = "https://sspai.com/feed"
enabled = false

[[push_targets]]
stream_id = "qq_group_123456"
enabled = true

[[push_targets]]
stream_id = "qq_user_789"
enabled = true
```

## Neo-MoFox 1.2.0-rc 兼容说明

- 本插件只注册 `service` 和 `command` 组件，不包含 `action` 或 `agent` 组件，因此不需要声明 `associated_types`。
- 本插件不直接依赖 `napcat` 或 `onebot` 适配器名称，推送目标仍使用聊天流 `stream_id`。
- 升级到 Neo-MoFox 1.2.0-rc 后，请确认原有推送目标对应的聊天流已经迁移到新的 OneBot adapter；如推送失败，可在目标聊天中重新执行 `/rss subscribe` 生成新的推送目标。

## 常见问题

**Q: 如何确认插件正常运行？**

A: 使用 `/rss list` 查看源状态。如果有"最后检查时间"说明运行正常。

**Q: 为什么没有收到推送？**

A: 请检查以下几点：
1. 是否执行了 `/rss subscribe` 订阅推送目标
2. RSS 源是否启用（`/rss list` 查看）
3. 如果是 `keyword_interest` 模式，是否配置了关键词
4. 检查机器人日志是否有错误信息

**Q: 关键词匹配规则是什么？**

A: 不区分大小写的子串匹配。即标题或描述中包含任意一个关键词即算匹配。
例如关键词 "AI" 会匹配 "ai"、"AI"、"Ai"、"CHATAI" 等。

**Q: 已读条目会重复推送吗？**

A: 不会。插件使用条目的 GUID（唯一标识）去重，已推送的条目不会再次发送。
去重记录保存在插件存储中，重启后仍然有效。

**Q: 支持 Atom 格式吗？**

A: 支持。feedparser 库同时兼容 RSS 和 Atom 格式。
