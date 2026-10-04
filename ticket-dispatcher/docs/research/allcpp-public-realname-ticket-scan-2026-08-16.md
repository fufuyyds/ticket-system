# ALLCPP 公开活动目录实名票核验（2026-08-16）

## 范围与结论

- 核验时间：2026-08-16 12:54（Asia/Shanghai）。
- 数据源仅为 ALLCPP 官方公开接口：[`eventMainListV2.do?pageIndex=1&pageSize=252`](https://www.allcpp.cn/allcpp/event/eventMainListV2.do?pageIndex=1&pageSize=252) 返回 252 条活动（`result.total=5466`）；随后逐条请求官方票档接口 `https://www.allcpp.cn/allcpp/ticket/getTicketTypeList.do?eventMainId={活动ID}`。
- 在这 252 条中，**已由公开票档响应确认至少含一张实名票的活动为 1 个**：COMICUPG08（ID 7073）。该接口响应内五个票档的 `realnameAuth` 都为 `true`。
- 其余 **251 个活动的票档接口均返回 HTTP 302，并跳转到 ALLCPP 登录页**，没有可读取的 `ticketTypeList`；因此它们应标记为“公开接口无法判定”，**不能据此写成非实名票或未发布票**。

## 已确认的实名票活动

活动详情来源：[ALLCPP 官方票档接口（活动 ID 7073）](https://www.allcpp.cn/allcpp/ticket/getTicketTypeList.do?eventMainId=7073)。时间字段为接口原始毫秒值，括号中是按 Asia/Shanghai 换算的时间。

| 活动 ID | 活动名称 | 实名票票档（`realnameAuth=true`） | `sellStartTime` | `sellEndTime` |
| --- | --- | --- | --- | --- |
| 7073 | COMICUPG08 | DAY1 VIP票 | 1786878000000（2026-08-16 19:00:00） | 1787328000000（2026-08-22 00:00:00） |
| 7073 | COMICUPG08 | DAY1 普通票 | 1786878000000（2026-08-16 19:00:00） | 1787328000000（2026-08-22 00:00:00） |
| 7073 | COMICUPG08 | DAY2 VIP票 | 1786878000000（2026-08-16 19:00:00） | 1787414400000（2026-08-23 00:00:00） |
| 7073 | COMICUPG08 | DAY2 普通票 | 1786878000000（2026-08-16 19:00:00） | 1787414400000（2026-08-23 00:00:00） |
| 7073 | COMICUPG08 | 普通双日票 | 1786878000000（2026-08-16 19:00:00） | 1787328000000（2026-08-22 00:00:00） |

## 判定规则

只在官方票档响应实际存在 `ticketTypeList` 时，按单个票档的 `realnameAuth === true` 计入实名票活动。活动目录中的 `ticketStatus` 未用于推断实名属性；接口重定向或缺失票档均不作负面判定。
