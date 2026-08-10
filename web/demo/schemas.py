"""Demo API 的中文 OpenAPI 响应说明。"""
from __future__ import annotations

from typing import Any

from pydantic import BaseModel, ConfigDict, Field


class DemoEnvelope(BaseModel):
    """体验快照公共元数据；业务字段与正式 API 保持一致。"""

    model_config = ConfigDict(extra="allow")
    demo: bool = Field(default=True, description="是否为体验数据，固定为 true")
    data_version: str = Field(description="体验快照版本")
    generated_at: str = Field(description="体验快照生成时间")


class DemoHomeOut(DemoEnvelope):
    """体验首页，dashboard 字段结构与正式首页一致。"""

    dashboard: dict[str, Any] = Field(description="与正式 dashboard 同构的首页数据")
    opportunities: dict[str, Any] = Field(description="与正式 opportunities 同构的市场机会")
    latest_notification: dict[str, Any] | None = Field(
        default=None, description="最近一条示例消息")


class DemoObservationsOut(DemoEnvelope):
    """体验市场观察列表。"""

    as_of: str = Field(description="数据日期")
    summary: dict[str, Any] = Field(description="机会状态汇总")
    items: list[dict[str, Any]] = Field(description="ETF 观察项目")


class DemoObservationDetailOut(DemoEnvelope):
    """体验 ETF 市场观察详情。"""

    instrument: dict[str, Any] = Field(description="ETF 公共基础信息")
    opportunity: dict[str, Any] = Field(description="当前规则状态")
    detail: dict[str, Any] = Field(description="与正式观察详情同构的结构化分析")


class DemoNotificationsOut(DemoEnvelope):
    """体验消息列表。"""

    items: list[dict[str, Any]] = Field(description="与正式消息同构的示例消息")
    unread_count: int = Field(description="设备首次查看时的示例未读数")
    next_cursor: int | None = Field(default=None, description="下一页游标")


class DemoNotificationOut(DemoEnvelope):
    """体验消息详情；额外 Demo 元数据不影响正式消息模型解码。"""

    id: int = Field(description="Demo 命名空间内的消息 ID")
    category: str = Field(description="消息分类")
    scene: str = Field(description="消息场景")
    message_type: str = Field(description="消息类型")
    severity: str = Field(description="重要程度")
    title: str = Field(description="消息标题")
    content: str = Field(description="完整消息文本")
    occurred_at: str = Field(description="消息发生时间")
    created_at: str = Field(description="消息创建时间")


class DemoGrowthOut(DemoEnvelope):
    """体验成长数据，内部结构与三个正式数据源一致。"""

    discipline: dict[str, Any] = Field(description="与正式 discipline 同构的示例纪律数据")
    dashboard: dict[str, Any] = Field(description="与正式 dashboard 同构的成长摘要")
    asset_analytics: dict[str, Any] | None = Field(
        default=None, description="示例资产分析；第一阶段不展示虚构收益")
