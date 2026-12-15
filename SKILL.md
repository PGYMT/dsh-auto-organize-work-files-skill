---
name: auto-organize-work-files
version: 5.3
description: Use when writing, moving, renaming or deleting any file inside an enabled document workspace (currently only DSH工作台), and after any change in that workspace. Ask the target path before writing and verify after writing; run the rule lint after changing rules or another skill's output file names; keep the shared checklist in sync with its backup. Never operates on code repositories, $DSH_HOME, or unregistered workspaces.
---

# 工作文件自动整理（v5.3 · 流程版）

## 适用范围

- 本技能支持多工作区：每个工作区自带 .organize/rules.toml 与 AGENTS.md，互不影响。
- 哪些工作区启用，由 ~/.dsh/storages/auto-organize/registry.toml 决定（kind = documents 且 enabled = true）。
- 当前只启用「DSH工作台」一个工作区；其他工作区、代码仓库（含 .git）、DSH 运行数据（$DSH_HOME）一律不操作，先拒绝并说明。
- 所有命令必须带 --workspace，且该路径必须在注册表内；报告必须写明工作区路径。

## 去向铁律（plan 的判断顺序）

1. **本次显式声明** `--dest "<目标目录>"`：生产方自己说清去处，优先级最高；声明不合法就报错并退回规则。**更新已有文件时加 `--update`**：目标已有同名文件也算合法（就地更新），不加则仍按“目标已存在”拒绝。
2. **有主之树**：`[owned]` 按前缀匹配——条目本身或它下面的整棵子树都算有主，就地不动；旧区内置的 `00-模板与规范`、`99-待处理`、`08-网络资源` 仍兼容豁免。当前 `DSH工作台` 的有主树以它自己的 `rules.toml` 为准。
3. **名称规则**：按 rules.toml 匹配。
4. **兜底**：进 `rules.toml` 的 `general.inbox`（当前 `DSH工作台` 是 `待处理/收件箱/`）。

plan 与 check 走同一套判断，不存在“一边说合法、一边说要搬走”。

- v5.3 章节规则：`{chapter}` 先认文件名里的节号（19.1 → 第十九章），再认完整章节目录名，最后才认关键词；关键词并列也算判不准。判不出章节就进收件箱、把握度 low，不再拼空章节。
- 规则可写 `requires_dest = true`（当前 R-试卷）：目的地必须用 `--dest` 指定（学年学期/考试从文件名判不出），没给就进收件箱。
- `--dest` 和规则目标都会规范化后检查必须落在工作区内；盘符路径（D:/…）、UNC、`..`、隐藏目录一律拒绝。

## 结构规格（[[structure]]）

- 管什么：`[[structure]]` 表（在 `.organize/rules.toml`）只回答“这个文件待在当前位置合不合规”，不负责送去哪；去向仍按上面的去向铁律。当前 `DSH工作台` 的 `rules.toml` 已有多条，照它维护。
- 写什么：`path` 是目录模式，按 `/` 分段；`{名称}` 只代替一层非空目录名，其中 `{chapter}` 只认 `[chapters]` 的目录名。`files` 是“扩展名→允许所在子目录”，空串表示就在这一层；`dirs` 里的子目录整棵放行，支持 fnmatch 通配（如 `*解包`），内部不再逐文件检查。
- 三态：合规（ok）、覆盖但不合格式（bad）、未被任何结构条目覆盖（miss）。`plan` 的“规格”行按算出来的目标落点判：落点在有主之树里显示“有主之树（不设结构约束）”；不合规/未覆盖时 `plan` 退出码为 1，先修规则或改用 `--dest`，别照写。`lint` 用 `state="stay"` 的样本检查合规位置，并检查占位符重名、结构重复、规则目标没被结构覆盖（用一条样本文件真的过 `structure_eval`）。
- 放错的文件不会被结构规则悄悄搬走；先改 `rules.toml`，补齐 `samples.toml` 样本，再跑 `lint → selftest → check`。

## 五个动作

1. 写文件前先问路（plan），按它给的路径写；拿不准的进 `general.inbox`（当前为 `待处理/收件箱/`）。
2. 写完核对（check），出现“放错”当轮改正。
3. 要搬文件，先把核对结果给人看，人同意后才搬（apply）；搬了有日志、可 undo。
4. 要归档或免打扰一个目录，用 archive 盖 .archived，或放 .organize-ignore；不要靠改文件夹名。
5. 改了规则、结构规格或别处流程改了产出文件名，补样本后跑 lint 体检；联动清单用 `sync_checklist.py --apply` 比对并写回。

## 命令

Windows 用 `python`；Linux/WSL 用 `python3`。以下按 Windows 写。

问路（可选带显式声明）；更新已有文件时加 --update：

    python ~/.dsh/skills/auto-organize-work-files/scripts/organize.py plan --name "<文件名>" --dest "<目标目录>" --workspace "<工作区>"

    python ~/.dsh/skills/auto-organize-work-files/scripts/organize.py plan --name "<文件名>" --dest "<目标目录>" --update --workspace "<工作区>"

核对：

    python ~/.dsh/skills/auto-organize-work-files/scripts/organize.py check --workspace "<工作区>"

check 默认在 `<工作区>/.organize/reports/` 写一份 `.json` + `.md` 报告（保留最近 30 次）；加 `--no-report` 不写。报告分：待移动 / 冲突 / 拿不准 / 结构不合规 / 已在位；`已在位` 含“有主之树 + 结构合规 + 就地”。

规则体检（样本语料，查误判/争抢/拿不准）：

    python ~/.dsh/skills/auto-organize-work-files/scripts/organize.py lint --workspace "<工作区>"

演习搬运：

    python ~/.dsh/skills/auto-organize-work-files/scripts/organize.py apply --dry-run --workspace "<工作区>"

按报告搬运（需人工确认后）：

    python ~/.dsh/skills/auto-organize-work-files/scripts/organize.py apply --from-report "<报告.json>" --workspace "<工作区>"

撤回（默认最近一批；也可按批次号撤任意一批）：

    python ~/.dsh/skills/auto-organize-work-files/scripts/organize.py undo --workspace "<工作区>"

    python ~/.dsh/skills/auto-organize-work-files/scripts/organize.py undo --batch "<批次号>" --workspace "<工作区>"

apply 每搬一个文件就写一次 `.organize/journal/batches/<批次号>.json` 和 `last.json`，中途失败也能 `undo --batch`。

归档一个目录（写 `.archived` 标记，不删文件）：

    python ~/.dsh/skills/auto-organize-work-files/scripts/organize.py archive "<目录>" --reason "<原因>" --workspace "<工作区>"

自检与准入：

    python ~/.dsh/skills/auto-organize-work-files/scripts/organize.py selftest --workspace "<工作区>"

    python ~/.dsh/skills/auto-organize-work-files/scripts/organize.py validate --workspace "<工作区>"

    python ~/.dsh/skills/auto-organize-work-files/scripts/organize.py dsh-official --workspace "<工作区>"

样本语料在 <工作区>/.organize/samples.toml；规则新增或产出文件名变化时同步补一条。

## 联动清单（与教案技能共用）

- 权威：references/联动判断清单.md（本技能仓库）。
- 备份：教案技能的 references/联动判断清单.local.md。
- 比对：`scripts/sync_checklist.py --apply`，改任一边之前和之后各跑一次。默认只读本地权威源，不联网；只有显式加 `--url`（可省略地址，用 GitHub 默认地址）才读远端。不加 `--apply` 只预览，不写回。
- 结果：全同或只差条目才写回备份；同编号正文不同就停下报人；权威源读不到用备份。旧命令的 `--no-url` 仍可用，现在是默认行为。
- 退出码：0 ＝ 一致或已整合；1 ＝ 有冲突（停下报人）；2 ＝ 用法或备份读不到；3 ＝ 权威源读不到、已用本地备份（不算失败）。
- 同编号正文不同＝冲突，脚本默认停下；确认是权威源的正常更新后，加 --accept-authority 重跑即可采用。

## 技能文件与运行位置

- 权威源：独立仓库的本地克隆 D:/dsh-workspace/skill-repos/auto-organize。
- 运行入口：~/.dsh/skills/auto-organize-work-files，Windows 下是指向权威源的目录联接（Linux/WSL 为软链）。
- 只改权威源；运行入口由 scripts/skill_link.py 维护，不直接编辑。
- 自包含备份：scripts/skill_link.py backup 导出到 D:/dsh-workspace/skill-backups/。
- verify 除了查入口（目录联接或软链），还会检查项目级不得有同名实体副本（会抢在软链之前生效）。

## 禁止

- 不删除任何文件（`--prune-empty` 只删本次搬空的空目录）；整理脚本自身不覆盖、不搬运同名文件（冲突只报告）。生产方用 --update 声明更新时，覆盖由生产方自己完成。
- 不整理未登记的工作区、代码仓库、$DSH_HOME。
- 不绕过准入检查。

## 变更记录

| 版本 | 日期 | 改动摘要 |
|---|---|---|
| v5.3 | 2026-12-15 | 章节判定改「节号 → 章节目录名 → 关键词唯一命中」，判不准进收件箱不硬猜；`{chapter}` 只认 `[chapters]` 目录名、`dirs` 支持通配；`--dest` 加工作区包含检查；规则新增 `requires_dest`（R-试卷）；`check` 分出「结构不合规」并修正「已在位」计数；lint 覆盖检查用真实落点；`apply` 每步落盘、`undo --batch`；补 `tests/` |
| v5.2 | 2026-12-15 | 文档补齐 v5 引擎：写清 `[[structure]]` 结构规格、三态与 lint 样例、`[owned]` 前缀匹配；README 的兜底目录改看 `general.inbox`；命令表补 `archive`、`dsh-official`、`check --no-report`；`sync_checklist.py` 默认只读本地权威源（`--url` 才联网），文档写明 `--apply` 才写回 |
| v5.1 | 2026-11-11 | `plan` 的「规格」行改看目标落点（引擎提交，文档同步并入本版） |
| v5.0 | 2026-11-11 | 新增结构规格读表 `[[structure]]`、三态判断、`[owned]` 前缀匹配、lint 的 `state="stay"` 结构样例与交叉检查（引擎提交，文档同步并入本版） |
| v4.2 | 2026-10-11 | ①`plan` 新增 `--update`：声明更新已有文件时目标已存在也算合法，不再退回规则／收件箱；②`check` 对「目标＝源路径」不再计冲突，报告新增「已在位」；③lint 样本新增 `dest_exists`／`update` 两字段 |
| v4.1 | 2026-09-27 | ①文档写清 sync_checklist.py 的四种退出码（含 3 ＝ 权威源读不到、用了备份）；②新增 --accept-authority：确认权威源更新后可采用，避免备份永远无法更新；③skill_link.py verify 新增“项目级不得有同名实体副本”检查 |
| v4 | 2026-09-27 | 统一 resolve（显式声明 > 有主之树 > 名称规则 > 收件箱）；plan 新增 --dest；规则新增 exclude 与 [owned]；新增 lint 与样本语料；新增联动判断清单、sync_checklist.py、skill_link.py；权威源改为独立仓库 + 软链 |
| v3 | — | 流程版：plan / check / apply / undo / archive / selftest / validate |
