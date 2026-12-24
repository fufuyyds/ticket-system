# 后台一键评价

管理后台 → 一键评价：登录本人闲鱼账号后，读取已收货订单，填写好评内容（默认「不错的买家」），可单笔好评，或对当前商品筛选下全部待评价订单一键好评。批量操作包含其他分页，逐笔请求、间隔 1 秒，并显示成功、失败、待核实数量。

## 参考来源

2026-12-18 核对 [zhinianboke/xianyu-auto-reply](https://github.com/zhinianboke/xianyu-auto-reply)，版本 `7f1c5254c2fd6460755269fa8eae95bf7ba2b4f7`（源仓库许可证为 AGPL-3.0）。本项目按现有 httpx 客户端、账号隔离和 Vue 页面适配评价请求协议，未引入其调度器、账号配置或数据库依赖。

- [common/services/rate_service.py](https://github.com/zhinianboke/xianyu-auto-reply/blob/7f1c5254c2fd6460755269fa8eae95bf7ba2b4f7/common/services/rate_service.py)：`RateService.rate_buyer` 使用 `POST mtop.taobao.idle.rate.create/4.0/`，`appKey=34839810`；表单 `data` 为 JSON，字段为 `tradeId`、`rate=1`（好评）、`feedback`、`createOrAppend=0`。`fetch_merchant_rate_list` 使用 `sellerRateStatus=5` 筛选待评价。
- [common/services/order_service.py](https://github.com/zhinianboke/xianyu-auto-reply/blob/7f1c5254c2fd6460755269fa8eae95bf7ba2b4f7/common/services/order_service.py)：`_parse_sold_order_item` 明确将 `sellerRateStatus=4` 解析为已评价。
- [backend-web/app/api/routes/auto_rate.py](https://github.com/zhinianboke/xianyu-auto-reply/blob/7f1c5254c2fd6460755269fa8eae95bf7ba2b4f7/backend-web/app/api/routes/auto_rate.py)：批量评价逐笔处理并间隔 1 秒。

## 本项目接口和结果处理

- `GET /xianyu/reviews/orders`：返回本人已完成订单、评价状态及操作引用；保留商品筛选、隐藏已评价和分页功能。无法识别的状态保持待核对。
- `POST /xianyu/reviews/submit`：接收 `order_id`、`token`、`feedback`，提交前重新读取当前账号的卖家订单，校验订单归属、收货状态及待评价状态。账号更换后旧引用失效。
- `xianyu_review_receipts`：按卖家和订单保存提交状态；重复点击不重复评价。明确拒绝可以重试，网络中断或未知回执只允许核对结果。新令牌仅在明确令牌错误且收到新的 Cookie 时重试一次，并保存更新后的 Cookie。
- 回执成功后显示已评价；待核实时显示「刷新评价状态」，通过再次读取卖家订单确认。

验证：`python -m pytest tests/test_xianyu_reviews.py -q` 使用模拟闲鱼响应检查协议、状态、归属、重复提交、令牌更新及网络中断；`cd dashboard && npm run build:admin` 验证管理端构建。真实闲鱼订单评价需在已登录账号中验收。
