# NodeQuality
在沙箱环境中运行vps测试脚本，并排版测试结果

本项目本质上是测试工具集合的**前置加载器和结果后处理**项目。把服务器测试工作的流程给规范化自动化了。
让测试仅仅是测试，不要留下一堆痕迹；让测试可以更舒服省心，自动排版截图。

## 特性总结

- 全面**拥抱 [xykt](https://github.com/xykt) 脚本方案**，补充其他测试信息，减少重复测试
- 切换到一个专用的临时**准系统**内测试，测完自动清理，极致的干净，做到**无痕测试**
- 支持对运行结果自动**导出统一的markdown**格式，[IpQuality](https://www.nodeseek.com/post-105666-1)和[NetQuality](https://www.nodeseek.com/post-287967-1)结果自动截图

使用命令为：
```
bash <(curl -sL https://run.NodeQuality.com)
```

## 小内存 / 小硬盘 VPS：Lite 模式

对于 Debian 12 x86_64、512 MiB 内存 / 2 GiB 硬盘的 VPS，可选择本仓库的独立
`NodeQuality-lite.sh`。原始 BenchOS 入口保持原样。Lite 模式不下载 BenchOS、不创建
swap、不安装宿主机软件包；仅下载并临时解包缺少的 Debian 工具，测试结束后清理。
需要将 `NodeQuality-lite.sh` 和 `part/lite_runtime.py` 保持在同一份仓库目录中。

```bash
# 只检查资源，不下载依赖、不运行测试
bash NodeQuality-lite.sh --check

# 推荐：硬件 n、IP y、网络低流量 l、独立回程 y
bash NodeQuality-lite.sh --yes --network low

# 保留原先 n/y/y/y 的完整网络测速选择，可能消耗较多流量
bash NodeQuality-lite.sh --yes --network full
```

默认输出在 `/var/log/nodequality-lite/run-*/`，包含 `report.html`、原始日志、JSON
和运行摘要；不会自动上传报告。可使用 `--output-dir /absolute/path` 更改位置。
测试由 systemd 临时服务运行，限制 224 MiB 内存、70% CPU、两个并发探测，保护
256 MiB 磁盘余量并限制临时目录占用为 192 MiB。至少需要 448 MiB 可用磁盘和
288 MiB 可用内存。运行中不更改 SSH、防火墙、sysctl 或现有代理配置。
低流量模式保留原有测试目标，每个延迟目标测 4 次、每跳路由探测 3 次；完整模式
保留上游原有的 10 / 12 次延迟采样及每跳 8 次探测。报告记录实际采样参数，低流量
模式的短样本不能当作完整模式的同等统计结果。
低流量路由失败最多尝试两次；兼容新版 NextTrace 的箭头式输出标题，并显式使用
传统 traceroute 模式、关闭自动地图生成，避免成功路由被反复重试。
低流量运行最多 45 分钟；完整模式允许最多 2 小时，其中网络阶段最多 90 分钟，
为受限并发和不可达测试节点留出时间。完整测速也受 CPU / 内存上限约束。

IPQuality / NetQuality 固定到审核过的提交并校验 SHA-256；只调整探测并发和
低流量采样次数及 IPv4-only 的退出状态，不改写检测结论。`-p` 禁用报告上传，但检测仍会访问原脚本的
公开 IP 数据库、流媒体和网络探测服务。外部服务不可达或不响应的结果照实保留。

验证：`python3 -m unittest discover -s tests -v`、`bash -n NodeQuality-lite.sh`、
`shellcheck NodeQuality-lite.sh`。Lite runner 和本项目一样按 AGPL-3.0 分发；
底层测试脚本与工具由各自项目维护。
## 沙箱隔离，无痕测试
测试脚本往往需要加载很多软件和工具，符合**把各种专用工具串起来解决问题的linux哲学**。 为了减少测试过程中安装的软件和产生的临时文件占用空间，将所有测试放在**BenchOS**内。 chroot特别适合作为测试脚本的沙箱工具，因为其**不用额外安装、极致的轻量、只有文件隔离而没有网络和内存隔离**。

具体的沙箱化方案：
- 使用一个debian系统的rootfs作为测试的准系统
- 使用chroot临时切换到准系统(称为BenchOS)，无需重装系统或者安装docker/虚拟机
- 在BenchOS内**预装好常见的程序**，使用时**进行挂载，使用后进行卸载，自动删除准系统数据**，干干净净，清清爽爽
- 除了需要curl下载文件的命令，**不需要额外安装**任何程序到vps上
- 测试完传到临时剪切板网页，清理所有加载的数据

## 自动排版，自动截图，自动传图床，一键导出
配套提供一个**现代化**的网页粘贴板和排版工具，保留了原有的文本高亮。
IP质量 和 网络质量 的结果自动截图，预留一定的边距，使其更加美观。

[预览地址](https://nodequality.com/r/IHfGBj2jD8OT7BqBNUbCWTWV3XRIbpMB)

## “拼好脚本”，减少重复测试

目前方案是选取了**Yabs + IP质量 + 网络质量 + 融合怪的部分功能**，重新整合后的脚本。这种组合兼顾信息的全面性和直观性。

## 致谢
特别感谢[xykt](https://github.com/xykt)，本项目归根到底是**以xy脚本为核心的封装和后处理**；项目名也来自于xykt。

感谢[融合怪脚本](https://github.com/spiritLHLS/ecs)，为了保证可比性，sysbench部分采用了融合怪的脚本片段

感谢[16图床](https://111666.best/)提供的图片数据储存支持和上传接口对接协助
