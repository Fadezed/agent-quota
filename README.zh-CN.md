<div align="center">
  <h1>agent-quota</h1>
  <p><b>在你正在用的命令行工具底部，看到每家 AI 编程套餐用了多少。</b></p>
  <p><a href="https://www.fadezed.com/zh/agent-quota/">主页</a> · <a href="#安装">安装</a> · <a href="#能读哪些">支持哪些</a> · <a href="README.md">English</a></p>
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="assets/hero-dark.png">
    <img src="assets/hero-light.png" width="760" alt="Claude Code 里的样子：上面是模型、上下文、目录，下面是 Claude、Codex、Antigravity 各用了多少、什么时候恢复">
  </picture>
  <br><br>
</div>

第一行是你正在用的工具：模型、上下文、目录。下面是你买的每一家：用了多少、什么时候恢复。打开 Codex，第一行就是 Codex；打开 Claude Code，第一行就是 Claude。数字是共用的，在哪个工具里都能看全；其他几家下面还写着你上次用的模型和档位。

电脑上有什么就显示什么：登录过的命令行工具、环境变量里的密钥，都会自己找到；没有的不显示。

没有依赖，没有常驻程序，不用注册账号。需要 Python 3.9 以上，macOS 或 Linux。

## 安装

```
git clone https://github.com/Fadezed/agent-quota && cd agent-quota
bin/agent-quota setup
```

`setup` 会找出你装了哪些工具，告诉你要改哪个文件，一个一个问过再改，改之前都会备份。`bin/agent-quota uninstall` 恢复成原来的样子。

Claude Code 装完没变化？如果你启动时带了 `--settings 某个.json`（常藏在 alias 里），以那个文件里的 `statusLine` 为准，把同样的命令写进去就行。

## 能显示在哪

| 工具 | 真机试过 |
|---|---|
| Claude Code、Codex（需要支持自定义状态栏的版本，试的是 0.180 alpha，最多三行）、Antigravity CLI | 试过 |
| Cursor CLI、Copilot CLI、Qoder CLI、Qwen Code（最多两行）、Kimi Code（一行） | 还没有 |

<div align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="assets/more-dark.png">
    <img src="assets/more-light.png" width="900" alt="同样的数字，在 Codex 里，以及 Antigravity 里同时显示 14 家">
  </picture>
</div>

## 能读哪些

| 套餐 | 怎么读 | 你要做什么 | 真账号试过 |
|---|---|---|---|
| Claude、Codex、Antigravity | 各家自己的命令行工具 | 登录过就行 | 试过 |
| Copilot | `gh` | `gh` 登录过就行 | 试过（免费版） |
| 豆包（火山方舟 Coding Plan、Agent Plan） | 火山官方的 `arkcli` | `arkcli auth login` | 没有 |
| 通义千问（百炼 Token Plan） | 百炼官方的 `bl` | `bl auth login --oauth` | 没有 |
| 通义千问（百炼 Coding Plan） | 控制台接口，部分国内账号会被拒绝 | 填 `sk-sp-` 开头的密钥 | 没有 |
| 智谱 GLM、Kimi、MiniMax、小米 MiMo、DeepSeek、Moonshot、OpenRouter | 各家的接口 | 填密钥 | 没有 |
| Cursor、Qoder（国际版 `qoder`，国内版 `qoder-cn`） | 官网用量页背后的接口 | 粘贴登录 cookie | 没有 |
| [CodexBar](https://github.com/steipete/CodexBar)、[OpenUsage](https://github.com/robinebers/openusage) 能读的 | 碰巧装了就一起显示 | 不用做什么 | 没有 |

“没有”是指按官方文档或别的开源项目写的，用录好的数据测过，手上没有账号实测。不对的话[提个 issue](CONTRIBUTING.md)，我来修。

`bin/agent-quota add glm` 填密钥，输入时不显示，当场试一次再保存。`bin/agent-quota refresh` 立刻全部读一遍，并说明哪家没读到。

Cursor 和 Qoder 没有能查用量的密钥，只能用登录 cookie，命令会告诉你去哪里复制。程序不会自己去读浏览器。cookie 等于你的登录状态，不放心就别填这两家。

## 你的登录信息

- 不打开任何工具的登录文件，只问工具本身。
- 填的密钥和 cookie 存在 `~/.config/agent-quota/keys.json`，只有你能读，只发给对应的那一家；分国内站和国际站的，可能两边都问一次。
- 缓存（`~/.cache/agent-quota`）里有百分比、恢复时间、余额、模型名，以及你给 Claude 账号起的名字和目录，没有邮箱和密钥。
- 某个工具还没显示过底栏时，模型名从它的设置文件里读，只留模型和档位这两项。
- 查用量不消耗额度。

## 怎么看

80% 以下绿色，80% 起黄色，95% 起红色。超过半小时没更新的数字变灰，并标出是几点的（`@ 11:25`）。`↻` 表示额度已经恢复，新数字还没取到。Codex 下面的 `reset ×2 01-07` 表示有两张重置卡，最早的一张那天到期，最后三天变黄；只数张数，不会替你用掉，没有卡就不显示。

每家下面的灰字（`GPT-6.2-Sol high`）是你上次用它时的模型和档位，不是默认设置；同时开着几个会话，以最近有动静的那个为准。下面没有空行时，接在第一行后面。窗口窄了会省掉它，额度照常显示。不想看就把设置里的 `models` 改成 `false`。

设置都在 `~/.config/agent-quota/config.json`，各项说明见[英文版](README.md#settings)。

## 感谢

[CodexBar](https://github.com/steipete/CodexBar)（MIT）、[OpenUsage](https://github.com/robinebers/openusage) 和 cc-switch，各家怎么读是从它们的代码和文档里学的。图标来自 [gilbarbara/logos](https://github.com/gilbarbara/logos)（CC0）和 [lobehub/lobe-icons](https://github.com/lobehub/lobe-icons)（MIT），商标归各家所有，本项目和它们没有关系。

MIT
