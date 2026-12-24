# 闲鱼相关接口参考资料

开发或排查闲鱼相关功能时，可先查阅本文，了解已有业务功能、公开接口文档、项目架构和变更记录。以下目录索引基于 2026-12-18 的公开资料核对，后续查阅时应核对仓库最新状态。

| 资料 | 参考范围 |
| --- | --- |
| [闲鱼官方合作方服务端文档](https://open.goofish.com/doc/development/dev/server.html) | 已开放的接口、授权方式与官方支持范围 |
| [闲鱼小程序快速接入](https://open.goofish.com/doc/quick-start.html) | 官方合作方接入流程与订单业务概念 |
| [闲鱼小程序常见问题](https://open.goofish.com/doc/development/other/questions.html) | 官方业务状态与接入问题 |
| [zhinianboke/xianyu-auto-reply](https://github.com/zhinianboke/xianyu-auto-reply) | 第三方项目的订单管理、评价、客服等功能概览及公开变更记录 |
| [cv-cat/XianYuApis](https://github.com/cv-cat/XianYuApis) | 第三方项目的客服通信、商品信息等功能概览及公开变更记录 |

2026-12-18 核对时，第一个社区项目明确列出了自动评价能力，第二个社区项目的功能清单中未明确列出评价。实际接口接入以闲鱼的公开文档和授权能力为依据。

## 项目结构索引

### xianyu-auto-reply

该项目按管理后台、公共业务模型、定时服务及通信服务分模块组织。2026-12-18 已查看当前公开 README，并核对本地留存的 2026-11-17 版本（`b2da458`）目录结构。README 与本地版本可能存在差异。

| 目录 | 用途 |
| --- | --- |
| `README.md` | 功能概览及项目说明 |
| `backend-web/app/` | 管理后台路由、界面相关业务与数据结构 |
| `common/models/`、`common/schemas/` | 共用数据模型及对象定义 |
| `scheduler/app/` | 后台任务架构与任务状态管理 |
| `websocket/app/` | 客服通信服务的项目结构 |

订单评价已出现在该项目的功能概览中，后续可通过公开变更记录核对支持情况。

### XianYuApis

该项目主要介绍客服通信和商品信息能力，规模较小。2026-12-18 已查看公开目录及 README。可通过 README 了解支持的消息类型、会话管理及商品信息功能，通过 `message/` 查看消息数据类型的组织结构。评价功能尚未在 README 中明确列出。

## XianYuApis README 列出的七个衍生项目

以下项目均已查看 GitHub 公开页面和可见的 README。名称相似的仓库按实际作者区分，已发生跳转的仓库记录当前地址。

| 仓库 | 公开资料中的功能与参考重点 | 核对情况 |
| --- | --- | --- |
| [shaxiu/XianyuAutoAgent](https://github.com/shaxiu/XianyuAutoAgent) | 客服对话上下文、多角色对话决策、询价及知识问答；适合参考客服逻辑和会话模型 | README 有功能矩阵和项目说明 |
| [zhinianboke/xianyu-auto-reply](https://github.com/zhinianboke/xianyu-auto-reply) | 管理后台、订单和商品管理、库存、客服、评价、通知记录；适合参考后台业务和数据模型 | README 有详细的模块及功能清单，已有本地历史版本 |
| [GuDong2003/xianyu-auto-reply-fix](https://github.com/GuDong2003/xianyu-auto-reply-fix) | 多账号客服、商品详情与规格、订单管理、运营通知；适合参考管理界面、数据去重和系统架构 | README 含功能概述、架构、部署及相关文档入口 |
| [zhinianboke-new/xianyu-auto-reply](https://github.com/zhinianboke-new/xianyu-auto-reply) | 客服管理与消息交互；可作为不同项目版本的资料补充 | 公开 README 简介较短，详细能力待确认 |
| [HJYHJYHJY/xianyu-auto-reply](https://github.com/HJYHJYHJY/xianyu-auto-reply) | 多用户和多账号管理、订单统计、商品信息、权限及通知；适合参考运营数据与界面 | 原地址目前跳转至 [jade3931/xianyu-auto-reply](https://github.com/jade3931/xianyu-auto-reply)，README 有详细功能和架构介绍 |
| [23Star/xianyu-super-butler](https://github.com/23Star/xianyu-super-butler) | 经营看板、订单与评价、库存、商品规格、消息检索和日志；适合参考后台展示与运营管理设计 | README 有功能表、界面说明和变更入口 |
| [qOeOp/XianyuAutoAgent](https://github.com/qOeOp/XianyuAutoAgent) | 客服对话、上下文管理、知识问答及多角色路由；适合参考对话模块和客服体验 | 原地址目前跳转至 [qOeOp/goldfish-agent](https://github.com/qOeOp/goldfish-agent)，README 有功能矩阵 |

上述功能取自项目公开说明，实际版本是否完整实现需在具体开发需求中进一步确认。注意各仓库的开源许可证与修改记录。

## 按问题查阅

| 开发或排查范围 | 优先查阅的公开资料与业务参考 |
| --- | --- |
| 账号管理、登录状态显示 | 官方接入文档；zhinianboke、GuDong2003、HJYHJYHJY 的管理端功能说明 |
| 商品详情、规格、库存 | 官方合作方文档；GuDong2003、HJYHJYHJY、23Star 的商品管理说明 |
| 订单状态、完成时间、金额与统计 | 官方订单业务文档；zhinianboke、GuDong2003、HJYHJYHJY、23Star 的订单管理或经营看板说明 |
| 发货、退款等交易操作 | 官方合作方服务端文档、授权范围和订单状态定义 |
| 评价记录与评价页面 | 官方评价能力；zhinianboke 与 23Star 的公开功能说明 |
| 客服对话、消息展示、模板与上下文 | XianYuApis、shaxiu、qOeOp 的公开功能和数据模型；其余管理端项目的客服界面说明 |
| 出错提示、记录与数据核对 | 各项目公开 README、Issues、版本发布记录中的相关问题描述 |

后续开发先明确用户需要的业务能力，查阅官方文档确认支持的操作、授权方式及状态定义，再核对本项目现有实现。第三方仓库可用于了解功能设计、兼容性问题和公开变更，接口支持情况以官方文档和授权信息为准。

## 订单页加载速度

2026-12-18 查看了 zhinianboke 的 [订单同步](https://github.com/zhinianboke/xianyu-auto-reply/blob/7f1c5254c2fd6460755269fa8eae95bf7ba2b4f7/backend-web/app/api/routes/order_sync.py) 和 [订单列表](https://github.com/zhinianboke/xianyu-auto-reply/blob/7f1c5254c2fd6460755269fa8eae95bf7ba2b4f7/backend-web/app/api/routes/orders.py)。该项目把全量及增量同步与按条件分页查单分开处理，并在列表中批量查询关联记录。

一键发货、退款、评价共用卖家订单预览。管理员、卖家和登录版本相同时，未操作订单且预览仍有效，进入页面可复用 60 秒内的结果。刷新时先比对最新分页和历史订单顺序，按订单号复查待处理及刚操作过的旧订单。首次读取、全量快照超过 5 分钟或增量数据不一致时全量同步。预计逐笔复查比继续翻页请求更多时，接着已读页面完成全量读取。列表不完整时不缓存，发货和退款停止生成名单，评价页提示列表不完整。

排查时先区分闲鱼分页耗时、本站票务匹配和本地回执读取。票务匹配、权限和回执按请求重新核对。只在内存中复用订单字段，提交前仍逐笔检查最新订单。旧订单也可能发生退款和收货，仅凭第一页的订单数量相同无法判断后续页状态未变。
