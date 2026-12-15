# dsh-auto-organize-work-files-skill

`DSH工作台` 工作区的自动整理 Skill（v5.3，2026-12-15）。

规则不写死在脚本里，由工作区自己的 `.organize/rules.toml` 决定；脚本默认**只核对、不搬运**；归档/免打扰靠标记文件；拿不准的进收件箱。

## 去向铁律（判断顺序）

1. **本次显式声明** `--dest "<目标目录>"`：生产方说清去处，优先级最高；声明不合法就报错并退回规则。更新已有文件时加 `--update`，目标已有同名文件也算合法。
2. **有主之树**：`[owned]` 按前缀匹配——条目本身或它下面的整棵子树都算有主，就地不动；旧区内置的 `00-模板与规范`、`99-待处理`、`08-网络资源` 仍兼容豁免。当前 `DSH工作台` 的有主树看它自己的 `rules.toml`。
3. **名称规则**：按 `rules.toml` 匹配。
4. **兜底**：进 `rules.toml` 的 `general.inbox`（当前是 `待处理/收件箱/`）。

`plan` 与 `check` 走同一套判断，不会出现“一边说合法、一边说要搬”。

章节规则（v5.3）：`{chapter}` 先认文件名里的节号（如 19.1），再认完整章节目录名，最后才认关键词；关键词并列也判为“判不准”，一律进收件箱、把握度 low，不再硬猜或拼出空章节。文件名带路径分隔符的直接拒绝。规则可以写 `requires_dest = true`（如 R-试卷）：这类目的地必须用 `--dest` 指定，没给就进收件箱。`--dest` 与规则目标都在规范化后检查必须落在工作区内（盘符、UNC、.. 都会被拒）。

## 结构规格（`[[structure]]`）

`[[structure]]` 只判断“文件待在当前位置合不合规”，不负责决定去哪。`path` 按 `/` 分段，`{名称}` 只代替一层非空目录名（`{chapter}` 只认 `[chapters]` 的目录名）；`files` 是“扩展名→允许所在子目录”（空串＝就在这一层）；`dirs` 是整棵放行的子目录，支持 fnmatch 通配（如 `*解包`）。`plan` 的“规格”行看目标落点，结果分合规 / 不合规 / 未覆盖；落在有主之树里显示“有主之树（不设结构约束）”，不报未覆盖。若落点不合规/未覆盖，`plan` 的退出码为 1。`lint` 用 `state="stay"` 的样本检查合规位置，并查占位符重名、结构重复、规则目标未覆盖——覆盖检查现在拿一条样本文件真的过一遍 `structure_eval`（`requires_dest` 规则除外）。放错文件不会被静默搬走：先改 `rules.toml`，补 `samples.toml` 样本，再跑 `lint → selftest → check`。完整写法见 `SKILL.md` 的“结构规格”一节。

## 五个动作

1. 写文件前先问路（plan），按算出的路径写；拿不准的进 `general.inbox`（当前为 `待处理/收件箱/`）。
2. 写完核对（check），出现“放错”当轮改正。
3. 要搬文件，先把核对结果给人看，人同意后才搬（apply）；搬了有日志、可 undo。
4. 要归档或免打扰一个目录，盖 `.archived` 或放 `.organize-ignore` 标记。
5. 改了规则、或别处流程改了产出文件名，跑 lint 体检；联动清单用 sync_checklist.py 比对。

`check` 的分类（v5.3）：待移动 / 冲突 / 拿不准（没有可用的名称规则）/ 结构不合规（结构规格 bad，又没有规则能送走）/ 已在位。报告首行给各类数量，结构不合规单独成节并写明理由；`已在位` = 有主之树 + 结构合规 + 就地，不再只算那一种少见的就地分支。

## 适用范围（多工作区）

- 哪些工作区启用，由 `~/.dsh/storages/auto-organize/registry.toml` 决定（`kind = documents` 且 `enabled = true`）。
- 代码仓库（含 `.git`）、DSH 运行数据（`$DSH_HOME`）、未登记的工作区一律拒绝。
- 每个工作区各有一份 `.organize/rules.toml` 和 `AGENTS.md`，互不影响。
- 工作区可另建 `.organize/samples.toml` 作规则体检语料。

## 命令

问路（可选带显式声明）；更新已有文件时加 --update：

    python scripts/organize.py plan --name "<文件名>" --dest "<目标目录>" --workspace "<工作区>"

    python scripts/organize.py plan --name "<文件名>" --dest "<目标目录>" --update --workspace "<工作区>"

核对：

    python scripts/organize.py check --workspace "<工作区>"

规则体检（样本语料，查误判/争抢/拿不准）：

    python scripts/organize.py lint --workspace "<工作区>"

演习搬运：

    python scripts/organize.py apply --dry-run --workspace "<工作区>"

按报告搬运（人工确认后）：

    python scripts/organize.py apply --from-report "<报告.json>" --workspace "<工作区>"

撤回（默认撤最近一批；也可按 apply 打印的批次号撤任意一批）：

    python scripts/organize.py undo --workspace "<工作区>"

    python scripts/organize.py undo --batch "<批次号>" --workspace "<工作区>"

`apply` 每搬一个文件就把批次记录写进 `.organize/journal/batches/<批次号>.json`；中途失败也能用 `undo --batch` 撤回已搬的部分。

归档一个目录：

    python scripts/organize.py archive "<目录>" --reason "<原因>" --workspace "<工作区>"

自检 / 准入 / DSH 官方名对照：

    python scripts/organize.py selftest --workspace "<工作区>"

    python scripts/organize.py validate --workspace "<工作区>"

    python scripts/organize.py dsh-official --workspace "<工作区>"

## 测试（v5.3 起）

    python -m unittest discover -s tests -v

测试全部在临时目录里跑，不碰真实工作区；覆盖章节判定、结构通配、路径越界、规则结构覆盖、报告分类、搬运中途失败后的撤回。

## 联动判断清单（与教案技能共用）

- 权威源：`references/联动判断清单.md`（本仓库）。
- 本地备份：教案技能的 `references/联动判断清单.local.md`，由 `scripts/sync_checklist.py` 生成，禁止手改。
- 比对：`python scripts/sync_checklist.py --apply`。默认只读本地权威源，不联网；只有显式加 `--url`（可省略地址，用 GitHub 默认地址）才读远端。不加 `--apply` 只预览，不写回。全同或只差条目才写回备份；同编号正文不同＝冲突，停下报人；权威源读不到＝用本地备份。旧命令的 `--no-url` 仍可用，现在是默认行为。
- 退出码：0 ＝ 一致或已整合；1 ＝ 有冲突；2 ＝ 用法或备份读不到；3 ＝ 权威源读不到、已用本地备份（不算失败）。
- 同编号正文不同＝冲突，默认停下；确认是权威源的正常更新后，加 `--accept-authority` 重跑即可采用。

## 权威源与运行入口

- 权威源：`D:/dsh-workspace/skill-repos/auto-organize`（本仓库的本地克隆），技能内容只在这里改。
- 运行入口：`~/.dsh/skills/auto-organize-work-files`，Windows 下是指向权威源的目录联接（Linux/WSL 为软链）。
- 维护：`python scripts/skill_link.py link|verify|backup|restore`（`--only <技能名>` 可只处理一个）。
- verify 会检查项目级不得有同名实体副本（`--shadow-root` 默认 D:/dsh-workspace）；实体副本会抢在用户级软链之前生效。

## 目录结构

```text
.
├── SKILL.md                  # Skill 主文件（流程版 v5.3）
├── references/
│   └── 联动判断清单.md        # 与教案技能共用的权威清单
├── scripts/
│   ├── organize.py           # 引擎（v5.3）
│   ├── rules.example.toml    # 新工作区规则模板
│   ├── sync_checklist.py     # 联动清单比对与整合
│   └── skill_link.py         # 入口维护与自包含备份
├── tests/
│   └── test_organize.py      # v5.3 回归测试（临时目录，不碰真实工作区）
└── README.md                 # 本说明
```

## 安全边界

- 不删除任何文件；整理脚本自身不覆盖、不搬运同名文件（冲突只报告）；生产方用 --update 声明的更新由生产方自己覆盖。
- 一次只处理一个工作区；目标路径必须落在该工作区内。
- 跳过清单（遍历阶段生效）：以 `.` 开头的目录/文件、`node_modules`、`__pycache__`、`vendor`、`*.dist-info`、`*.libs`、`*.pyc`、`*.tmp`、符号链接，以及 `AGENTS.md`/`CLAUDE.md` 等 DSH 说明文件。
- `apply` 默认关闭，必须显式调用并按报告点名搬运。
