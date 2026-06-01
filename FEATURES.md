# RSS 推送插件功能介绍

RSS 推送插件用于在 Neo-MoFox 中订阅和监控多个 RSS/Atom 源，并将新内容推送到指定聊天流。

## 核心能力

- 多 RSS 源订阅：每个源可独立启用、禁用和配置检查间隔。
- 三种推送模式：支持定时汇总、有更新时推送、关键词兴趣推送。
- 自然语言推送：可将 RSS 条目整理成更适合聊天场景的中文内容。
- 单源代理：每个 RSS 源可单独配置代理地址。
- 抓取重试：RSS 抓取失败后可按配置自动重试。
- 话术重试：自然语言生成失败后可按配置自动重试。
- 去重推送：记录已处理条目，避免重复推送同一内容。
- 命令管理：支持通过 `/rss` 命令管理订阅源和推送目标。

## 推送模式

### 定时一起推送

`scheduled_batch`

按固定间隔检查 RSS 源，将新条目汇总后一次性推送。适合不希望频繁打扰的订阅场景。

### 有更新时推送

`real_time`

检查到新条目后立即推送。适合需要尽快看到更新的订阅场景。

### 按关键词判断兴趣

`keyword_interest`

只推送标题或描述中命中关键词的条目。适合只关注部分主题的订阅场景。

## 常用命令

```text
/rss list
/rss add <名称> <URL>
/rss remove <名称>
/rss on <名称>
/rss off <名称>
/rss mode <名称> <scheduled_batch|real_time|keyword_interest>
/rss keyword <名称> <关键词>
/rss subscribe
/rss unsubscribe
/rss push [名称]
/rss help
```

## 配置入口

配置文件路径：

```text
config/plugins/rss_push/rss_push_config.toml
```

建议通过配置文件维护固定订阅源，通过命令维护当前聊天的推送订阅关系。

## 依赖

插件依赖以下 Python 包：

- `feedparser`
- `aiohttp`
