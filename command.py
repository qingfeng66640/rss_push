"""RSS 推送命令组件 — 提供 /rss 系列命令。

子命令：
  list                          — 列出所有 RSS 源及状态
  add <name> <url>              — 添加 RSS 源
  remove <name>                 — 删除 RSS 源
  on <name>                     — 启用 RSS 源
  off <name>                    — 禁用 RSS 源
  mode <name> <mode>            — 设置推送模式
  keyword <name> <关键词>       — 设置关键词（逗号分隔）
  subscribe                     — 订阅当前聊天流的 RSS 推送
  unsubscribe                   — 取消当前聊天流的 RSS 推送
  push [name]                   — 手动触发推送
"""

from __future__ import annotations

from typing import cast

from src.app.plugin_system.api import send_api
from src.app.plugin_system.api.service_api import get_service
from src.app.plugin_system.api.log_api import get_logger
from src.app.plugin_system.base import BaseCommand, cmd_route

from .service import RssService

logger = get_logger("rss_push.command")

_HELP = """\
/rss 用法：
  /rss list                          — 列出所有 RSS 源及状态
  /rss add <name> <url>              — 添加 RSS 源
  /rss remove <name>                 — 删除 RSS 源
  /rss on <name>                     — 启用 RSS 源
  /rss off <name>                    — 禁用 RSS 源
  /rss mode <name> <mode>            — 设置推送模式
  /rss keyword <name> <关键词...>     — 设置关键词（空格分隔）
  /rss subscribe                     — 订阅当前聊天流的 RSS 推送
  /rss unsubscribe                   — 取消当前聊天流的 RSS 推送
  /rss push [name]                   — 手动触发推送
  /rss help                          — 显示帮助

推送模式:
  scheduled_batch   — 定时一起推送（默认）
  real_time         — 有更新时推送
  keyword_interest  — 按关键词判断兴趣"""


class RssCommand(BaseCommand):
    """RSS 源管理命令。"""

    command_name: str = "rss"
    command_description: str = "管理 RSS 订阅源：添加、删除、启用、设置推送模式"
    command_prefix: str = "/"

    async def _reply(self, text: str) -> tuple[bool, str]:
        """向当前聊天流发送命令回复。

        Args:
            text: 回复文本

        Returns:
            命令执行结果
        """
        success = await send_api.send_text(text, stream_id=self.stream_id)
        if not success:
            return False, "发送失败，请检查当前聊天流是否已迁移到可用的适配器平台"
        return True, "已发送"

    def _get_service(self) -> RssService | None:
        """获取 RssService 实例。

        Returns:
            RssService 实例，获取失败返回 None
        """
        svc = get_service("rss_push:service:rss_service")
        if svc is not None:
            return cast(RssService, svc)
        return None

    # ── @cmd_route() 空路径：显示帮助 ──────────────────────────────────────

    @cmd_route()
    async def handle_root(self) -> tuple[bool, str]:
        """显示 /rss 帮助。"""
        return await self._reply(_HELP)

    # ── list ────────────────────────────────────────────────────────────────

    @cmd_route("list")
    async def handle_list(self) -> tuple[bool, str]:
        """列出所有 RSS 源及状态。"""
        svc = self._get_service()
        if svc is None:
            return False, "RSS 服务不可用"

        await svc.initialize()
        statuses = await svc.get_source_status()

        if not statuses:
            return await self._reply("暂无 RSS 源。使用 /rss add <name> <url> 添加。")

        lines = ["📡 RSS 源列表", "=" * 30]

        for s in statuses:
            status_icon = "✅" if s["enabled"] else "⏸️"
            last_check = s["last_check_str"]
            error_hint = f" ⚠️ {s['last_error']}" if s.get("last_error") else ""
            lines.append(
                f"\n{status_icon} {s['name']}"
                f"\n  模式: {s['push_mode_label']} | 间隔: {s['check_interval']}s"
                f"\n  代理: {'已配置' if s.get('proxy') else '直连'}"
                f"\n  检查: {last_check}{error_hint}"
            )

        return await self._reply("\n".join(lines))

    # ── add ─────────────────────────────────────────────────────────────────

    @cmd_route("add")
    async def handle_add(self, name: str, url: str) -> tuple[bool, str]:
        """添加 RSS 源。

        Args:
            name: 源名称
            url: 订阅地址
        """
        svc = self._get_service()
        if svc is None:
            return False, "RSS 服务不可用"

        return await svc.add_source(name, url)

    # ── remove ──────────────────────────────────────────────────────────────

    @cmd_route("remove")
    async def handle_remove(self, name: str) -> tuple[bool, str]:
        """删除 RSS 源。

        Args:
            name: 源名称
        """
        svc = self._get_service()
        if svc is None:
            return False, "RSS 服务不可用"

        return await svc.remove_source(name)

    # ── on / off ────────────────────────────────────────────────────────────

    @cmd_route("on")
    async def handle_on(self, name: str) -> tuple[bool, str]:
        """启用 RSS 源。

        Args:
            name: 源名称
        """
        svc = self._get_service()
        if svc is None:
            return False, "RSS 服务不可用"

        return await svc.set_source_enabled(name, True)

    @cmd_route("off")
    async def handle_off(self, name: str) -> tuple[bool, str]:
        """禁用 RSS 源。

        Args:
            name: 源名称
        """
        svc = self._get_service()
        if svc is None:
            return False, "RSS 服务不可用"

        return await svc.set_source_enabled(name, False)

    # ── mode ────────────────────────────────────────────────────────────────

    @cmd_route("mode")
    async def handle_mode(self, name: str, mode: str) -> tuple[bool, str]:
        """设置推送模式。

        Args:
            name: 源名称
            mode: 推送模式字符串
        """
        svc = self._get_service()
        if svc is None:
            return False, "RSS 服务不可用"

        return await svc.set_source_mode(name, mode)

    # ── keyword ────────────────────────────────────────────────────────────

    @cmd_route("keyword")
    async def handle_keyword(self, name: str, keywords: str) -> tuple[bool, str]:
        """设置关键词（逗号分隔）。

        Args:
            name: 源名称
            keywords: 逗号分隔的关键词
        """
        svc = self._get_service()
        if svc is None:
            return False, "RSS 服务不可用"

        kw_list = [k.strip() for k in keywords.split(",") if k.strip()]
        if not kw_list:
            return False, "关键词列表不能为空"

        return await svc.set_source_keywords(name, kw_list)

    # ── subscribe / unsubscribe ────────────────────────────────────────────

    @cmd_route("subscribe")
    async def handle_subscribe(self) -> tuple[bool, str]:
        """订阅当前聊天流的 RSS 推送。"""
        svc = self._get_service()
        if svc is None:
            return False, "RSS 服务不可用"

        return await svc.add_push_target(self.stream_id)

    @cmd_route("unsubscribe")
    async def handle_unsubscribe(self) -> tuple[bool, str]:
        """取消当前聊天流的 RSS 推送。"""
        svc = self._get_service()
        if svc is None:
            return False, "RSS 服务不可用"

        return await svc.remove_push_target(self.stream_id)

    # ── push ────────────────────────────────────────────────────────────────

    @cmd_route("push")
    async def handle_push(self, name: str | None = None) -> tuple[bool, str]:
        """手动触发推送。

        Args:
            name: 可选的源名称，不指定则推送所有源
        """
        svc = self._get_service()
        if svc is None:
            return False, "RSS 服务不可用"

        if name:
            sources = await svc.get_sources()
            source = next(
                (s for s in sources if s.get("name") == name), None
            )
            if source is None:
                return False, f"源 [{name}] 不存在"

            items = await svc.check_source(source)
            if items:
                await svc.push_source_items(name, items)
                return True, f"源 [{name}] 已推送 {len(items)} 条新条目"
            return True, f"源 [{name}] 无新条目"
        else:
            results = await svc.check_all_sources()
            total = sum(len(v) for v in results.values())
            if total > 0:
                for source_name, items in results.items():
                    await svc.push_source_items(source_name, items)
                return (
                    True,
                    f"共推送 {len(results)} 个源的 {total} 条新条目",
                )
            return True, "所有源均无新条目"

    # ── help ────────────────────────────────────────────────────────────────

    @cmd_route("help")
    async def handle_help(self) -> tuple[bool, str]:
        """显示帮助。"""
        return await self._reply(_HELP)
