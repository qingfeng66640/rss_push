"""RSS 推送插件配置。

提供 RSS 源管理、推送模式、推送目标等配置。
配置文件路径：config/plugins/rss_push/rss_push_config.toml

RSS 源和推送目标直接定义在 TOML 配置文件中，支持手动编辑和运行时命令管理。
"""

from __future__ import annotations

from enum import Enum
from typing import ClassVar

from src.app.plugin_system.base import BaseConfig, Field, SectionBase, config_section


class PushMode(str, Enum):
    """RSS 推送模式。"""

    SCHEDULED_BATCH = "scheduled_batch"
    """定时一起推送：按固定间隔批量汇总推送所有新条目。"""

    REAL_TIME = "real_time"
    """有更新时推送：每次检查发现新条目立即推送。"""

    KEYWORD_INTEREST = "keyword_interest"
    """按关键词判断兴趣：只推送标题或描述匹配关键词的条目。"""


# =============================================================================
# 子配置节（供 RssPluginConfig 引用）
# =============================================================================


class RssSourceSection(SectionBase):
    """RSS 订阅源。

    每个源需要指定名称和订阅地址，可选配置推送模式、检查间隔和关键词。
    - name: 唯一标识，用于命令管理和状态查询
    - url: RSS/Atom 订阅链接（必须以 http:// 或 https:// 开头）
    - proxy: 该源单独使用的代理地址，留空则直连
    - enabled: 是否启用该源，禁用后不会检查更新
    - push_mode: 覆盖全局推送模式，留空则使用 [general] 中的 default_push_mode
    - check_interval: 覆盖全局检查间隔（秒），留空则使用 [general] 中的 default_check_interval
    - keywords: 关键词过滤列表，仅在 push_mode = "keyword_interest" 时生效
    """

    name: str = Field(
        default="",
        description="RSS 源名称，唯一标识，用于命令管理和状态显示",
        label="名称",
        placeholder="源名称",
    )
    url: str = Field(
        default="",
        description="RSS 订阅地址，必须以 http:// 或 https:// 开头",
        label="URL",
        input_type="text",
        placeholder="https://example.com/feed.xml",
    )
    proxy: str | None = Field(
        default=None,
        description=(
            "该 RSS 源单独使用的代理地址。留空表示直连。\n"
            "支持 HTTP/HTTPS 代理地址；未写协议头时会按 HTTP 代理处理。\n"
            "例如：\n"
            '  - "http://127.0.0.1:7890"\n'
            '  - "127.0.0.1:7890"\n'
            '  - "http://user:pass@127.0.0.1:7890"'
        ),
        label="代理",
        input_type="text",
        placeholder="http://127.0.0.1:7890",
    )
    enabled: bool = Field(
        default=True,
        description="是否启用该源。设为 false 将暂停检查更新，无需删除",
        label="启用",
        input_type="switch",
    )
    push_mode: str | None = Field(
        default=None,
        description=(
            '推送模式，覆盖 [general] 中的 default_push_mode。可选值：\n'
            '  - scheduled_batch:  定时一起推送——按检查间隔汇总所有新条目，一次性推送\n'
            '  - real_time:        有更新时推送——每次检查发现新条目立即推送\n'
            '  - keyword_interest: 按关键词判断兴趣—只推送标题/描述含有关键词的条目\n'
            '留空（""）或不填则使用 [general] 中的 default_push_mode'
        ),
        label="推送模式（覆盖）",
        input_type="select",
        choices=[
            ("", "使用全局默认"),
            ("scheduled_batch", "定时一起推送"),
            ("real_time", "有更新时推送"),
            ("keyword_interest", "按关键词判断兴趣"),
        ],
    )
    check_interval: int = Field(
        default=300,
        description=(
            "检查间隔（秒），覆盖 [general] 中的 default_check_interval。\n"
            "最小 60 秒。值越小检查越频繁，值越大消息越集中。"
        ),
        label="检查间隔（秒）",
        input_type="number",
        ge=60,
    )
    keywords: list[str] = Field(
        default_factory=list,
        description=(
            "关键词列表。仅当 push_mode = \"keyword_interest\" 时生效。\n"
            "条目标题或描述中包含任一关键词（不区分大小写）时才会推送。\n"
            "留空表示不按关键词过滤。"
        ),
        label="关键词",
        input_type="list",
        item_type="str",
    )


class PushTargetSection(SectionBase):
    """推送目标。

    指定 RSS 条目要发送到哪个聊天流（群聊/私聊）。
    - stream_id: 聊天流的唯一 ID，如 "qq_group_123456"、"qq_user_789"
    - enabled: 是否启用该推送目标

    提示：你可以在聊天中发送 /rss subscribe 让机器人自动将当前聊天加入此列表。
    """

    stream_id: str = Field(
        default="",
        description=(
            "推送目标的聊天流 ID。\n"
            "可通过 /rss subscribe 在当前聊天中自动添加。"
        ),
        label="Stream ID",
        placeholder="qq_group_123456",
    )
    enabled: bool = Field(
        default=True,
        description="是否启用该推送目标。设为 false 则暂停向此目标推送",
        label="启用",
        input_type="switch",
    )


# =============================================================================
# 插件主配置
# =============================================================================


class RssPluginConfig(BaseConfig):
    """RSS 推送插件配置。

    ═══════════════════════════════════════════════════════
    快速开始：
    1. 在 [[sources]] 中添加 RSS 订阅源（名称 + URL）
    2. 在 [[push_targets]] 中添加推送目标（stream_id）
    3. 调整 [general] 中的默认推送模式
    4. 重启插件或直接使用 /rss 命令管理

    推送模式说明：
    ───────────────────────────────────
    scheduled_batch  定时一起推送
      → 按固定时间间隔检查所有源，有新条目时汇总批量推送
      → 适合：资讯汇总、日报类场景，避免频繁打扰

    real_time        有更新时推送
      → 每次检查发现新条目就立即推送
      → 适合：需要及时获知的场景（如版本发布、安全公告）

    keyword_interest  按关键词判断兴趣
      → 只推送标题或描述中有关键词的条目，需在源中配置 keywords
      → 适合：只关注特定话题（如只推送含"AI"的科技新闻）
    ═══════════════════════════════════════════════════════
    """

    config_name: ClassVar[str] = "rss_push_config"
    config_description: ClassVar[str] = "RSS 推送插件配置"

    @config_section("general", description="全局设置")
    class GeneralSection(SectionBase):
        """全局配置。

        这里的设置会作为所有 RSS 源的默认值。
        如果某个源在 [[sources]] 中设置了同名字段，会覆盖全局值。
        """

        enabled: bool = Field(
            default=True,
            description=(
                "插件启用开关。\n"
                "设为 false 后插件不会注册任何组件，\n"
                "定时检查任务也不会启动，相当于完全停用插件。\n"
                "修改后需要重启机器人或重新加载插件才能生效。"
            ),
            label="启用插件",
            input_type="switch",
        )

        default_push_mode: PushMode = Field(
            default=PushMode.SCHEDULED_BATCH,
            description=(
                "默认推送模式。所有 RSS 源默认使用此模式，除非在源中单独覆盖。\n"
                "\n"
                "scheduled_batch  — 定时一起推送（推荐）\n"
                "  按检查间隔汇总所有新条目，到时间一次性推送给用户。\n"
                "  优点：减少打扰，消息集中，适合大多数场景。\n"
                "\n"
                "real_time  — 有更新时推送\n"
                "  每次检查发现新条目就立即推送。\n"
                "  优点：实时性高，但消息可能较零散。\n"
                "\n"
                "keyword_interest  — 按关键词判断兴趣\n"
                "  只推送标题或描述中有关键词的条目。\n"
                "  注意：需要在源的 keywords 字段配置感兴趣的关键词。"
            ),
            label="默认推送模式",
            input_type="select",
            choices=[
                ("scheduled_batch", "定时一起推送（推荐）"),
                ("real_time", "有更新时推送"),
                ("keyword_interest", "按关键词判断兴趣"),
            ],
        )
        default_check_interval: int = Field(
            default=300,
            description=(
                "全局默认检查间隔（秒），所有 RSS 源默认使用此值。\n"
                "最小 60 秒。值越小检查越频繁，值越大消息越集中。\n"
                "各源可在自身的 check_interval 字段单独覆盖此值。"
            ),
            label="检查间隔（秒）",
            input_type="number",
            ge=60,
        )
        max_items_per_push: int = Field(
            default=5,
            description=(
                "每次推送每个源最多包含的条目数。\n"
                "当有大量新条目时，只推送最新的 N 条，防止刷屏。\n"
                "范围 1~20，建议保持默认的 5 条。"
            ),
            label="每源最大推送条数",
            input_type="number",
            ge=1,
            le=20,
        )
        fetch_retry_count: int = Field(
            default=2,
            description=(
                "RSS 源抓取失败后的重试次数。\n"
                "用于处理临时网络波动、代理偶发失败、目标站短暂不可用等情况。\n"
                "设置为 0 表示不重试。"
            ),
            label="RSS 抓取重试次数",
            input_type="number",
            ge=0,
            le=10,
        )
        fetch_retry_interval: int = Field(
            default=5,
            description=(
                "RSS 源抓取失败后的重试等待时间（秒）。\n"
                "每次 HTTP 状态异常、超时或网络异常后，会等待该时间再重试。"
            ),
            label="RSS 抓取重试间隔（秒）",
            input_type="number",
            ge=1,
        )
        chatter_retry_count: int = Field(
            default=2,
            description=(
                "RSS 自然话术生成失败后的重试次数。\n"
                "自然话术用于把 RSS 条目整理成更适合聊天场景的中文推送内容。\n"
                "设置为 0 表示不重试，直接回退到默认格式。"
            ),
            label="话术生成重试次数",
            input_type="number",
            ge=0,
            le=10,
        )
        chatter_retry_interval: int = Field(
            default=10,
            description=(
                "RSS 自然话术生成失败后的重试等待时间（秒）。\n"
                "每次失败后会等待该时间再重试，重试仍失败才使用默认格式发布。"
            ),
            label="话术重试间隔（秒）",
            input_type="number",
            ge=1,
        )

    general: GeneralSection = Field(default_factory=GeneralSection)
    sources: list[RssSourceSection] = Field(
        default_factory=list,
        description="RSS 源列表。在此添加你关注的 RSS 订阅源",
    )
    push_targets: list[PushTargetSection] = Field(
        default_factory=list,
        description="推送目标列表。在此添加接收 RSS 推送的聊天流",
    )
