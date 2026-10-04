/**
 * 以固定数量的异步 worker 消费任务。
 *
 * 与分批 Promise.all 不同：某个任务一结束，其通道会立即领取下一项，
 * 不会被同一批里最慢的任务拖住。
 */
// API 的同步请求线程池上限为 40；保留 10 个通道给登录、查询和停止操作。
export const BULK_APPROVAL_CONCURRENCY = 30

export async function runWithConcurrency(items, limit, handler) {
  let nextIndex = 0

  async function worker() {
    while (nextIndex < items.length) {
      const index = nextIndex
      nextIndex += 1
      await handler(items[index], index)
    }
  }

  const workerCount = Math.min(Math.max(1, limit), items.length)
  await Promise.all(Array.from({ length: workerCount }, () => worker()))
}
