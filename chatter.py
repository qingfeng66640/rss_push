"""RSS 推送话术生成器。

将 RSS 条目整理成符合机器人当前人设的自然推送文本。
该类不注册为全局 BaseChatter，避免抢占默认聊天器；它只服务于 RSS 推送场景。
"""

from __future__ import annotations

from typing import Any

from src.app.plugin_system.api import llm_api
from src.core.config import get_core_config
from src.kernel.llm import LLMPayload, ROLE, Text
from src.kernel.logger import get_logger

from .config import PushMode

logger = get_logger("rss_push.chatter")

_MODEL_TASK_NAME = "actor"


class RssPushChatter:
    """RSS 推送话术生成器。

    负责把结构化 RSS 条目改写成自然、有角色感、适合直接发送到聊天流的文本。
    """

    def _build_personality_text(self) -> str:
        """从核心配置中提取人设摘要。

        Returns:
            人设摘要文本，读取失败时返回通用描述
        """
        try:
            personality = get_core_config().personality
        except Exception as e:
            logger.debug(f"读取核心人设失败，使用通用话术: {e}")
            return "你是 Neo-MoFox 中的虚拟生命体，说话自然、简洁、有温度。"

        nickname = getattr(personality, "nickname", "") or "机器人"
        alias_names = getattr(personality, "alias_names", []) or []
        personality_core = getattr(personality, "personality_core", "") or ""
        personality_side = getattr(personality, "personality_side", "") or ""
        identity = getattr(personality, "identity", "") or ""
        reply_style = getattr(personality, "reply_style", "") or ""

        alias_text = "、".join(str(name) for name in alias_names if str(name).strip())
        return (
            f"你的名字是 {nickname}。"
            f"你的别名是：{alias_text or '无'}。\n"
            f"你的性格核心：{personality_core}\n"
            f"你的性格侧面：{personality_side}\n"
            f"你的身份：{identity}\n"
            f"你的表达风格：{reply_style}"
        )

    @staticmethod
    def _mode_label(mode: PushMode) -> str:
        """获取推送模式中文名称。

        Args:
            mode: 推送模式

        Returns:
            中文模式名称
        """
        return {
            PushMode.SCHEDULED_BATCH: "定时汇总推送",
            PushMode.REAL_TIME: "实时更新推送",
            PushMode.KEYWORD_INTEREST: "关键词兴趣推送",
        }.get(mode, "RSS 推送")

    @staticmethod
    def _format_items_for_prompt(items: list[dict[str, Any]]) -> str:
        """将 RSS 条目格式化为提示词输入。

        Args:
            items: RSS 条目列表

        Returns:
            条目文本
        """
        lines: list[str] = []
        for index, item in enumerate(items, start=1):
            title = item.get("title", "(无标题)")
            link = item.get("link", "")
            description = item.get("description", "")
            published = item.get("published", "")

            lines.append(f"{index}. 标题：{title}")
            if published:
                lines.append(f"   时间：{published}")
            if description:
                lines.append(f"   摘要：{description}")
            if link:
                lines.append(f"   链接：{link}")
        return "\n".join(lines)

    def _build_system_prompt(self) -> str:
        """构建系统提示词。

        Returns:
            系统提示词
        """
        return (
            "你是 Neo-MoFox 的 RSS 推送话术生成器。\n"
            "你的任务不是闲聊，而是把 RSS 更新整理成一段适合直接发到聊天里的自然消息。\n"
            "必须遵守：\n"
            "1. 使用中文。\n"
            "2. 保留每条 RSS 的标题和链接，不得编造原文没有的信息。\n"
            "3. 表达要符合给定人设，但不要过度表演，不要像营销号。\n"
            "4. 群聊场景要克制，不要显得特别打扰。\n"
            "5. 不要使用 Markdown 表格，不要输出解释过程。\n"
            "6. 没有必要时不要使用 emoji；如使用，最多 1 个。\n"
        )

    def _build_user_prompt(
        self,
        source_name: str,
        items: list[dict[str, Any]],
        mode: PushMode,
    ) -> str:
        """构建用户提示词。

        Args:
            source_name: RSS 源名称
            items: RSS 条目列表
            mode: 推送模式

        Returns:
            用户提示词
        """
        return (
            f"当前人设：\n{self._build_personality_text()}\n\n"
            f"RSS 源：{source_name}\n"
            f"推送模式：{self._mode_label(mode)}\n"
            f"条目数量：{len(items)}\n\n"
            "请把下面的 RSS 更新改写成一段自然的推送消息。\n"
            "要求：\n"
            "- 开头要像你自然发现了这些更新后提醒大家，而不是机械播报。\n"
            "- 多条内容可以简短分条。\n"
            "- 每条都必须保留链接。\n"
            "- 输出内容可直接发送给用户。\n\n"
            f"RSS 条目：\n{self._format_items_for_prompt(items)}"
        )

    @staticmethod
    def _get_model_set() -> object | None:
        """获取 actor 模型任务配置。

        RSS 推送需要符合人设的自然表达，固定使用 model.toml 中的
        model_tasks.actor；不再切换到其他小模型。

        Returns:
            模型集合；actor 不可用时返回 None
        """
        try:
            return llm_api.get_model_set_by_task(_MODEL_TASK_NAME)
        except Exception as e:
            logger.warning(f"模型任务 {_MODEL_TASK_NAME} 不可用，无法生成 RSS 自然话术: {e}")
            return None

    async def generate_push_text(
        self,
        source_name: str,
        items: list[dict[str, Any]],
        mode: PushMode,
    ) -> str | None:
        """生成自然推送文本。

        Args:
            source_name: RSS 源名称
            items: RSS 条目列表
            mode: 推送模式

        Returns:
            生成文本；生成失败时返回 None
        """
        if not items:
            return None

        try:
            model_set = self._get_model_set()
            if model_set is None:
                return None

            logger.info(f"使用模型任务 {_MODEL_TASK_NAME} 生成 RSS 自然话术")
            request = llm_api.create_llm_request(
                model_set,
                request_name="rss_push_chatter",
            )
            request.add_payload(
                LLMPayload(ROLE.SYSTEM, Text(self._build_system_prompt()))
            )
            request.add_payload(
                LLMPayload(
                    ROLE.USER,
                    Text(self._build_user_prompt(source_name, items, mode)),
                )
            )
            response = await request.send(stream=False)
            text = (response.message or "").strip()
            if not text:
                return None
            return text
        except Exception as e:
            logger.warning(f"RSS 话术生成失败: {e}")
            return None
