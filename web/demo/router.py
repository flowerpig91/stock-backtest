"""不需要登录、且不接触用户数据的体验模式只读 API。"""
from fastapi import APIRouter, HTTPException

from . import service
from .schemas import (
    DemoGrowthOut, DemoHomeOut, DemoNotificationOut, DemoNotificationsOut,
    DemoObservationDetailOut, DemoObservationsOut,
)

router = APIRouter(prefix="/demo", tags=["demo"])


@router.get("/home", response_model=DemoHomeOut, summary="获取体验首页")
def get_demo_home() -> dict:
    """返回固定版本的示例首页，不创建用户、不读取用户资产。"""
    return service.home()


@router.get("/observations", response_model=DemoObservationsOut,
            summary="获取体验市场观察")
def get_demo_observations() -> dict:
    """返回示例 ETF 观察列表，字段与正式 opportunities 保持一致。"""
    return service.observations()


@router.get("/observations/{code}", response_model=DemoObservationDetailOut,
            summary="获取体验 ETF 分析详情")
def get_demo_observation_detail(code: str) -> dict:
    """返回价格位置、净值与 QDII 溢价等示例结构化分析。"""
    result = service.observation_detail(code)
    if result is None:
        raise HTTPException(404, "体验标的不存在")
    return result


@router.get("/notifications", response_model=DemoNotificationsOut,
            summary="获取体验消息列表")
def get_demo_notifications() -> dict:
    """返回只读示例消息；已读状态由客户端本地维护。"""
    return service.notifications()


@router.get("/notifications/{message_id}", response_model=DemoNotificationOut,
            summary="获取体验消息详情")
def get_demo_notification_detail(message_id: int) -> dict:
    """返回结构化市场提醒，用于展示判断原因和下一观察条件。"""
    result = service.notification_detail(message_id)
    if result is None:
        raise HTTPException(404, "体验消息不存在")
    return result


@router.get("/growth", response_model=DemoGrowthOut, summary="获取体验成长记录")
def get_demo_growth() -> dict:
    """返回明确标记为示例的坚持天数、执行率和里程碑。"""
    return service.growth()
