# 开机即懂：上下文预热、链路分档、语速跟随、远程控制桥

这一批改动对应四条需求，全部落在 `butler/core/` 下，都能单独单测：

| 需求原话 | 落点 | 单测 |
| --- | --- | --- |
| 每次上传就启动，不用让 AI 从头思考烧 token | `agent_runtime/repo_context.py` + `scripts/install_git_hooks.py` | `tests/unit/test_repo_context.py` |
| 远程连接：eSIM / 手机热点 / 同一或不同 Wi-Fi，优先 wifi > 热点 > eSIM | `network/link_policy.py` | `tests/unit/test_link_policy.py` |
| 说话语速要跟已说话者一样 | `voice/speed_match.py` | `tests/unit/test_speed_match.py` |
| 手机上的「天翼云屏」（= 手机无障碍控制）→ Butler → 件机 → 回传 M35 | `remote/control_bridge.py` + `remote/ui_command.py` | `test_control_bridge.py` / `test_ui_command.py` |

---

## 1. 仓库上下文预热包

**问题**：Agent 每轮开工都要先 `ls`、`grep`、`cat` 一遍才敢动手，这部分"重新认识项目"的思考
每轮都烧一遍 token，而且随仓库变大而变贵。

**做法**：把"项目长什么样"预计算成一份小 Markdown（目录规模、入口、常用命令、测试位置、
README 标题），存到 `<repo>/.butler/context_pack.md`，指纹是 `git HEAD + .git/index mtime`。

* 指纹命中 → 直接读文件（毫秒级），注入 system prompt 尾部；
* 指纹变了（pull / merge / commit）→ 自动重建；
* 注入有预算：默认 3500 字符（约 1.5k token），宁短勿长，细节仍让 Agent 用 `grep` 精确看。

**"上传即启动"**：装上 git 钩子后，代码一落到工作区就重建包。

```bash
python3 scripts/install_git_hooks.py            # 装 post-merge / post-checkout
python3 scripts/install_git_hooks.py --check    # 看状态
python3 -m butler.core.agent_runtime.repo_context --rebuild --show
```

注意它不覆盖已有的用户钩子：目标文件里没有 `# butler-context-pack` 标记就跳过并提示。

接线点在 `butler_adapter.py::_build_system_prompt`，紧跟长期记忆（`MEMORY.md`）之后：

```python
from butler.core.agent_runtime.repo_context import repo_context_block
repo_section = repo_context_block()      # 失败一律返回 ""，不阻断主循环
```

和记忆系统的分工：**记忆记"发生过什么"，预热包记"东西在哪"**。前者靠 `memory_search` 召回，
后者靠指纹缓存，两者都不需要模型重新探索。

## 2. 链路分档

```python
from butler.core.network.link_policy import LinkTier, plan, tier_for

plan([LinkTier.ESIM, LinkTier.HOTSPOT, LinkTier.LAN_DIRECT]).summary()
# 'lan_direct（可用）：同网直连…；跳过：esim'
```

四档：`lan_direct` > `lan_relay` > `hotspot` > `esim`。`HARDWARE_CAPABILITIES` 里 ESIM 是 `False`——
M35 V2 板上没有 modem，`choose()` 会直接跳过它，而不是"连不上再报错"。改板后只动这张表。

`tier_for(device_ip, host_ip, on_hotspot)` 按 /24 判断同网；`same_subnet()` 对非法 IP 一律返回
False（宁可多绕一次中继，也别错判成直连）。固件侧 `firmware/main/link_policy.c` 是同一张优先级表
的 C 实现，两边断言对齐。

## 3. 语速跟随

```python
from butler.core.voice.speed_match import match, tts_kwargs

m = match("把这段对话的语速跟上来吧", 3.0)   # 12 字 / 3 秒 = 240 字/分
m.speed        # 1.0（基准 240 字/分）
tts_kwargs("把这段对话的语速跟上来吧", 3.0, engine="azure")   # {'rate': '+0%'}
```

基准：中文 240 字/分、英文 150 词/分；倍率夹在 0.75–1.35 并量化到 0.05。夹紧的理由很实在——
跟随是为了顺耳，不是为了复刻；对面激动时语速能到 400 字/分，照抄会听不清。

变速必须在主机侧做完（时间伸缩、保持音高），M35 只播成品 WAV：固件里做重采样会整体变调，
男声播成童声。

## 4. 远程控制桥

```python
from butler.core.remote.control_bridge import ControlBridge, sign

bridge = ControlBridge({"phone": "共享密钥"})
bridge.register("m35.record.start", lambda p: {"ok": True})

path = "/control/m35.record.start"
hdr = {"Authorization": f"BTL phone:1:{sign('共享密钥', 'POST', path, 'phone', 1)}"}
bridge.handle("POST", path, hdr).status      # 200
```

「天翼云屏」按用户口径 = **手机无障碍控制**：手机侧跑一个无障碍服务读屏、点屏，Butler 下发
`POST /control/phone.ui.<action>`，结果回传。动作白名单、坐标归一化、敏感词与敏感包拦截在
`remote/ui_command.py`，协议与落地方式见 [PHONE_UI_CONTROL.md](./PHONE_UI_CONTROL.md)。

设计要点：

* **不绑定载体**。桥只认 HTTP + 签名，入口换成 App、AutoX.js 脚本还是别的，都不用改代码。
* **只有白名单命令**。`DEFAULT_COMMANDS` 里没有的一律 404，且不回显输入；`register()` 拒绝
  未登记的命令名，防止悄悄长出后门。默认不提供任何 shell / 文件执行类命令。
* **签名沿用 M35 那套**：`Authorization: BTL <client>:<seq>:<hmac>`，签名串
  `METHOD\nPATH\nCLIENT\nSEQ\nSHA256(body)[:16]`，seq 必须严格递增（拒重放，返回 409），
  比较用 `hmac.compare_digest`。body 进签名，换内容不换签名会被拒。
* **异常收敛**：handler 抛异常只回 `{"err":"handler_failed"}`，不把内部路径或堆栈带给远端。

## 5. 还没做的

* 桥只到"命令分发"层。真接件机（桌面操作、adb、串口）需要各自写 handler 并挂上去，
  每接一个都要单独过一遍权限审查。
* 语速跟随目前只输出倍率，尚未接进具体 TTS 引擎的调用点（`voice_service.py` 里挑引擎时
  把 `tts_kwargs()` 的结果透传即可）。
* 预热包不含依赖图与调用关系，规模大的仓库仍建议配合 `grep` 精确定位。
