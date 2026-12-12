# antigravity-mechrevo-rgb

一个用于 **Google Antigravity** 的硬件 RGB 灯光联动插件，专为 **机械革命（MECHREVO）/ 同方（Tongfang）** 笔记本设计（零第三方 Python 依赖，免替换驱动，Windows 原生 `hid.dll` 直连）。

## 核心特性

1. **单键 RGB 字母打字机循环**（`ITE 8291`, `VID_048D & PID_600B`）
   - 每个 Antigravity 状态对应专属单词，严格按 **每字母单独亮起 1 秒后熄灭并切换下一字母 → 全部显示完后熄灭 1 秒 → 所有字母集体亮起 5 秒 → 熄灭 1 秒** 循环展示，状态切换时毫秒级响应。
2. **顶排 20 键 Timer 实时倒计时进度条**（`Esc` → `End`）
   - 自动捕获 Antigravity 的 `schedule` 定时器；
   - 顶排 20 颗键从左到右等比推进（**霓虹青 → 紫罗兰 → 琥珀金**），到点时整行青白闪烁提示唤醒；
   - 同时存在多个 Timer 时，自动追踪**最快会触发的那一个**。
3. **底部海岸灯带状态同步**（`ITE 8233`, `VID_048D & PID_7001`）
   - 使用 `0x22 + save=1` 硬件动画协议（呼吸 / 弹跳 / 跑马灯 / 波浪 / 扫描），零 CPU 占用。
4. **多对话焦点隔离**
   - 按 `conversationId` 独立维护每个对话的状态与 Timers，自动跟随你当前正在交互的对话；后台其他对话或子 Agent 运行时不会抢占灯光。

---

## 状态灯效映射

| Antigravity 状态 | 键盘打字单词 | 底部海岸灯带 |
| :--- | :--- | :--- |
| 开启对话（`SessionStart`） | `GEMINI`（霓虹青） | 宝石紫呼吸 |
| AI 思考中（`PreInvocation`） | `THINK`（Obsidian 亮紫） | 霓虹紫弹跳 |
| 执行命令 / 工作流 / Colab 代码（`run_command` / `run_workflow` / `run_colab_*`） | `RUN`（赛博青） | 赛博青跑马灯 |
| 读取文件 / 检索资源（`read_file` / `read_resource`） | `READ`（天青蓝） | 天青蓝呼吸 |
| 派发 / 协同子 Agent（`invoke_subagent` / `send_message` / `swarm`） | `AGENT`（品红紫） | 品红紫波浪 |
| 写/改代码（`edit_file` / `write_file`） | `CODE`（翡翠绿） | 翡翠绿波浪 |
| 联网搜索 / 浏览器（`search_web` / `browser`） | `WEB`（星光靛蓝） | 靛蓝扫描 |
| 等待 Timer 唤醒（有活跃定时器） | `WAIT`（琥珀金）+ 顶排 20 键进度条 | 宝石紫慢呼吸 |
| 回答完成 / 待机键入（`Stop`） | `GEMINI`（霓虹青） | 宝石紫呼吸 |

---

## 支持硬件

* **已实测机型**：机械革命 耀世系列（`MECHREVO YAOSHI Series`, 同方模具 `X6AR55xY`）
* **理论兼容**：采用同款 USB HID 灯控芯片的机械革命 / 同方 / XMG / TUXEDO / PCSpecialist 笔记本：
  * 键盘控制器：`VID_048D & PID_600B`（ITE 8291 rev 0.03）
  * 机身灯带控制器：`VID_048D & PID_7001`（ITE 8233）
* **环境要求**：Windows 10 / 11 + Python 3（无需 `pip install` 任何第三方包）

> **提示**：请在机械革命控制中心中将键盘和海岸灯带设为**静态常亮**（不要开启软件动态彩虹或神光同步），避免控制中心后台帧推送覆盖插件灯效。

---

## 安装方法

在 PowerShell 中直接克隆到 Antigravity 的全局插件目录即可：

```powershell
git clone https://github.com/1417573837/antigravity-mechrevo-rgb.git "$env:USERPROFILE\.gemini\config\plugins\antigravity-mechrevo-rgb"
```

安装完成后，打开 Antigravity 的 **Customizations / Plugins** 面板即可看到 `antigravity-mechrevo-rgb` 插件并一键启用/禁用。

---

## 手动测试与常用命令

```powershell
# 前台预览 15 秒顶排 20 键 Timer 进度条 + WAIT 打字（跑完自动退出）
python "$env:USERPROFILE\.gemini\config\plugins\antigravity-mechrevo-rgb\scripts\rgb_daemon.py" --test 15

# 优雅停止后台灯光守护进程
python "$env:USERPROFILE\.gemini\config\plugins\antigravity-mechrevo-rgb\scripts\rgb_hook.py" stop_daemon
```

## 自定义配色、单词与键位

编辑 `scripts/rgb_daemon.py` 顶部的两个配置即可：
* `SCENES`：自定义每个状态的拼写单词、字母 RGB 颜色及海岸灯带动画模式；
* `KEYMAP` / `BAR_COLS`：如果其他同方模具的按键列号有偏移，直接微调这里的 `(row, col)` 映射。
