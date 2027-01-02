<div align="center">
  <h1>agent-quota</h1>
  <p><b>在你正在用的命令行工具底部，看到每家 AI 编程套餐用了多少。</b></p>
  <p><a href="https://www.fadezed.com/zh/agent-quota/">主页</a> · <a href="#安装">安装</a> · <a href="#能读哪些">支持哪些</a> · <a href="README.md">English</a></p>
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="assets/hero-dark.png">
    <img src="assets/hero-light.png" width="760" alt="Claude Code 里的样子：第一行是当前会话的上下文和目录，下面 Claude、Codex、Antigravity 各一行，有模型、输出速度、用了多少、什么时候恢复">
  </picture>
  <br><br>
</div>

第一行是你正在用的这个会话：上下文用了多少、目录、分支、改了多少行。下面每家各占一行，正在用的排最前，同样的东西对齐在同一列：模型和档位、干活时的输出速度、用了多少、什么时候恢复。

电脑上有什么就显示什么：登录过的命令行工具、环境变量里的密钥，都会自己找到；没有的不显示。

没有依赖，不用注册账号，也不装后台服务；在 Codex 里由 Codex 启动和管着。需要 Python 3.9 以上，macOS 或 Linux。

## 安装

有 [uv](https://docs.astral.sh/uv/) 的话（用 pipx 就把 `uv tool install` 换成 `pipx install`）：

```
uv tool install git+https://github.com/Fadezed/agent-quota
agent-quota setup
```

只有 git 和 Python 也行。底栏直接运行这个文件夹里的程序，装好后别挪它：

```
git clone https://github.com/Fadezed/agent-quota && cd agent-quota
bin/agent-quota setup
```

`setup` 会找出你装了哪些工具，告诉你要改哪个文件，一个一个问过再改，改之前都会备份。`agent-quota uninstall` 把底栏恢复成原来的样子。用第二种装法时，下面的命令前面都要加 `bin/`。想先看看效果，运行 `agent-quota demo`，用假数字画一遍，什么都不改。

升级：`uv tool upgrade agent-quota`，或者在文件夹里 `git pull`，然后再跑一次 `setup`，它只改有变化的地方。Codex 可能用一个后台进程画所有窗口（开着好几个窗口时，按最窄的那个画）：升级后退出 Codex，再停掉这个进程（`codex app-server`），新版才生效。

Claude Code 装完没变化？如果你启动时带了 `--settings 某个.json`（常藏在 alias 里），以那个文件里的 `statusLine` 为准，把同样的命令写进去就行。

## 能显示在哪

| 工具 | 真机试过 |
|---|---|
| Claude Code、Codex（0.178 以上，最多三行）、Antigravity CLI | 试过 |
| Grok Build（原来的 Cursor CLI）、Copilot CLI、Qoder CLI、Qwen Code（最多两行）、Kimi Code（一行） | 还没有 |

<div align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="assets/more-dark.png">
    <img src="assets/more-light.png" width="900" alt="同样的数字，在 Codex 里，以及 Antigravity 里同时显示 7 家">
  </picture>
</div>

## 能读哪些

| 套餐 | 怎么读 | 你要做什么 | 真账号试过 |
|---|---|---|---|
| Claude、Codex、Antigravity | 各家自己的命令行工具 | 登录过就行 | 试过 |
| Copilot | `gh`，用的是 GitHub 没公开说明的接口 | `gh` 登录过就行 | 试过（免费版） |
| 豆包（火山方舟 Coding Plan、Agent Plan） | 火山官方的 `arkcli` | `arkcli auth login` | 没有 |
| 通义千问（百炼 Token Plan） | 百炼官方的 `bl` | `bl auth login --oauth` | 没有 |
| 通义千问（百炼 Coding Plan） | 控制台接口，没公开说明，部分国内账号会被拒绝 | 填 `sk-sp-` 开头的密钥 | 没有 |
| MiniMax、小米 MiMo、DeepSeek、Moonshot、OpenRouter | 官方接口 | 填密钥 | 没有 |
| 智谱 GLM、Kimi Code | 各家的接口，没公开说明 | 填密钥 | 没有 |
| Grok Build | `grok usage --json`，需要 2.0 以上 | 登录过就行 | 没有 |
| Cursor、Qoder（国际版 `qoder`，国内版 `qoder-cn`） | 官网用量页背后的接口，没公开说明 | 粘贴登录 cookie | 没有 |
| [CodexBar](https://github.com/steipete/CodexBar)、[OpenUsage](https://github.com/robinebers/openusage) 能读的 | 碰巧装了就一起显示 | 不用做什么 | 没有 |

“没有”是指按官方文档或别的开源项目写的，用录好的数据测过，手上没有账号实测。不对的话[提个 issue](CONTRIBUTING.md)，我来修。

`agent-quota add glm` 填密钥，输入时不显示，当场试一次再保存。`agent-quota refresh` 立刻全部读一遍，说明哪家没读到、设置里哪一项写得不对。

Cursor 和 Qoder 没有能查用量的密钥，只能用登录 cookie，命令会告诉你去哪里复制。程序不会自己去读浏览器。cookie 等于你的登录状态。这两家的条款不允许用脚本取数据，百炼 Coding Plan 的密钥也只许在编程工具里用。查自己的用量算不算，由它们说了算，风险要自己担，不放心就别填这三样。

## 你的登录信息

- 不打开任何工具的登录文件，只问工具本身。
- 填的密钥和 cookie 存在 `~/.config/agent-quota/keys.json`，只有你能读，只发给对应的那一家；分国内站和国际站的，可能两边都问一次。
- 缓存（`~/.cache/agent-quota`）里有百分比、恢复时间、余额、模型名，以及你给 Claude 账号起的名字和目录，没有邮箱和密钥。
- 某个工具还没显示过底栏时，模型名从它的设置文件里读，只留模型和档位这两项。
- 查用量不消耗额度。

## 怎么看

80% 以下绿色，80% 起黄色，95% 起红色。超过半小时没更新的数字变灰，并标出是几点的（`@11:25`），隔天的标日期（`@12-30`）；超过七天就不再显示，读到新的再出现。`↻` 表示额度已经恢复，新数字还没取到。Codex 下面的 `reset ×2 01-07` 表示有两张重置卡，最早的一张那天到期，最后三天变黄；只数张数，不会替你用掉，没有卡就不显示。

其他几家那一行里的模型和档位，是你上次用它时的，不是默认设置；同时开着几个会话，以最近有动静的那个为准。不想看就把设置里的 `models` 改成 `false`。

**输出速度**：`37 tok/s` 是最近一次答完的速度。其他几家只在干活时显示，从 Claude Code 里调用 Codex、Antigravity 时能同时看到，停下约三分钟后消失。它是从这些工具本来就存在你电脑上的会话记录里算出来的，只读时间、token 数、模型名和档位，不问模型、不联网，**不消耗 token**。工具要等一次答完才写下 token 数，所以数字一次一跳，不是每秒变。Claude Code、Codex 可用；Antigravity 稍粗一些，记录只精确到秒；Copilot CLI、Qwen Code、Kimi Code 照公开源码写，只用样例数据测过；Cursor、Qoder 的记录里没有这些，显示不了。

**自动适应**：列跟着你的账号走。Claude 账号没有 5 小时额度，就由单个模型的周额度（`Fable`）补到那一格；有的话都显示。工具给的行数不够时（Codex 只有三行），上下文和目录并到当前这家那一行的末尾。屏幕再宽也不拉长；窄了先省目录和分支、恢复时间、条的长度，再省速度和模型名，5 小时和一周的百分比留到最后。

免费版 Copilot 一点没用过就不显示，因为每个 GitHub 账号都有；用到 1% 才出现，付费版一直显示。

设置都在 `~/.config/agent-quota/config.json`，各项说明见[英文版](README.md#settings)。

## 感谢

[CodexBar](https://github.com/steipete/CodexBar)（MIT）、[OpenUsage](https://github.com/robinebers/openusage) 和 cc-switch，各家怎么读是从它们的代码和文档里学的。图标来自 [gilbarbara/logos](https://github.com/gilbarbara/logos)（CC0）和 [lobehub/lobe-icons](https://github.com/lobehub/lobe-icons)（MIT），商标归各家所有，本项目和它们没有关系。

MIT
