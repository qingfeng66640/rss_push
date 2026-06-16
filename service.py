"""RSS 推送服务 — 核心抓取、解析、过滤与推送逻辑。

负责 RSS feed 的 HTTP 抓取、feedparser 解析、新条目检测、
关键词过滤以及向目标聊天流的消息推送。

RSS 源和推送目标定义在插件 TOML 配置文件中，
支持直接编辑配置文件或通过 /rss 命令运行时管理。
"""

from __future__ import annotations

import asyncio
import re
import time
from datetime import datetime
from pathlib import Path
from typing import TYPE_CHECKING, Any

from src.app.plugin_system.api import send_api, storage_api
from src.app.plugin_system.api.log_api import get_logger
from src.core.components.base.service import BaseService

from .chatter import RssPushChatter
from .config import PushMode, RssPluginConfig

if TYPE_CHECKING:
    from src.core.components.base.plugin import BasePlugin

logger = get_logger("rss_push.service")

_STORE_NAME = "rss_push"
_SEEN_GUIDS_KEY = "seen_guids"
_SOURCE_STATE_KEY = "source_state"
_PREMARK_KEY = "premark_done"

_lock = asyncio.Lock()


def _now() -> float:
    return time.time()


class RssService(BaseService):
    """RSS 订阅源监控与推送服务。

    负责：
    - 按计划检查 RSS 源更新
    - 解析 feed 内容
    - 根据推送模式过滤条目
    - 推送到已配置的目标流

    源和推送目标从插件 TOML 配置读取（config/plugins/rss_push/rss_push_config.toml）。
    其他插件通过 get_service("rss_push:service:rss_service") 调用。
    """

    service_name: str = "rss_service"
    service_description: str = "RSS 订阅源监控与推送服务"
    version: str = "1.0.0"

    def __init__(self, plugin: BasePlugin) -> None:
        """初始化 RssService。

        Args:
            plugin: 所属插件实例
        """
        super().__init__(plugin)
        self._seen_guids: dict[str, dict[str, float]] = {}
        """已见 GUID 缓存 {source_name: {guid: timestamp}}。"""

        self._source_state: dict[str, dict[str, Any]] = {}
        """源状态 {source_name: {last_check, last_error, ...}}。"""

        self._initialized: bool = False
        """是否已从存储加载状态。"""

        self._push_chatter = RssPushChatter()
        """RSS 推送话术生成器。"""

        self._premark_needed: bool = True
        """是否需要首次预热（仅记录 GUID 不推送），避免首次启动推送全部历史条目。"""

    # ── 初始化 ──────────────────────────────────────────────────────────────

    async def initialize(self) -> None:
        """初始化存储状态（幂等）。"""
        if self._initialized:
            return

        seen = await storage_api.load_json(_STORE_NAME, _SEEN_GUIDS_KEY)
        if seen is not None:
            self._seen_guids = seen

        state = await storage_api.load_json(_STORE_NAME, _SOURCE_STATE_KEY)
        if state is not None:
            self._source_state = state

        # 判断是否需要首次预热
        # 如果 storage 中既无 premark 标记、又无已见 GUID（或为空），说明是全新实例
        premark_done = await storage_api.load_json(_STORE_NAME, _PREMARK_KEY)
        self._premark_needed = premark_done is None and not self._seen_guids
        if self._premark_needed:
            logger.info("首次启动：将在首次检查时记录现有条目 GUID，跳过推送")

        self._initialized = True
        logger.info("RSS 服务已初始化")

    def _get_config(self) -> RssPluginConfig:
        """获取插件配置。

        Returns:
            RssPluginConfig 实例
        """
        cfg = self.plugin.config
        if isinstance(cfg, RssPluginConfig):
            return cfg
        return RssPluginConfig()

    def _save_config(self) -> None:
        """将当前配置写回 TOML 文件。"""
        cfg = self._get_config()
        data = cfg.model_dump()

        # 确定配置文件路径
        path = cfg.get_default_path()
        if path is None:
            path = Path("config/plugins/rss_push/rss_push_config.toml")

        path.parent.mkdir(parents=True, exist_ok=True)
        toml = self._render_config_toml(data)
        path.write_text(toml, encoding="utf-8")
        logger.debug(f"配置已保存: {path}")

    def _render_config_toml(self, data: dict) -> str:
        """将配置数据渲染为 TOML 格式字符串。

        仅处理 RssPluginConfig 模型所需的 TOML 子集：
        [section]、[[array_section]]、字符串、整数、布尔、字符串列表。

        Args:
            data: model_dump() 输出的配置字典

        Returns:
            TOML 格式文本
        """
        lines: list[str] = []

        # ── [general] ────────────────────────────────────────────────────
        general = data.get("general", {})
        lines.append("# 全局设置")
        lines.append("[general]")
        lines.extend(self._render_fields(general))
        lines.append("")

        # ── [[sources]] ──────────────────────────────────────────────────
        sources = data.get("sources", [])
        if sources:
            for i, src in enumerate(sources):
                if i == 0:
                    lines.append("# RSS 订阅源")
                lines.append("[[sources]]")
                lines.extend(self._render_fields(src))
                lines.append("")
        else:
            lines.append("# RSS 订阅源（暂无，请添加）")
            lines.append("[[sources]]")
            lines.append('# name = "example"')
            lines.append('# url = "https://example.com/feed.xml"')
            lines.append('# proxy = "http://127.0.0.1:7890"')
            lines.append("# enabled = true")
            lines.append("")

        # ── [[push_targets]] ────────────────────────────────────────────
        targets = data.get("push_targets", [])
        if targets:
            for i, tgt in enumerate(targets):
                if i == 0:
                    lines.append("# 推送目标列表")
                lines.append("[[push_targets]]")
                lines.extend(self._render_fields(tgt))
                lines.append("")
        else:
            lines.append("# 推送目标列表（暂无，请添加或在聊天中使用 /rss subscribe）")
            lines.append("[[push_targets]]")
            lines.append('# stream_id = "qq_group_123456"')
            lines.append("# enabled = true")
            lines.append("")

        return "\n".join(lines).rstrip() + "\n"

    @staticmethod
    def _render_fields(data: dict) -> list[str]:
        """将字典渲染为 TOML 键值行列表。

        按固定顺序输出字段，保证每次生成结果一致。

        Args:
            data: 字段字典，键为字段名，值为字段值

        Returns:
            TOML 键值行列表
        """
        # 字段渲染顺序（保证确定性输出）
        field_order = [
            "enabled", "default_push_mode", "default_check_interval", "max_items_per_push",
            "fetch_retry_count", "fetch_retry_interval",
            "chatter_retry_count", "chatter_retry_interval",
            "name", "url", "proxy", "push_mode", "check_interval", "keywords",
            "stream_id",
        ]

        # Pydantic model_dump 输出字段名的顺序不确定，按 field_order 排序
        seen: set[str] = set()
        result: list[str] = []

        def add_field(key: str, value: Any) -> None:
            """渲染单个字段为 TOML 行。"""
            if value is None:
                return  # 跳过 None 值字段
            result.append(f"{key} = {RssService._toml_value(value)}")

        for key in field_order:
            if key in data:
                add_field(key, data[key])
                seen.add(key)

        # 处理 field_order 中未覆盖的剩余字段
        for key in data:
            if key not in seen:
                add_field(key, data[key])

        return result

    @staticmethod
    def _toml_value(value: Any) -> str:
        """将 Python 值序列化为 TOML 值字符串。

        Args:
            value: Python 值

        Returns:
            TOML 值字符串
        """
        if isinstance(value, bool):
            return "true" if value else "false"
        if isinstance(value, int):
            return str(value)
        if isinstance(value, float):
            return repr(value)
        if isinstance(value, str):
            escaped = value.replace("\\", "\\\\").replace('"', '\\"')
            return f'"{escaped}"'
        if isinstance(value, list):
            items = [RssService._toml_value(v) for v in value]
            return "[" + ", ".join(items) + "]"
        return f'"{str(value)}"'

    # ── RSS 源管理 ─────────────────────────────────────────────────────────

    async def get_sources(self) -> list[dict[str, Any]]:
        """获取所有 RSS 源。

        Returns:
            源数据列表（字典格式）
        """
        cfg = self._get_config()
        return [s.model_dump() for s in cfg.sources]

    def _get_enabled_sources(self) -> list[dict[str, Any]]:
        """获取所有启用的源。

        Returns:
            启用的源列表
        """
        cfg = self._get_config()
        return [
            s.model_dump()
            for s in cfg.sources
            if s.enabled and s.name and s.url
        ]

    def _find_source(self, name: str) -> Any | None:
        """按名称查找源配置对象。

        Args:
            name: 源名称

        Returns:
            找到的 RssSourceSection 对象，未找到返回 None
        """
        cfg = self._get_config()
        for s in cfg.sources:
            if s.name == name:
                return s
        return None

    def _get_effective_push_mode(self, source: dict[str, Any]) -> PushMode:
        """获取源的有效推送模式。

        Args:
            source: 源数据字典

        Returns:
            推送模式枚举
        """
        mode_str = source.get("push_mode")
        if mode_str:
            try:
                return PushMode(mode_str)
            except ValueError:
                pass
        return self._get_config().general.default_push_mode

    def _get_effective_interval(self, source: dict[str, Any]) -> int:
        """获取源的有效检查间隔。

        Args:
            source: 源数据字典

        Returns:
            检查间隔（秒）
        """
        cfg = self._get_config()
        interval = source.get("check_interval")
        if isinstance(interval, (int, float)) and int(interval) >= 60:
            return int(interval)
        return int(cfg.general.default_check_interval)

    def _should_check_source(self, source: dict[str, Any], now_ts: float) -> bool:
        """判断 RSS 源是否到达本次检查时间。

        Args:
            source: 源数据字典
            now_ts: 当前时间戳

        Returns:
            是否需要检查该源
        """
        name = source.get("name", "")
        state = self._source_state.get(name, {})
        last_check = state.get("last_check", 0)
        if not isinstance(last_check, (int, float)) or last_check <= 0:
            return True

        interval = self._get_effective_interval(source)
        return now_ts - float(last_check) >= interval

    async def add_source(self, name: str, url: str) -> tuple[bool, str]:
        """添加 RSS 源到配置。

        Args:
            name: 源名称
            url: 订阅地址

        Returns:
            (是否成功, 消息)
        """
        if not name or not name.strip():
            return False, "源名称不能为空"
        if not url.startswith(("http://", "https://")):
            return False, "URL 必须以 http:// 或 https:// 开头"

        cfg = self._get_config()
        if any(s.name == name.strip() for s in cfg.sources):
            return False, f"源 [{name}] 已存在"

        from .config import RssSourceSection

        new_source = RssSourceSection(name=name.strip(), url=url.strip())
        cfg.sources = list(cfg.sources) + [new_source]
        self._save_config()
        logger.info(f"添加 RSS 源: {name} -> {url}")
        return True, f"源 [{name}] 已添加"

    async def remove_source(self, name: str) -> tuple[bool, str]:
        """从配置删除 RSS 源。

        Args:
            name: 源名称

        Returns:
            (是否成功, 消息)
        """
        cfg = self._get_config()
        before = len(cfg.sources)
        cfg.sources = [s for s in cfg.sources if s.name != name]

        if len(cfg.sources) == before:
            return False, f"源 [{name}] 不存在"

        self._save_config()

        # 清理运行状态
        self._seen_guids.pop(name, None)
        self._source_state.pop(name, None)
        await storage_api.save_json(_STORE_NAME, _SEEN_GUIDS_KEY, self._seen_guids)
        await storage_api.save_json(_STORE_NAME, _SOURCE_STATE_KEY, self._source_state)

        return True, f"源 [{name}] 已删除"

    async def set_source_enabled(self, name: str, enabled: bool) -> tuple[bool, str]:
        """启用或禁用 RSS 源。

        Args:
            name: 源名称
            enabled: 是否启用

        Returns:
            (是否成功, 消息)
        """
        source = self._find_source(name)
        if source is None:
            return False, f"源 [{name}] 不存在"

        source.enabled = enabled
        self._save_config()
        status = "已启用" if enabled else "已禁用"
        return True, f"源 [{name}] {status}"

    async def set_source_mode(self, name: str, mode: str) -> tuple[bool, str]:
        """设置源推送模式。

        Args:
            name: 源名称
            mode: 推送模式字符串

        Returns:
            (是否成功, 消息)
        """
        try:
            PushMode(mode)
        except ValueError:
            return False, (
                f"无效推送模式: {mode}\n"
                f"可选: scheduled_batch（定时一起推送）, "
                f"real_time（有更新时推送）, "
                f"keyword_interest（按关键词判断兴趣）"
            )

        source = self._find_source(name)
        if source is None:
            return False, f"源 [{name}] 不存在"

        source.push_mode = mode
        self._save_config()
        mode_labels = {
            "scheduled_batch": "定时一起推送",
            "real_time": "有更新时推送",
            "keyword_interest": "按关键词判断兴趣",
        }
        return True, f"源 [{name}] 模式已设为: {mode_labels.get(mode, mode)}"

    async def set_source_keywords(self, name: str, keywords: list[str]) -> tuple[bool, str]:
        """设置源的关键词列表。

        Args:
            name: 源名称
            keywords: 关键词列表

        Returns:
            (是否成功, 消息)
        """
        source = self._find_source(name)
        if source is None:
            return False, f"源 [{name}] 不存在"

        source.keywords = [k.strip() for k in keywords if k.strip()]
        self._save_config()
        return True, f"源 [{name}] 关键词已更新: {', '.join(source.keywords)}"

    # ── 推送目标管理 ───────────────────────────────────────────────────────

    async def get_push_targets(self) -> list[dict[str, Any]]:
        """获取所有推送目标。

        Returns:
            目标列表
        """
        cfg = self._get_config()
        return [t.model_dump() for t in cfg.push_targets]

    def _get_enabled_targets(self) -> list[dict[str, Any]]:
        """获取所有启用的推送目标。

        Returns:
            启用的目标列表
        """
        cfg = self._get_config()
        return [
            t.model_dump() for t in cfg.push_targets if t.enabled and t.stream_id
        ]

    async def add_push_target(self, stream_id: str) -> tuple[bool, str]:
        """添加推送目标到配置。

        Args:
            stream_id: 聊天流 ID

        Returns:
            (是否成功, 消息)
        """
        if not stream_id or not stream_id.strip():
            return False, "stream_id 不能为空"

        cfg = self._get_config()
        if any(t.stream_id == stream_id.strip() for t in cfg.push_targets):
            return False, "该推送目标已存在"

        from .config import PushTargetSection

        new_target = PushTargetSection(stream_id=stream_id.strip())
        cfg.push_targets = list(cfg.push_targets) + [new_target]
        self._save_config()
        return True, "已订阅 RSS 推送"

    async def remove_push_target(self, stream_id: str) -> tuple[bool, str]:
        """从配置移除推送目标。

        Args:
            stream_id: 聊天流 ID

        Returns:
            (是否成功, 消息)
        """
        cfg = self._get_config()
        before = len(cfg.push_targets)
        cfg.push_targets = [t for t in cfg.push_targets if t.stream_id != stream_id]

        if len(cfg.push_targets) == before:
            return False, "该推送目标不存在"

        self._save_config()
        return True, "已取消 RSS 推送订阅"

    # ── 核心检查与推送 ─────────────────────────────────────────────────────

    async def check_source(self, source: dict[str, Any]) -> list[dict[str, Any]]:
        """检查单个 RSS 源，返回新条目列表。

        Args:
            source: 源数据字典

        Returns:
            新条目列表（空列表表示无更新或出错）
        """
        name = source.get("name", "?")
        url = source.get("url", "")

        proxy = self._normalize_proxy(source.get("proxy") or None)

        try:
            xml_content = await self._fetch_feed(url, proxy=proxy)
            if not xml_content:
                return []

            items = await self._parse_feed(xml_content)
            if not items:
                return []

            new_items = await self._filter_new_items(name, items)

            # 更新源状态
            state = self._source_state.setdefault(name, {})
            state["last_check"] = _now()
            state["last_item_count"] = len(items)
            state["last_new_count"] = len(new_items)
            if items:
                state["last_item_title"] = items[0].get("title", "")
            state.pop("last_error", None)

            return new_items
        except Exception as e:
            logger.error(f"检查源 [{name}] 失败: {e}")
            state = self._source_state.setdefault(name, {})
            state["last_check"] = _now()
            state["last_error"] = str(e)
            return []

    async def check_all_sources(self) -> dict[str, list[dict[str, Any]]]:
        """检查所有启用且到达检查时间的源。

        Returns:
            {source_name: [new_items]} 映射
        """
        async with _lock:
            sources = self._get_enabled_sources()
            results: dict[str, list[dict[str, Any]]] = {}
            now_ts = _now()
            checked_count = 0

            for source in sources:
                name = source.get("name", "?")
                if not self._should_check_source(source, now_ts):
                    interval = self._get_effective_interval(source)
                    last_check = self._source_state.get(name, {}).get("last_check", 0)
                    remaining = max(0, int(interval - (now_ts - float(last_check))))
                    logger.debug(f"源 [{name}] 未到检查时间，跳过（剩余约 {remaining}s）")
                    continue

                checked_count += 1
                items = await self.check_source(source)
                if items:
                    results[source["name"]] = items

            # 首次预热：只记录新 GUID，不返回新条目
            if self._premark_needed and checked_count > 0:
                self._premark_needed = False
                await storage_api.save_json(_STORE_NAME, _PREMARK_KEY, True)
                logger.info(
                    f"首次预热完成，已记录到期源的现有 GUID，共检查 {checked_count} 个源"
                )
                return {}

            # 持久化已见 GUID 和状态
            await storage_api.save_json(_STORE_NAME, _SEEN_GUIDS_KEY, self._seen_guids)
            await storage_api.save_json(_STORE_NAME, _SOURCE_STATE_KEY, self._source_state)

            return results

    async def push_source_items(
        self,
        source_name: str,
        items: list[dict[str, Any]],
    ) -> None:
        """推送指定源的新条目到所有目标流。

        根据推送模式决定哪些条目实际推送。

        Args:
            source_name: 源名称
            items: 待推送条目列表
        """
        if not items:
            logger.debug(f"源 [{source_name}] 无新条目，不推送")
            return

        source = self._find_source(source_name)
        if source is None:
            return

        source_dict = source.model_dump()
        mode = self._get_effective_push_mode(source_dict)
        push_items: list[dict[str, Any]] = []

        if mode == PushMode.KEYWORD_INTEREST:
            keywords = source_dict.get("keywords", [])
            if keywords:
                push_items = self._apply_keyword_filter(items, keywords)
            else:
                logger.info(f"源 [{source_name}] 为 keyword_interest 模式但未配置关键词，跳过")
                return
        elif mode == PushMode.REAL_TIME:
            push_items = items
        else:
            push_items = items

        if not push_items:
            return

        targets = self._get_enabled_targets()
        if not targets:
            logger.info(f"源 [{source_name}] 有新条目但未配置推送目标")
            return

        max_items = self._get_config().general.max_items_per_push
        push_items = push_items[:max_items]

        logger.info(
            f"推送 [{source_name}] {len(push_items)} 条到 {len(targets)} 个目标 "
            f"(模式: {mode.value})"
        )

        for target in targets:
            await self._push_to_target(
                source_name, push_items, mode, target["stream_id"]
            )

    async def get_source_status(self) -> list[dict[str, Any]]:
        """获取所有源的状态信息。

        Returns:
            状态字典列表
        """
        sources = await self.get_sources()
        statuses: list[dict[str, Any]] = []

        mode_labels = {
            PushMode.SCHEDULED_BATCH: "定时批量",
            PushMode.REAL_TIME: "实时推送",
            PushMode.KEYWORD_INTEREST: "关键词过滤",
        }

        for source in sources:
            name = source.get("name", "")
            state = self._source_state.get(name, {})
            mode = self._get_effective_push_mode(source)
            last_check = state.get("last_check", 0)

            statuses.append({
                "name": name,
                "url": source.get("url", ""),
                "enabled": source.get("enabled", False),
                "push_mode": mode.value,
                "push_mode_label": mode_labels.get(mode, mode.value),
                "check_interval": self._get_effective_interval(source),
                "proxy": source.get("proxy", ""),
                "keywords": source.get("keywords", []),
                "last_check": last_check,
                "last_check_str": datetime.fromtimestamp(last_check).strftime("%Y-%m-%d %H:%M:%S")
                if last_check > 0 else "从未",
                "last_item_count": state.get("last_item_count", 0),
                "last_new_count": state.get("last_new_count", 0),
                "last_item_title": state.get("last_item_title", ""),
                "last_error": state.get("last_error", ""),
            })

        return statuses

    # ── 内部：网络与解析 ─────────────────────────────────────────────────

    @staticmethod
    def _normalize_proxy(proxy: Any) -> str | None:
        """规范化代理地址。

        aiohttp 的 proxy 参数需要完整 URL。为兼容配置中常见的
        "127.0.0.1:7890" 写法，这里自动补全为 "http://127.0.0.1:7890"。

        Args:
            proxy: 配置中的代理值

        Returns:
            可传给 aiohttp 的代理 URL；未配置时返回 None
        """
        if not isinstance(proxy, str):
            return None

        proxy = proxy.strip()
        if not proxy:
            return None

        if "://" not in proxy:
            return f"http://{proxy}"

        return proxy

    async def _fetch_feed_once(
        self,
        url: str,
        proxy: str | None = None,
    ) -> str | None:
        """执行一次 HTTP GET 获取 RSS feed XML。

        Args:
            url: RSS feed URL
            proxy: 当前 RSS 源单独使用的代理地址，留空则直连

        Returns:
            XML 文本，失败返回 None
        """
        import aiohttp

        timeout = aiohttp.ClientTimeout(total=30)
        async with aiohttp.ClientSession(timeout=timeout) as session:
            async with session.get(url, proxy=proxy, headers={
                "User-Agent": (
                    "Mozilla/5.0 (compatible; Neo-MoFox RSS Reader/1.0)"
                ),
                "Accept": (
                    "application/rss+xml, application/atom+xml, "
                    "application/xml, text/xml"
                ),
            }) as resp:
                if resp.status != 200:
                    proxy_hint = "（代理）" if proxy else ""
                    logger.warning(f"HTTP {resp.status} 抓取 {url} {proxy_hint}")
                    return None
                return await resp.text()

    async def _fetch_feed(self, url: str, proxy: str | None = None) -> str | None:
        """HTTP GET 获取 RSS feed XML，失败时按配置重试。

        Args:
            url: RSS feed URL
            proxy: 当前 RSS 源单独使用的代理地址，留空则直连

        Returns:
            XML 文本，失败返回 None
        """
        cfg = self._get_config().general
        retry_count = max(0, int(cfg.fetch_retry_count))
        retry_interval = max(1, int(cfg.fetch_retry_interval))
        total_attempts = retry_count + 1

        for attempt in range(1, total_attempts + 1):
            try:
                xml_content = await self._fetch_feed_once(url, proxy=proxy)
                if xml_content:
                    return xml_content
            except asyncio.TimeoutError:
                proxy_hint = f"，代理: {proxy}" if proxy else ""
                logger.warning(
                    f"抓取超时: {url}{proxy_hint} "
                    f"({attempt}/{total_attempts})"
                )
            except Exception as e:
                proxy_hint = f"，代理: {proxy}" if proxy else ""
                logger.warning(
                    f"抓取失败 {url}{proxy_hint}: {e} "
                    f"({attempt}/{total_attempts})"
                )

            if attempt < total_attempts:
                logger.info(
                    f"RSS 抓取将在 {retry_interval}s 后重试: {url} "
                    f"({attempt}/{total_attempts})"
                )
                await asyncio.sleep(retry_interval)

        return None

    async def _parse_feed(self, xml_content: str) -> list[dict[str, Any]]:
        """解析 RSS/Atom feed XML（在 executor 中运行）。

        Args:
            xml_content: Feed XML 文本

        Returns:
            条目列表，每项包含 title/link/description/published/guid
        """
        import feedparser

        def _parse() -> list[dict[str, Any]]:
            """同步解析 feed。"""
            feed = feedparser.parse(xml_content)
            entries: list[dict[str, Any]] = []

            for entry in feed.entries:
                item: dict[str, Any] = {
                    "title": entry.get("title", "(无标题)"),
                    "link": entry.get("link", ""),
                    "description": "",
                    "published": "",
                    "guid": "",
                }

                # 摘要
                if hasattr(entry, "summary"):
                    item["description"] = entry.summary
                elif hasattr(entry, "description"):
                    item["description"] = entry.description

                # 清理 HTML 标签
                item["description"] = re.sub(
                    r"<[^>]+>", "", item["description"]
                ).strip()
                if len(item["description"]) > 300:
                    item["description"] = item["description"][:300] + "…"

                # 发布日期
                if hasattr(entry, "published"):
                    item["published"] = entry.published
                elif hasattr(entry, "updated"):
                    item["published"] = entry.updated

                # GUID
                if hasattr(entry, "id"):
                    item["guid"] = entry.id
                elif entry.get("link"):
                    item["guid"] = entry.link
                else:
                    item["guid"] = entry.get("title", "")

                entries.append(item)

            return entries

        try:
            return await asyncio.to_thread(_parse)
        except Exception as e:
            logger.error(f"解析 feed 失败: {e}")
            return []

    # ── 内部：过滤 ────────────────────────────────────────────────────────

    async def _filter_new_items(
        self,
        source_name: str,
        items: list[dict[str, Any]],
    ) -> list[dict[str, Any]]:
        """过滤出未见过的新条目。

        Args:
            source_name: 源名称
            items: 全部条目

        Returns:
            新条目列表
        """
        source_guids = self._seen_guids.setdefault(source_name, {})
        new_items: list[dict[str, Any]] = []

        for item in items:
            guid = item.get("guid", "")
            if not guid:
                continue
            if guid not in source_guids:
                source_guids[guid] = _now()
                new_items.append(item)

        # 限制 seen_guids 大小防止无限增长
        if len(source_guids) > 1000:
            sorted_guids = sorted(
                source_guids.items(), key=lambda x: x[1], reverse=True
            )
            self._seen_guids[source_name] = dict(sorted_guids[:500])

        return new_items

    def _apply_keyword_filter(
        self,
        items: list[dict[str, Any]],
        keywords: list[str],
    ) -> list[dict[str, Any]]:
        """按关键词过滤条目。

        Args:
            items: 待过滤条目
            keywords: 关键词列表

        Returns:
            匹配关键词的条目
        """
        if not keywords:
            return []

        keywords_lower = [k.lower() for k in keywords if k]
        matched: list[dict[str, Any]] = []

        for item in items:
            title = (item.get("title", "") or "").lower()
            desc = (item.get("description", "") or "").lower()
            text = f"{title} {desc}"

            if any(kw in text for kw in keywords_lower):
                matched.append(item)

        return matched

    # ── 内部：推送 ────────────────────────────────────────────────────────

    async def _generate_push_text_with_retry(
        self,
        source_name: str,
        items: list[dict[str, Any]],
        mode: PushMode,
    ) -> str | None:
        """按配置重试生成 RSS 自然话术。

        Args:
            source_name: RSS 源名称
            items: RSS 条目列表
            mode: 推送模式

        Returns:
            生成文本；全部失败时返回 None
        """
        cfg = self._get_config().general
        retry_count = max(0, int(cfg.chatter_retry_count))
        retry_interval = max(1, int(cfg.chatter_retry_interval))
        total_attempts = retry_count + 1

        for attempt in range(1, total_attempts + 1):
            text = await self._push_chatter.generate_push_text(
                source_name,
                items,
                mode,
            )
            if text:
                return text

            if attempt < total_attempts:
                logger.warning(
                    f"RSS 话术生成失败，{retry_interval}s 后重试 "
                    f"({attempt}/{total_attempts})"
                )
                await asyncio.sleep(retry_interval)

        logger.warning("RSS 话术生成多次失败，回退到默认格式发布")
        return None

    async def _push_to_target(
        self,
        source_name: str,
        items: list[dict[str, Any]],
        mode: PushMode,
        stream_id: str,
    ) -> None:
        """推送条目到指定目标流。

        Args:
            source_name: 源名称
            items: 条目列表
            mode: 推送模式
            stream_id: 目标流 ID
        """
        mode_label = {
            PushMode.SCHEDULED_BATCH: "📡 定时推送",
            PushMode.REAL_TIME: "🔔 实时推送",
            PushMode.KEYWORD_INTEREST: "🎯 关键词推送",
        }.get(mode, "📡 RSS")

        if len(items) == 1:
            text = await self._generate_push_text_with_retry(
                source_name,
                items,
                mode,
            )
            if text is None:
                item = items[0]
                text = self._format_single_item(source_name, item, mode_label)
            await self._send_text_to_target(text, stream_id, source_name)
        else:
            text = await self._generate_push_text_with_retry(
                source_name,
                items,
                mode,
            )
            if text is None:
                header = (
                    f"{mode_label} | {source_name}\n"
                    f"共 {len(items)} 条更新\n"
                    f"{'-' * 20}"
                )
                if not await self._send_text_to_target(header, stream_id, source_name):
                    return

                for item in items:
                    item_text = self._format_item(item)
                    if not await self._send_text_to_target(
                        item_text,
                        stream_id,
                        source_name,
                    ):
                        return
                    await asyncio.sleep(0.5)
                return

            await self._send_text_to_target(text, stream_id, source_name)

    async def _send_text_to_target(
        self,
        text: str,
        stream_id: str,
        source_name: str,
    ) -> bool:
        """向推送目标发送文本并记录失败原因。

        Args:
            text: 消息文本
            stream_id: 目标流 ID
            source_name: RSS 源名称

        Returns:
            是否发送成功
        """
        success = await send_api.send_text(text, stream_id=stream_id)
        if not success:
            logger.error(
                f"RSS 推送发送失败: source={source_name}, stream_id={stream_id}。"
                "请检查聊天流平台是否已迁移到当前可用的适配器。"
            )
        return success

    def _format_single_item(
        self,
        source_name: str,
        item: dict[str, Any],
        mode_label: str,
    ) -> str:
        """格式化单条推送消息。

        Args:
            source_name: 源名称
            item: 条目数据
            mode_label: 模式标签

        Returns:
            格式化后的文本
        """
        title = item.get("title", "(无标题)")
        link = item.get("link", "")
        desc = item.get("description", "")
        published = item.get("published", "")

        lines = [f"{mode_label} | {source_name}"]
        lines.append(f"📰 {title}")
        if published:
            lines.append(f"🕐 {published}")
        if desc:
            lines.append(f"\n{desc}")
        if link:
            lines.append(f"\n🔗 {link}")

        return "\n".join(lines)

    def _format_item(self, item: dict[str, Any]) -> str:
        """格式化单条条目为文本。

        Args:
            item: 条目数据

        Returns:
            格式化后的文本
        """
        title = item.get("title", "(无标题)")
        link = item.get("link", "")
        desc = item.get("description", "")

        lines = [f"📰 {title}"]
        if desc:
            lines.append(f"{desc}")
        if link:
            lines.append(f"🔗 {link}")

        return "\n".join(lines)
