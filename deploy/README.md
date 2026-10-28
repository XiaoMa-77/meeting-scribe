# 听见：iPhone 现场讲座实时字幕

基于 meeting-scribe 的自托管网页：Safari 麦克风 → 16 kHz PCM 音频 → WebSocket → Whisper 上下文识别 → 整句缓冲 → MarianMT 中文翻译 → 双语字幕。连续讲话时约每 4 秒生成可修订的英文预览，保留上一句中文；完整句子结合标点、后文或约 1.2 秒停顿提交。音频窗口最多 24 秒，窗口上限不直接提交末尾半句，未完内容与下一窗口接续。端到端延迟还包括收句、网络、排队和推理时间。

## 部署前确认

- Linux x86_64 主机及 Docker Compose v2。CPU 版本适用于无 GPU 服务器。
- 初始建议 4 vCPU / 8 GB 内存、至少 10 GB 可用磁盘；这是容量起点，是否跟得上现场语速需要实测。低配机器先用 `base.en`，准确率会降低。
- 浏览器信任的 HTTPS 证书。可使用域名证书；没有域名时也可使用公网 IP 证书，见下文。手机访问普通 `http://IP` 无法获得麦克风权限。
- 若已有 Nginx/Caddy，占用着 80/443，复用现有代理，勿启动第二套占用相同端口的代理。
- 首次构建需要下载 Python 依赖及模型；以后模型保存在 Docker volume 中。不要用 `docker compose down -v` 清掉缓存。

## 全新服务器

1. 上传项目到独立目录（例如 `/opt/meeting-scribe`），保留原 MIT LICENSE。
2. 复制 `.env.example` 为 `.env`，限制文件权限为 `600`。
3. 将域名填入 `SCRIBE_DOMAIN`，并先完成 DNS 解析。网站公开使用，无需设置访问口令。
4. 执行 `docker compose --profile https up -d --build`。
5. 检查 `docker compose ps`、`docker compose logs --tail=80 app`、`curl https://你的域名/health`。`status=loading` 表示模型尚未准备好，`ready` 才能开始使用；容器的 healthcheck 仅检测进程存活。
6. 用 iPhone Safari 打开 HTTPS 地址，点击「开始听讲」并允许麦克风权限。

## 已有 HTTPS 代理

只启动 `docker compose up -d --build app`。应用只绑定服务器环回地址 `127.0.0.1:18080`。

现有 Caddy 增加独立域名块：

```caddyfile
lecture.example.com {
    reverse_proxy 127.0.0.1:18080
}
```

Nginx 参考 `nginx.conf.example`，特别保留 WebSocket Upgrade、Host 和长连接超时设置。校验配置后再平滑 reload。容器内的代理应通过共享网络访问 app，不能把自己的 127.0.0.1 当成宿主机。

## 没有域名：公网 IP 的 HTTPS

Let’s Encrypt 已开放公网 IP 证书；Certbot 5.4+ 支持以 webroot 方式申请。证书约六天有效，因此必须设置自动续签及 Nginx reload。官方说明：https://letsencrypt.org/2026/03/11/shorter-certs-certbot/ 。此路径与上面的 Caddy 域名 profile 分开选择，勿同时占用相同端口。

部署时先检查现有代理、开放端口和系统，再选择安装方式。基本步骤：

1. 启动 app，保持它只监听 `127.0.0.1:18080`。
2. 在 Nginx 中增加只包含 HTTP 的站点，`server_name` 设为服务器公网 IP；以 `/var/lib/letsencrypt` 为 webroot，开放 `/.well-known/acme-challenge/`。
3. 在独立环境安装 Certbot 5.4+，使用 webroot 申请证书，例如：

```sh
certbot certonly --webroot --webroot-path /var/lib/letsencrypt \
  --preferred-profile shortlived --ip-address 8.141.89.147
```

4. 证书申请成功后，参照 `nginx-ip.conf.example` 配置 HTTPS，再执行 `nginx -t` 和平滑 reload。不要在证书文件尚不存在时启用 HTTPS block。
5. 确保 `certbot renew` 定时运行，并设置续签完成后的 deploy hook，依次执行 `nginx -t` 和 `systemctl reload nginx`。确认 timer 已启用并检查下次执行时间，不能仅申请一次后不续签。
6. 最终从手机验证 `https://服务器公网IP` 的证书受信任且可以请求麦克风。若云防火墙没有开放验证/访问所需端口，需先按现有服务器策略放行。

此项目当前仅提供部署配置；未登录服务器前不假定系统已有 Nginx、Certbot 或空闲端口。

## CentOS 7 / 2 GB 服务器的实际部署

这类服务器使用 `requirements-centos7.txt` 的原生运行环境，语音模型选 `base`，翻译使用 CTranslate2 4.6 的 int8 Marian 模型和 SentencePiece。运行时无需安装 PyTorch；转换模型在开发机上完成。`deploy/install-native.sh` 面向已创建的独立 Python 3.10 环境，不改系统 Python 或已有网站。

对应 systemd 单元为 `meeting-scribe.service`（不具有 root 权限的应用进程）和 `meeting-scribe-https.service`（仅占用 443 的 Caddy）。模型路径和运行参数保存在 `/opt/meeting-scribe/app.env`，systemd 注入应用环境。网站无需口令，任何访问者都可以开始听讲；同时最多处理一场讲座，忙碌时会明确提示。Caddy 的 `Caddyfile-ip` 使用 TLS-ALPN-01 申请公网 IP 证书并自动续签，避免占用已有 Nginx 的 80 端口。

阿里云等环境除主机防火墙外，还需在云安全组允许公网 TCP 443 入方向，否则证书机构不能验证，手机也无法连接。验证期间可临时使用 Let's Encrypt staging 目录，确认公网验证成功后恢复 production 目录，最终必须验证证书受系统信任。

服务器部署验收使用合成英文按实时速度输入，验证识别、整句翻译和停止后的尾句处理。历史版本按短音频块提交的耗时数据不适用于当前整句缓冲逻辑；当前运行结果以重新验收为准。真实教室收音和物理 iPhone 仍需现场验证。

## 使用与边界

- 当前版本专用于现场英语 → 简体中文字幕；讲座模式不做说话人分离。
- 最新字幕在固定舞台内原位更新，页面不会随着句子增加而向下增长。历史记录单独打开回看，可导出全部双语内容；历史面板最多显示最近 200 句。
- 英文“正在收句”预览可以修订，不计入历史；中文按句提交。无标点文本达到 1200 字符或 220 词时，在音频窗口结束处处理以限制缓存；结束时保留尾句，未完句在历史与导出中标记。
- 中文默认 36px，底部 A＋可快速切换 36/42/48px；设置中可调整 28–52px 并记住设备偏好。专注模式收起英文，给中文留出更多阅读空间。单句特别长时只在字幕框内部滚动。
- 粒子背景与光晕响应收音，画布限帧且在后台停止绘制；设置中可关闭，系统减少动态效果偏好也会生效。
- 页面必须保持前台。代码会在页面隐藏时停止收音并提示重新开始，以避免手机切后台后悄悄漏录。添加到主屏幕不会获得原生 App 的后台权限。
- 页面会请求屏幕常亮；系统拒绝时请手动调整自动锁定。来电、系统音频切换和低电量场景需在实际 iPhone 上验收。
- 原文和译文通过 `textContent` 显示，不把识别内容当成 HTML。
- 音频只在进程内短暂缓存，不写文件。文字保存在当前页面内存，刷新/关闭会消失；请及时导出 Markdown。
- 网站公开使用，不要求账号或访问口令。前台收音仍需要浏览器的麦克风许可。
- 输入最多 1000 字符英文术语提示，辅助 Whisper 识别；当前 MarianMT 没有专用术语库约束。专业翻译质量需要真实讲座样本验证。
- 16 kHz / 16-bit 单声道音频约 115 MB/小时，另加网络开销；使用移动数据需考虑这一传输量。
- 默认仅允许一场讲座。处理队列过长会明确停止并提示降低模型大小，不静默丢弃中间音频。
- 模型推理在服务器进行；如果未来切换外部翻译 API，需另行配置并说明数据流向。当前默认使用本机 MarianMT，无外部按量 API 费用。

## 验收

1. 先确认 `/health` 为 `ready`。
2. 手机播放/现场输入清晰英文，观察音量条、英文原文、中文字幕和结束后的尾句。
3. 连续运行至少 30 分钟，观察字幕延迟是否累积、CPU/内存及手机耗电。
4. 使用全新浏览器会话验证无需登录，再分别测试拒绝麦克风权限、断网、切后台、锁屏和来电；恢复后应明确重新开始，已有文字可导出。
5. 自动测试使用可控的假识别/翻译引擎检查协议，不能代替真实模型和 iPhone 验收。

## 本地开发

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -e ".[dev,web]"
.\.venv\Scripts\python.exe -m pytest tests -q
node --test tests/pcm-worklet.test.cjs
```

真实推理另需 `[asr,mt]`、CPU PyTorch、`sacremoses` 和 `zhconv`。不要把 `tests.web_fixture` 假引擎部署到服务器。

## 源码来源

Upstream: https://github.com/XiaoMa-77/meeting-scribe，基线版本见 `.upstream-revision`。本目录新增网页、WebSocket 服务、协议测试和部署文件，保留原 CLI。
