# Claude Code deep dive — capabilities, free equivalents, what to adopt

Research date: 2026-11-23. Primary sources: `code.claude.com/docs` (official),
`agentskills.io`, and the GitHub REST API for repository/licence facts.
Web search was unavailable (HTTP 402); all findings below came from direct fetches.

## 1. What Claude Code actually has now

### Core engine
- Terminal CLI, IDE extensions (VS Code/Cursor/JetBrains), Desktop app and Web.
- `CLAUDE.md` / `AGENTS.md` memory files plus **auto memory** that saves learnings
  across sessions without the user writing anything.
- Git-native workflow: stages changes, writes commits, branches and opens PRs.
- Composable CLI: `claude -p "..."`, pipes, CI, `--agents`, `--append-subagent-system-prompt`.
- Scheduling: cloud routines, desktop scheduled tasks, `/loop`.
- Remote Control, Dispatch, `claude --teleport`, Slack `@Claude`, Chrome debugging.

### Skills (the biggest portable idea)
`SKILL.md` = YAML frontmatter + Markdown instructions, directory name is the
command. Skills follow the **Agent Skills open standard** (`agentskills.io`),
so they work across tools. Key frontmatter fields:

| Field | Purpose |
|---|---|
| `name`, `description`, `when_to_use` | discovery and auto-invocation |
| `context: fork`, `agent`, `background` | run in a subagent context |
| `allowed-tools`, `disallowed-tools` | permission scoping |
| `model`, `effort` | per-skill model/effort override |
| `paths` | activate only for matching files |
| `hooks` | lifecycle hooks registered while the skill is active |
| `!`command`` | dynamic context injection (runs shell before Claude sees the skill) |
| `metadata`, `license` | open-standard extension fields |

Locations: managed settings → `~/.claude/skills/` → project `.claude/skills/` →
nested → plugin → claude.ai sync. Bundled skills include `/doctor`, `/code-review`,
`/batch`, `/debug`, `/loop`, `/run`, `/verify`, `/run-skill-generator`, `/claude-api`.
`/run` + `/verify` + a recorded `run-<name>` skill let a project follow a saved
launch/verify recipe instead of rediscovering it.

### Subagents
Markdown files with `name`, `description`, `tools`, `disallowedTools`, `model`,
`permissionMode`, `mcpServers`, `hooks`, `maxTurns`, `skills`, `memory`, `effort`,
`isolation: worktree`, `color`. Built-ins: Explore (read-only), Plan (read-only),
General-purpose, `claude`, statusline-setup, claude-code-guide, web-fetch.
They preserve context, enforce tool restrictions, route to cheaper models and
can run in isolated git worktrees.

### Hooks
40+ lifecycle events: `SessionStart`, `UserPromptSubmit`, `PreToolUse`,
`PermissionRequest`, `PostToolUse`, `PostToolUseFailure`, `SubagentStart/Stop`,
`TaskCreated/Completed`, `Stop`, `StopFailure`, `TeammateIdle`, `PreCompact`,
`SessionEnd`, `FileChanged`, `ConfigChange`, `Elicitation`, and more.
Handlers can be `command`, `http`, `mcp_tool`, `prompt` or `agent`; they can deny
or rewrite tool calls, and `PostToolUse` can auto-format or lint after edits.

### Agent teams (experimental)
`CLAUDE_CODE_EXPERIMENTAL_AGENT_TEAMS=1`. A lead session spawns teammates that
have **separate contexts**, a **shared task list** and a **mailbox**
(`~/.claude/teams/{team}/inboxes/{agent}.json`). Teammates self-claim unblocked
tasks, message each other directly, and can be individually steered. Quality
gates use `TeammateIdle` / `TaskCompleted` hooks (exit 2 = keep working).
This is the closest official analogue to the team the user asked for.

### Dynamic workflows
A JavaScript script (`agent()`, `pipeline()`, `parallel()`, `phase()`)
orchestrates dozens-to-hundreds of subagents in the background. Plans live in
code, not in the model's context; runs are **resumable**, agents auto-retry on
stall (up to 6 attempts), and results can be cross-checked adversarially.
`/deep-research` is the bundled example; `ultracode` triggers automatic workflows.

## 2. Free / reverse-engineered ecosystem (facts from GitHub API)

| Project | Stars | Licence | Relevance |
|---|---:|---|---|
| `milind-soni/OpenMausBot` | 27,013 | Apache-2.0 | Open Grok-bot alternative with a VM agents can use; agent/computer-use patterns |
| `AgriciDaniel/claude-obsidian` | 16,707 | MIT | Self-organising Obsidian second brain + knowledge graph; directly relevant to vault sync |
| `ParadevAI/Paradev` | 16,501 | MIT | Open Codex App/Conductor alternative; orchestrates parallel coding agents with your own subscriptions |
| `nexu-io/openmotion` | 15,561 | Apache-2.0 | Agentic video studio, 300+ Motion.md guides, 22 agents; skill-pack pattern |
| `HarnessMD/munder-difflin` | 9,700 | MIT | Local multi-provider agent harness / agent teams / custom worlds |
| `OpenCoworkAI/open-codesign` | 8,249 | MIT | BYOK, local-first, multi-model prompt→prototype/slides/PDF |
| `ZSeven-W/openpencil` | 7,330 | MIT | AI-native vector design with concurrent agent teams |
| `kalil0321/reverse-api-engineer` | 4,212 | MIT | Website → typed API client; works with Claude Code, Codex, Cursor, OpenCode |
| `alejandrobalderas/claude-code-from-source` | 3,017 | **none** | Architecture/patterns reverse-engineered from source maps |
| `NiazMorshed2007/reanimate` | 2,304 | MIT | Skill that reverse-engineers animation frame-by-frame and proves motion parity |
| `AIshihzong/awesome-reverse-engineer-anything` | 873 | CC0-1.0 | Curated REA case list incl. Clean-room and open-source alternatives |
| `ruvnet/open-claude-code` | 576 | MIT | "Nightly Claude Code CLI Decompile — Reverse Engineered & Rebuilt" |
| `T-Lab-CUHKSZ/claude-code` | 327 | **none** | Buildable research fork from reverse-engineered build system (Bun) |
| `senlindesign/taste-skill` | 515 | **none** | Skill: extract design tokens + rationale from any site |

### Safety / licensing boundary
- MIT/Apache/CC0 projects are safe to **study and reuse patterns from**, with
  attribution and their licence retained. Do **not** paste their code into `app/`.
- Repos with **no licence** are not licensed for reuse. Treat them as reading material only.
- Decompiled/rebuilt Claude Code binaries may breach the Anthropic terms of
  service and can carry malware or telemetry. **Do not install or run them.**
- We adopt **open standards and documented behaviour** (Agent Skills, MCP, hooks,
  subagent frontmatter, workflow shape), not proprietary source or keys.

## 3. Gap analysis: what this build is missing

Already present: 13-phase REA loop, ten inter-agent languages, free-service
registry, human gate, checkpoint ledger, project knowledge databases,
multi-member auto-selection, message bus, task board, handoffs.

Missing (highest value first):

1. **Skills registry with `SKILL.md` shape** — no reusable, on-demand procedure
   packages; the team re-derives the same workflows every round.
2. **Hooks / lifecycle gates** — no automatic policy on tool use, task completion
   or stop; nothing prevents a bad write or a premature "done".
3. **Subagent definitions** — roles exist as names only; no tool restrictions,
   model routing, worktree isolation or max-turn limits.
4. **Workflow engine** — the loop is sequential; no `parallel()`/`pipeline()`
   fan-out, resume, or adversarial cross-check of findings.
5. **Agent teams semantics** — no explicit lead/teammate mailbox and shared task
   claim protocol with file-locking-style safety.
6. **Auto memory + `/doctor`** — no cross-session learnings or self-checkup that
   reports and fixes setup problems.
7. **Recorded run/verify recipe** — builds succeed but the launch/check recipe is
   not saved as a reusable skill.

## 4. Concrete adoption plan (implemented in `app/`)

Add data-driven registries to `app/src/studio.js`, exposed in the UI:

- `SKILLS`: built-ins `doctor`, `verify`, `run`, `deep-research`, `code-review`,
  `reverse-api`, `taste-skill`, plus a project `run-<name>` recipe. Fields mirror
  Agent Skills: `name`, `description`, `when_to_use`, `context`, `allowedTools`,
  `model`, `paths`, `hooks`.
- `HOOKS`: events `PreToolUse`, `PostToolUse`, `TaskCompleted`, `Stop`,
  `SubagentStop`, `TeammateIdle`; handler types `command`, `http`, `mcp_tool`,
  `prompt`, `agent`; decisions allow/deny/rewrite with a reason.
- `SUBAGENT_TYPES`: `Explore` (read-only), `Plan` (read-only), `General-purpose`,
  `web-fetch`, each with `tools`, `model`, `permissionMode`, `maxTurns`,
  `isolation: worktree`.
- `WORKFLOWS`: script-shaped phases with `agent()`, `parallel()`, `pipeline()`,
  resume from saved results, stall retry and adversarial verification.
- `AGENT_TEAMS`: lead + teammates + shared task list + mailbox, self-claim and
  direct messaging, with `TeammateIdle`/`TaskCompleted` quality gates.
- `AUTO_MEMORY`: cross-session facts written to local state, surfaced in reports.
- `DOCTOR`: checks MCP wiring, provider/model health, free-service registry,
  broken links and build output; offers fixes.

## 5. Sources

- https://code.claude.com/docs/en/overview
- https://code.claude.com/docs/en/skills
- https://code.claude.com/docs/en/sub-agents
- https://code.claude.com/docs/en/hooks
- https://code.claude.com/docs/en/workflows
- https://code.claude.com/docs/en/agent-teams
- https://agentskills.io
- GitHub REST search API queries above (stars and licences as of 2026-11-23)
