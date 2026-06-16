"""RSS 推送插件 — 多源 RSS 订阅监控与智能推送。

提供三种推送模式：
- 定时一起推送 (scheduled_batch)
- 有更新时推送 (real_time)
- 按关键词判断兴趣 (keyword_interest)

支持通过命令动态管理 RSS 源和推送目标。
"""

from __future__ import annotations

import asyncio
from typing import cast

from src.app.plugin_system.base import BasePlugin, register_plugin
from src.kernel.concurrency import get_task_manager
from src.kernel.logger import get_logger

from .command import RssCommand
from .config import RssPluginConfig
from .service import RssService

logger = get_logger("rss_push.plugin")


@register_plugin
class RssPlugin(BasePlugin):
    """RSS 推送插件。

    提供多源 RSS 订阅监控，支持定时批量推送、实时推送和关键词过滤推送。
    通过 /rss 命令管理源和推送目标。
    """

    plugin_name: str = "rss_push"
    plugin_description: str = "RSS 订阅推送，多源管理、定时/实时/关键词三种推送模式"
    plugin_version: str = "1.1.0"

    configs: list[type] = [RssPluginConfig]
    dependent_components: list[str] = []

    def __init__(self, config: RssPluginConfig | None = None) -> None:
        """初始化 RssPlugin。

        Args:
            config: 插件配置实例
        """
        super().__init__(config)
        self._schedule_id: str | None = None
        self._register_task_id: str | None = None

    def get_components(self) -> list[type]:
        """返回插件组件类。

        Returns:
            组件类列表
        """
        if not self._is_enabled():
            return []
        return [
            RssService,
            RssCommand,
        ]

    def _is_enabled(self) -> bool:
        """检查插件是否启用。

        Returns:
            是否启用
        """
        cfg = self.config
        if isinstance(cfg, RssPluginConfig):
            return cfg.general.enabled
        return True

    async def on_plugin_loaded(self) -> None:
        """插件加载完成后的初始化。

        初始化 RSS 服务并注册定时检查任务。
        """
        if not self._is_enabled():
            logger.info("RSS 插件已被配置为禁用，跳过初始化和定时任务注册")
            return

        # 初始化服务状态
        from src.app.plugin_system.api.service_api import get_service

        svc = get_service("rss_push:service:rss_service")
        if svc is not None:
            rss_svc = cast(RssService, svc)
            await rss_svc.initialize()
            logger.info("RSS 服务状态已初始化")

        # 注册定时任务
        tm = get_task_manager()
        task = tm.create_task(
            self._register_schedule_when_ready(),
            name="rss_push_register_schedule",
            daemon=True,
        )
        self._register_task_id = task.task_id

    async def on_plugin_unloaded(self) -> None:
        """插件卸载时的清理。

        移除定时任务。
        """
        from src.kernel.scheduler import get_unified_scheduler

        if self._schedule_id:
            try:
                await get_unified_scheduler().remove_schedule(self._schedule_id)
            except Exception:
                pass
            self._schedule_id = None

        if self._register_task_id:
            try:
                get_task_manager().cancel_task(self._register_task_id)
            except Exception:
                pass
            self._register_task_id = None

        logger.info("RSS 插件已卸载")

    async def _register_schedule_when_ready(self) -> None:
        """等待调度器就绪后注册定时检查任务。"""
        from src.kernel.scheduler import TriggerType, get_unified_scheduler

        scheduler = get_unified_scheduler()
        cfg = (
            self.config
            if isinstance(self.config, RssPluginConfig)
            else RssPluginConfig()
        )
        interval = int(cfg.general.default_check_interval)

        for _attempt in range(600):
            try:
                sid = await scheduler.create_schedule(
                    callback=self._tick_job,
                    trigger_type=TriggerType.TIME,
                    trigger_config={"interval_seconds": interval},
                    is_recurring=True,
                    task_name="rss_push_tick",
                    force_overwrite=True,
                )
                self._schedule_id = sid
                logger.info(f"RSS 定时检查已注册 (间隔: {interval}s): {sid}")
                return
            except RuntimeError:
                await asyncio.sleep(0.5)
            except Exception as e:
                logger.warning(f"注册 RSS 定时任务失败: {e}")
                await asyncio.sleep(2.0)

        logger.warning("等待 scheduler 就绪超时，RSS 定时检查未注册")

    async def _tick_job(self) -> None:
        """定时检查所有 RSS 源并推送新条目。"""
        from src.app.plugin_system.api.service_api import get_service

        svc = get_service("rss_push:service:rss_service")
        if svc is None:
            return

        rss_svc = cast(RssService, svc)

        try:
            # 必须初始化，否则 _seen_guids 为空 → 每次 tick 全部视为"新"条目 → 重复推送
            await rss_svc.initialize()

            results = await rss_svc.check_all_sources()

            if not results:
                logger.info("所有源均无新条目，跳过推送")
                return

            for source_name, items in results.items():
                await rss_svc.push_source_items(source_name, items)

        except Exception as e:
            logger.error(f"RSS 定时检查失败: {e}")
