"""数据模型。

降级后系统是「手动指派台 + Worker fleet」，不再有自动调度，故无 Task/调度状态机。
两类对象：
1. 号池活对象（Account/Buyer）+ Worker 静态配置（WorkerConfig）——进程内。
2. 跨进程契约（Job/AttemptResult/ControlSignal）——纯数据、可 JSON 序列化，
   是「API 节点 ↔ Worker 节点」之间的唯一通信单位（经 bus 派发/回流）。
"""
from __future__ import annotations
from dataclasses import dataclass, field, asdict
from typing import Optional
import time

from pydantic import BaseModel, Field


# ── 购票人 ──

@dataclass
class Buyer:
    id: int
    name: str
    tel: str = ""
    personal_id: str = ""
    id_type: int = 0              # 0=身份证, 1=护照, ...
    uid: int | str = ""           # 购票人绑定的账号 UID（BHYG 会校验）

    def to_dict(self) -> dict:
        return asdict(self)

    @classmethod
    def from_dict(cls, d: dict) -> "Buyer":
        return cls(
            id=d["id"], name=d.get("name", ""), tel=d.get("tel", ""),
            personal_id=d.get("personal_id", ""), id_type=d.get("id_type", 0),
            uid=d.get("uid", ""),
        )


# ── 账号（号池） ──

@dataclass
class Account:
    account_id: str
    program: str                  # Driver 名称（注册时的 program 值）
    uid: int
    username: str
    cookie: dict                  # 平台凭证（由 Converter 解释，格式因平台而异）
    phone: str = ""               # 平台登录账号绑定手机号（可能为脱敏格式）
    phone_status: str = "unknown" # unknown / pending / available / unbound / unavailable
    buyers: list = field(default_factory=list)  # list[Buyer]
    proxy: str = ""               # 代理地址
    status: str = "idle"          # 静态字段（号池无运行态）
    # 平台扩展字段（可选，由平台 API 扩展写入）
    vip_status: int = 0           # 0=无效 1=有效
    vip_type: int = 0             # 平台特定的会员类型
    vip_label: str = ""           # 平台接口返回的会员名称
    vip_due_date: int = 0         # 到期时间（毫秒时间戳）
    level: int = 0                # B 站当前等级（0-6）
    level_info: dict = field(default_factory=dict)  # B 站等级完整信息
    profile_known: bool = True    # B 站账号资料是否成功读取
    cookie_status: str = "unknown"  # unknown / valid / invalid / missing
    cookie_error: str = ""
    cookie_checked_at: float = 0.0
    buyers_checked_at: float = 0.0    # 最近一次读取购票人的时间
    last_login_at: float = 0.0      # 用户端最近一次完成 B 站登录的时间
    owner_admin_id: int = 0       # 客户归属；0 仅用于迁移前的历史数据
    activity_project_id: int = 0  # 管理端手动活动归类；0 表示继续按申请记录自动归类

    def snapshot(self) -> dict:
        """跨进程传输用的账号快照（含 cookie，Worker 端 Converter 需要）。"""
        return {
            "account_id": self.account_id,
            "program": self.program,
            "uid": self.uid,
            "username": self.username,
            "cookie": self.cookie,
            "proxy": self.proxy,
            "owner_admin_id": self.owner_admin_id,
        }


# ══════════════════════════════════════════════════════════════════
#  跨进程契约（纯数据，可 JSON 序列化）—— API 节点 ↔ Worker 节点
# ══════════════════════════════════════════════════════════════════

class Job(BaseModel):
    """一次「在某 Worker 上、用某账号、对某批 buyer 发起一次抢票」的可序列化指令。

    这是用户手动指派给某个 Worker 的唯一单位，完全自包含（号-worker 多对多自由指派，
    系统不维护任何全局状态）。`deadline` 透传给黑盒 bot，由 bot 自己 NTP 倒计时卡点。
    pydantic 模型：远端反序列化时校验字段+类型+版本，缺字段/类型错显式报错而非静默。
    """
    schema_version: int = 2
    job_id: str
    task_id: str = ""             # 活动标签/关联键（人类可读，前端显示"worker 在抢什么"）
    program: str                  # Driver 名称（注册时的 program 值）
    worker_id: str
    project_id: int
    screen_id: int
    sku_id: int
    project_name: str = ""        # 平台返回的标准活动名称；task_id 仅保留用户任务标签语义
    screen_name: str = ""         # 场次文案（如 "2026-07-01 19:30"），前端「当前」显示用
    sku_desc: str = ""            # 票档文案（如 "VIP内场 ¥880"），前端「当前」显示用
    count: int
    pay_money: int
    unit_price: int = 0           # 单张票价格；0 表示由 Driver 按总价/数量推导
    deadline: float               # 开售时间戳（精确时序由黑盒 bot 自己做）
    account: dict                 # Account.snapshot()
    buyers: list                  # list[buyer dict]
    action: str = "rush"          # rush=持续抢票，single_order=测试单次下单
    id_bind: int = 1              # 0=无需实名，仅联系人；1/2=实名购买人
    contact_name: str = ""        # id_bind=0 或畅繁实名票的联系人姓名
    contact_tel: str = ""         # id_bind=0 或畅繁实名票的联系人手机号（必须完整）
    prefill_phone: str = ""       # BHYG 预填账号绑定手机号
    push_config: dict = Field(default_factory=lambda: {"push_actions": []})
    retry_interval: float = 0.3   # 透传给 bot 的下单重试间隔
    check_interval: float = 3.0   # 透传给 bot 的检查间隔
    enable_check_stock: bool = False  # 蹲票模式：True=先查库存再下单（等退票/补票）
    after_sale_begin_delay: float = 0.0
    stock_check_available_delay: float = 0.0
    delta: float = 0.05
    debug: bool = True
    hot_project: bool = False     # Biliticket 热门项目 token 路径
    buyer_info: str = ""          # B 站项目返回的实名说明，Biliticket prepare 需要
    x_risk_header: str = ""       # 可选；为空时由 Biliticket 在 Worker 上生成
    advanced_mode: bool = False   # Biliticket 高级下单主机轮换，默认关闭
    attempt_no: int = 0           # DryRun/Scripted 故障注入用
    created_at: float = Field(default_factory=time.time)

    def to_dict(self) -> dict:
        return self.model_dump()

    @classmethod
    def from_dict(cls, d: dict) -> "Job":
        return cls.model_validate(d)

    @property
    def buyer_ids(self) -> list:
        return [b["id"] for b in self.buyers]

    @classmethod
    def build(cls, *, job_id: str, worker_id: str, program: str, project_id: int,
              screen_id: int, sku_id: int, count: int, pay_money: int, deadline: float,
              account, buyers: list, task_id: str = "",
              project_name: str = "",
              unit_price: int = 0,
              screen_name: str = "", sku_desc: str = "",
              action: str = "rush", id_bind: int = 1,
              contact_name: str = "", contact_tel: str = "",
              prefill_phone: str = "", push_config: dict | None = None,
              retry_interval: float = 0.3, check_interval: float = 3.0,
              enable_check_stock: bool = False,
              after_sale_begin_delay: float = 0.0,
              stock_check_available_delay: float = 0.0,
              delta: float = 0.05,
              debug: bool = True,
              hot_project: bool = False,
              buyer_info: str = "",
              x_risk_header: str = "",
              advanced_mode: bool = False,
              attempt_no: int = 0) -> "Job":
        """从原语构造 Job。account 可为 dict（已 snapshot）或 Account 对象；buyers 同理。"""
        return cls(
            job_id=job_id, task_id=task_id, program=program, worker_id=worker_id,
            project_id=project_id, screen_id=screen_id, sku_id=sku_id,
            project_name=project_name, screen_name=screen_name, sku_desc=sku_desc,
            count=count, pay_money=pay_money, unit_price=unit_price, deadline=deadline,
            account=account if isinstance(account, dict) else account.snapshot(),
            buyers=[b.to_dict() if isinstance(b, Buyer) else dict(b) for b in buyers],
            action=action,
            id_bind=id_bind,
            contact_name=contact_name,
            contact_tel=contact_tel,
            prefill_phone=prefill_phone,
            push_config=push_config or {"push_actions": []},
            retry_interval=retry_interval, check_interval=check_interval,
            enable_check_stock=enable_check_stock,
            after_sale_begin_delay=after_sale_begin_delay,
            stock_check_available_delay=stock_check_available_delay,
            delta=delta,
            debug=debug,
            hot_project=hot_project,
            buyer_info=buyer_info,
            x_risk_header=x_risk_header,
            advanced_mode=advanced_mode,
            attempt_no=attempt_no,
        )


class AttemptResult(BaseModel):
    """Worker 节点执行完一个 Job 后回流给 API 节点的结构化结果。"""
    schema_version: int = 2
    job_id: str
    task_id: str = ""             # 关联键（= Job.task_id 活动标签）
    worker_id: str
    success: bool
    order_id: str = ""
    reason: str = ""              # sold_out / not_logged_in / cloud_fail / timeout / error / ok
    detail: str = ""              # 失败时的诊断详情（stdout 尾巴 + 退出码 / traceback），限长 ~4KB
    buyers_secured: list = Field(default_factory=list)   # list[buyer id]
    buyers_attempted: list = Field(default_factory=list)
    # 平台订单列表返回的真实订单创建时间；与 Worker 结果/系统核对时间 ts 分开。
    order_created_at: float = 0.0
    ts: float = Field(default_factory=time.time)

    def to_dict(self) -> dict:
        return self.model_dump()

    @classmethod
    def from_dict(cls, d: dict) -> "AttemptResult":
        return cls.model_validate(d)


class ControlSignal(BaseModel):
    """API 节点 → Worker 节点的控制信号。

    - cancel：前端「停止」，终止在飞 Job，随即回 IDLE。
    - pause / resume：前端「暂停/恢复」开关。pause 只挡**新** Job 消费（在飞 Job 继续跑完，
      进程不退），便于异常处理时把某 worker 临时摘下；resume 恢复消费。
    """
    schema_version: int = 2
    signal: str                   # cancel / pause / resume
    worker_id: str
    task_id: str = ""
    job_id: str = ""
    reason: str = ""
    detail: str = ""
    ts: float = Field(default_factory=time.time)

    def to_dict(self) -> dict:
        return self.model_dump()

    @classmethod
    def from_dict(cls, d: dict) -> "ControlSignal":
        return cls.model_validate(d)


# ══════════════════════════════════════════════════════════════════
#  Worker 静态配置（worker = 一个出口 IP / 一台机器）
#  降级后 worker 自注册（起进程即往 bus 发心跳）：本配置只是「声明」，
#  给 assign 提供 program/max_slots 默认值 + 前端展示 public_ip。
#  真正能否被指派看 bus 心跳，不看这里——所以不再有 host/ssh_key（自动调度时代靠 SSH 拉起远端，已废）。
# ══════════════════════════════════════════════════════════════════

@dataclass
class WorkerConfig:
    worker_id: str
    public_ip: str = ""
    max_slots: int = 3
    program: str = ""
    proxy: str = ""
    owner_admin_id: int = 0
