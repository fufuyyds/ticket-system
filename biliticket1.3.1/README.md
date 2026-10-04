# Biliticket 1.3.1 Linux

当前生产版本：`bili-1.3.1`

- 原始单文件包：`biliticket-1.3.1-local-linux-amd64`
- 本机运行入口：`analysis/reverse-current/linux/bili.bin`
- 云镜像打包入口：`analysis/reverse-current/linux-cloud/bili.bin`
- 两个运行入口内容完全一致，SHA-256 为
  `fd83cf34181c6f02d3118bffa21fd1a7c30126a3e9be640f973979b11936fcb2`。

验收说明：

- 已在隔离网络命名空间中确认版本标识为 `bili-1.3.1`；
- 作者授权、成功上报、实名上报和通知协程均直接返回，不发送请求；
- 反 Hook 检测与强制退出入口保持关闭；
- 启动测试仅使用虚构账号数据，没有执行真实登录或下单；
- `biliticket1.2.1` 已退役，不得再作为生产或云端运行路径。
