"""回放 12 月 17 日开票首分钟的订单分布。只允许从隔离启动脚本运行。"""
import asyncio
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
import json
import math
import os
from pathlib import Path
import secrets
import socket
import subprocess
import sys
import time

from .safety import assert_isolated_config

# 北京时间 19:00 起，每秒 B 站建单数。只保留聚合统计。
HIST = [16,30,36,27,30,6,9,1,4,4,8,5,2,6,1,3,2,1,2,1,3,3,0,0,1,0,0,0,0,1,
        0,1,0,1,1,0,2,1,0,0,0,0,1,0,1,0,1,1,0,2,0,0,0,0,0,0,0,1,0,0]
N = 1000
RATE = 1500
WIN = 300
TICKS = 20
PORT = 16388


def check(work):
    assert_isolated_config(work / "config")
    if (work.parent != Path("/tmp") or not work.name.startswith("td-peak.")
            or not (work / "pg/.s.PGSQL.5432").is_socket()
            or {name for _, name in socket.if_nameindex()} != {"lo"}):
        raise RuntimeError("必须在本地独立网络内使用临时数据库")


def service(work, role, delay):
    from src import biliticket_order
    from src.collector import Collector
    from src.service_roles import resources, claim_roles

    async def local_orders(account, **kwargs):
        await asyncio.sleep(delay / 1000)
        i = int(account.account_id.split("-")[-1])
        order = dict(item_id=42, status=2, order_id=str(800000000000+i),
                     create_at=starts[i], order_sku=[dict(item_id=42, screen_id=7, sku_id=9)])
        return {"code": 0, "data": {"list": [order]}}

    class Disabled:
        def wants(self, success):
            return False

    # 只在结果进程替换外部查询。保留实际的账号读取、严格匹配、事务写入和释放意图。
    biliticket_order.fetch_order_list = local_orders
    with claim_roles(role), resources() as api, (work / (role+".ndjson")).open("w", buffering=1) as sink:
        collector = Collector(api._bus, api._store, Disabled(), role=role)
        starts = {}
        write = api._store.record_dispatch_result
        archive = api._store.record_worker_log_events

        def record(result, **kwargs):
            starts.setdefault(int(result.job_id.split("-")[-1]), result.ts)
            ok = write(result, **kwargs)
            if ok:
                print(json.dumps([time.time(), result.job_id, bool(kwargs.get("confirmation"))]), file=sink)
            return ok

        def logs(events):
            ok = archive(events)
            if ok:
                print(json.dumps([time.time(), [t for event in events for t in event.get("line_ts", [])]]), file=sink)
            return ok

        api._store.record_dispatch_result = record
        if role == "logs":
            api._store.record_worker_log_events = logs
        (work / (role+".ready")).touch()
        collector.start()


def quantiles(values):
    data = sorted(values)
    if not data:
        return {}
    return {name: round(data[math.ceil(len(data)*p)-1], 4)
            for name, p in (("p50", .5), ("p95", .95), ("p99", .99), ("max", 1))}


def seed():
    from src.models import Job, Buyer
    from src.postgres_store import PostgresStore
    from src.postgres_state_repository import PostgresPublicTaskRepository, PostgresAccountRepository, _pool
    store = PostgresStore()
    tasks = PostgresPublicTaskRepository()
    accounts = PostgresAccountRepository()
    jobs = []
    now = time.time()
    with _pool().connection() as conn:
        for i in range(N):
            acc = dict(account_id=f"dry-{i}", uid=10000+i, owner_admin_id=1,
                       username=f"模拟账号{i}", program="bhyg", cookie={})
            job = Job.build(job_id=f"job-{i}", worker_id=f"cloud-worker-utask-{i}",
                            task_id=f"utask-{i}", program="biliticket", project_id=42,
                            screen_id=7, sku_id=9, count=1, pay_money=68000, deadline=now,
                            account=acc, buyers=[Buyer(id=i+1, name="模拟购票人")])
            jobs.append(job)
            accounts._save(conn, acc)
            tasks._save(conn, dict(task_id=job.task_id, job_id=job.job_id, worker_id=job.worker_id,
                                   status="running", program=job.program, owner_admin_id=1,
                                   account_id=acc["account_id"], project_id=42, created_at=now,
                                   cloud={"instance_id":f"dry-{i}"}, deadline=now))
            if not store.record_attempt(job):
                raise RuntimeError("测试数据准备失败")
    return jobs


def fleet(jobs):
    from src.queue import RedisBus
    from src.worker_agent import WorkerAgent
    agents = []
    for j in jobs:
        bus = RedisBus(port=PORT, host="127.0.0.1")
        bus._ensure_job_group(j.worker_id)
        a = WorkerAgent(j.worker_id, bus, program="biliticket")
        a._running = True
        a._current_job_id = j.job_id
        a._current_task_id = j.task_id
        a._current = a._summarize_job(j)
        # 预先编码空闲轮询命令，降低同机负载生成器自身的开销。
        stream = bus._job_stream_for(j.worker_id)
        connection = bus.redis.connection_pool.get_connection()
        a.poll_commands = connection.pack_commands([
            ("LPOP", bus._signal_prefix+j.worker_id),
            *(("XREADGROUP", "GROUP", bus._job_group, j.worker_id, "COUNT", 1, "STREAMS", stream, c)
              for c in ("0", ">")),
        ])
        bus.redis.connection_pool.release(connection)
        agents.append(a)
    return agents


def beat(a):
    busy = bool(a._current_job_id)
    a.bus.heartbeat(a.worker_id, dict(worker_id=a.worker_id, status="busy" if busy else "idle",
                    program=a.program, busy_slots=int(busy), max_slots=3, current=a._current,
                    current_job_id=a._current_job_id, current_task_id=a._current_task_id))
    a._last_hb = time.time()


def poll(a):
    # 用同一连接合并空队列的三个读命令，保留 Redis 的实际命令量。
    bus = a.bus
    pool = bus.redis.connection_pool
    connection = pool.get_connection()
    try:
        connection.send_packed_command(a.poll_commands)
        for _ in range(3):
            connection.read_response()
    finally:
        pool.release(connection)
    a._pump_logs()
    if time.time() - a._last_hb >= 1.5:
        beat(a)
    return 6 if a._current_job_id else round(TICKS*a._next_poll_delay())


def schedule():
    timeline = {}
    count = 0
    for second in range(60):
        cutoff = round(sum(HIST[:second+1])*WIN/sum(HIST))
        for n in range(cutoff-count):
            tick = second*TICKS + n*TICKS//(cutoff-count)
            timeline.setdefault(tick, []).append(count+n)
        count = cutoff
    return timeline


def run(work, delay, seconds, pgpid):
    import httpx
    import psycopg
    from src.admin_auth import AdminAuthService
    from src.queue import RedisBus
    from src.models import AttemptResult

    children = {}
    def start(name, cmd=None):
        with (work / (name + ".log")).open("wb") as log:
            children[name] = subprocess.Popen(cmd or [sys.executable, "main.py", name],
                                              stdout=log, stderr=subprocess.STDOUT)

    def wait(test):
        for _ in range(240):
            if any(p.poll() is not None for p in children.values()):
                raise RuntimeError("服务提前结束")
            try:
                if test():
                    return
            except (OSError, httpx.HTTPError):
                pass
            time.sleep(.1)
        raise RuntimeError("服务启动超时")

    try:
        start("redis", ["redis-server", "--bind", "127.0.0.1", "--port", str(PORT),
              "--dir", str(work), "--save", "", "--appendonly", "no", "--maxclients", "4096"])
        wait(lambda: socket.create_connection(("127.0.0.1", PORT), 1))
        bus = RedisBus(host="127.0.0.1", port=PORT)
        auth = AdminAuthService()
        session = auth.login("test@example.org", os.environ["ADMIN_BOOTSTRAP_PASSWORD"],
                             ip_address="127.0.0.1", user_agent="test")
        cli = httpx.Client(headers={"Authorization": "Bearer "+session.access_token}, timeout=5)
        jobs = seed()
        for name in ("results", "logs"):
            start(name, [sys.executable, "-m", "loadtests.worker_peak", *sys.argv[1:5], name])
        start("api")
        start("stream")
        agents = fleet(jobs)
        wait(lambda: all((work/(name+".ready")).exists() for name in ("results","logs"))
             and all(cli.get(f"http://127.0.0.1:{port}/readyz").status_code == 200 for port in (18000,8011)))
        for a in agents:
            beat(a)
        print("就绪", bus.redis.hlen("ts:workers"), bus.redis.info("clients")["connected_clients"],flush=True)
        with psycopg.connect(os.environ["TICKET_STATE_DATABASE_URL"], autocommit=True) as conn:
            replay(work, delay, seconds, pgpid, jobs, agents, bus.redis, cli, conn)
    finally:
        for child in reversed(list(children.values())):
            child.terminate()
        for child in children.values():
            try:
                child.wait(timeout=4)
            except subprocess.TimeoutExpired:
                child.kill()
                child.wait()


def main():
    work = Path(sys.argv[1]).resolve()
    check(work)
    delay, seconds, pgpid = map(int, sys.argv[2:5])
    os.environ.update(TICKET_DISPATCHER_CONFIG_DIR=str(work/"config"),
                      TICKET_STATE_DATABASE_URL=f"postgresql://postgres@/worker_test?host={work}/pg",
                      REDIS_HOST="127.0.0.1", REDIS_PORT=str(PORT), DRYRUN="1",
                      TICKET_STATE_BACKEND="postgres", TICKET_SPLIT_SERVICES="1",
                      API_HOST="127.0.0.1", API_PORT="18000")
    if len(sys.argv) > 5:
        service(work, sys.argv[5], delay)
    else:
        os.environ.update(ADMIN_BOOTSTRAP_USERNAME="tempadmin", ADMIN_BOOTSTRAP_EMAIL="test@example.org",
                          ADMIN_BOOTSTRAP_PASSWORD=secrets.token_hex(20))
        run(work, delay, seconds, pgpid)


def cgroup(pid):
    group = Path(f"/proc/{pid}/cgroup").read_text().strip().split("::")[-1]
    return Path("/sys/fs/cgroup") / group.lstrip("/")


def resource_stats(group):
    stats = dict(line.split() for line in (group / "cpu.stat").read_text().splitlines())
    return (int(stats["usage_usec"])/1e6, int(stats.get("throttled_usec", 0))/1e6,
            int((group / "memory.current").read_text())/1048576)


def replay(work, delay, seconds, pgpid, jobs, agents, redis, cli, conn):
    from src.models import AttemptResult
    timeline = schedule()
    pools = [cgroup("self"), cgroup(pgpid)]
    samples = []
    request_results = []
    origin = {}
    due = [i % 6 for i in range(N)]
    cursor = 0
    slips = []
    finished = set()
    seq = 0
    pending = []
    http = ThreadPoolExecutor(max_workers=12)

    def request(kind, idx):
        wid = jobs[WIN + idx % 100].worker_id
        path = {"recent":f"8011/workers/{wid}/logs/recent?limit=300&after_id=0",
                "watch":f"8011/workers/{wid}/logs/watch?ttl=45",
                "nav":"18000/admin/navigation-bootstrap?parts=core,instances",
                "ready":"18000/readyz"}[kind]
        start = time.monotonic()
        try:
            response = cli.request("POST" if kind == "watch" else "GET", "http://127.0.0.1:"+path)
            status = str(response.status_code)
        except Exception as exc:
            status = type(exc).__name__
        request_results.append((kind, status, time.monotonic()-start))

    def sample():
        mem = int(Path("/proc/meminfo").read_text().split("MemAvailable:")[1].split()[0]) / 1024
        if mem < 650:
            raise RuntimeError("可用内存不足，停止测试")
        states = {}
        for stream in ("results", "order_hints", "persistence_events"):
            group, = redis.xinfo_groups("ts:"+stream)
            states[stream] = group["pending"] + (group["lag"] or 0)
        results, ok = conn.execute(
            "SELECT count(*),count(*) FILTER (WHERE detail='confirmed_by_bilibili_order_list') FROM results"
        ).fetchone()
        info = redis.info()
        heartbeats = redis.hvals("ts:workers")
        oldest = min(json.loads(row)["ts"] for row in heartbeats)
        row = dict(t=round(time.monotonic()-zero,3), lines=seq, sent=len(origin),
                   stored=results, confirmed=ok, waiting=len(origin)-ok,
                   workers=len(heartbeats), oldest=round(time.time()-oldest,3),
                   clients=info["connected_clients"], redis_ops=info["instantaneous_ops_per_sec"],
                   redis_mb=round(info["used_memory"]/1048576,2),
                   free_mb=int(mem), usage=[resource_stats(g) for g in pools], **states)
        samples.append(row)
        with (work/"seconds.ndjson").open("a") as f:
            print(json.dumps(row),file=f)
        if len(samples) % 10 == 1 or len(samples) == 61:
            print({k:row[k] for k in ("t","lines","sent","stored","confirmed","persistence_events","oldest","free_mb")},flush=True)
        return ok == len(origin) and not any(states.values())

    def line(i, success):
        nonlocal seq
        seq += 1
        a, job = agents[i], jobs[i]
        text = "抢票成功" if success else f"已检测票务状态 {seq} 次，尝试抢票 119 次"
        a._publish_worker_log_lines(job, [f"L{seq:07d} {text}"])
        if success:
            a.bus.publish(dict(type="job_output_complete", worker_id=a.worker_id,
                               job_id=job.job_id, task_id=job.task_id, program=job.program))
            a.bus.push_result(AttemptResult(job_id=job.job_id, task_id=job.task_id, worker_id=a.worker_id,
                                           success=True, reason="ok", ts=origin[job.job_id]))
            a._current_job_id = a._current_task_id = a._current = None
            beat(a)

    zero = time.monotonic()
    sample()
    zero = time.monotonic()
    for tick in range(seconds*TICKS):
        target = zero+tick/TICKS
        time.sleep(max(0,target-time.monotonic()))
        slips.append(time.monotonic()-target)
        if slips[-1] > 3:
            raise RuntimeError("负载生成端无法按时发出请求")
        wins = timeline.get(tick, [])
        for i in wins:
            finished.add(i)
            origin[jobs[i].job_id] = time.time()
            line(i, True)
        for _ in range(RATE//TICKS-len(wins)):
            while cursor in finished:
                cursor = (cursor+1)%N
            line(cursor, False)
            cursor = (cursor+1)%N
        for i, a in enumerate(agents):
            if due[i] <= tick:
                due[i] = tick + poll(a)
        # 只回放周四监控页三类读请求的分钟数量，均匀分散到每分钟内。
        recent, watch, nav = (91,43,9) if tick < 60*TICKS else (218,91,19)
        for kind, count in (("recent",recent), ("watch",watch), ("nav",nav), ("ready",60)):
            x, total = tick % (60*TICKS), 60*TICKS
            if (x+1)*count//total > x*count//total:
                pending.append(http.submit(request, kind, x*count//total))
        if (tick+1)%TICKS == 0:
            sample()
    elapsed = time.monotonic()-zero
    for a in agents:
        a._flush_logs(a._current_job_id)
        a._send_logs()
    while not sample() and time.monotonic()-zero < seconds+110:
        for a in agents:
            if time.time()-a._last_hb > 1.0:
                beat(a)
        time.sleep(.5)
    http.shutdown()
    for future in pending:
        future.result()
    (work/"origin.json").write_text(json.dumps(origin))
    (work/"http.json").write_text(json.dumps(request_results))
    summarize(work, conn, delay, seconds, samples, origin, request_results, elapsed, seq, slips)


def summarize(work, conn, delay, seconds, samples, origin, requests, elapsed, seq, slips):
    def records(name):
        for raw in (work/(name+".ndjson")).read_text().splitlines():
            yield json.loads(raw)

    logs = [t-ts for t, timestamps in records("logs") for ts in timestamps]
    stored = {}
    confirmed = {}
    for t, job, done in records("results"):
        (confirmed if done else stored).setdefault(job,t)
    checks = conn.execute("""
        SELECT r.job_id,r.order_id,r.detail,t.status,t.data->'cloud'->>'release_state',
               a.output_completed_at FROM results r JOIN attempts a USING(job_id)
        JOIN runtime_public_tasks t ON t.job_id=r.job_id WHERE r.success=1
    """).fetchall()
    good = {job for job, order, detail, status, release, completed in checks
            if order==str(800000000000+int(job.split("-")[-1])) and status=="success"
            and release=="pending" and detail=="confirmed_by_bilibili_order_list" and completed}
    raw, unique, lo, hi = conn.execute("""
        SELECT count(*),count(distinct left(line,8)),min(left(line,8)),max(left(line,8))
        FROM worker_logs WHERE line LIKE 'L%'
    """).fetchone()
    notices = conn.execute("SELECT count(*) FROM worker_logs WHERE source_event_uid LIKE 'confirmed-%%'").fetchone()[0]
    main = samples[:seconds+1]
    http = {}
    for kind in ("recent","watch","nav","ready"):
        rows = [(s,t) for k,s,t in requests if k==kind]
        http[kind] = dict(status=dict(Counter(s for s,t in rows)), ms=quantiles([1000*t for s,t in rows]))
    usage = {}
    for i,name in enumerate(("app_with_generator","postgres")):
        data = [s["usage"][i] for s in main]
        usage[name] = dict(avg_cores=round((data[-1][0]-data[0][0])/elapsed,3),
                           max_mb=round(max(r[2] for r in data),1),
                           throttle_seconds=round(data[-1][1]-data[0][1],3))
    valid = (len(origin)==len(checks)==len(confirmed)==notices==len(good)
             and good==set(origin) and seq==raw==unique==seconds*RATE
             and lo=="L0000001" and hi==f"L{seq:07d}" and all(s=="200" for k,s,t in requests)
             and not any(samples[-1][k] for k in ("results","order_hints","persistence_events"))
             and max(s["oldest"] for s in main)<5 and max(slips)<.99)
    summary = dict(valid=valid, mock_ms=delay, seconds=seconds, elapsed=round(elapsed,3),
                   lines=seq, raw=raw, unique=unique, expected=len(origin), valid_orders=len(good),
                   confirmation_lines=notices, first_minute=main[-1 if seconds<60 else 60],
                   max_delay_generator=round(max(slips),4),
                   commit_sec=quantiles([t-origin[j] for j,t in stored.items()]),
                   confirm_sec=quantiles([t-origin[j] for j,t in confirmed.items()]),
                   all_confirmed_at=round(max(confirmed.values(),default=0)-min(origin.values()),3),
                   archive_sec=quantiles(logs), archive_samples=len(logs), http=http, usage=usage,
                   min_workers=min(s["workers"] for s in main),
                   peaks={k:max(s[k] for s in samples) for k in
                          ("waiting","oldest","clients","redis_ops","redis_mb","results","order_hints","persistence_events")},
                   drained_at=samples[-1]["t"])
    (work/"summary.json").write_text(json.dumps(summary,ensure_ascii=False,indent=2))
    print(json.dumps(summary, ensure_ascii=False))
    if not valid:
        raise RuntimeError("验证未通过，查看压测报告")


if __name__ == "__main__":
    main()
