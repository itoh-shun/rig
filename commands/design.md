---
description: "rig/design — a design harness with UI/UX and accessibility built in. From a description it produces a specification, component specs, wireframes, and an accessibility plan, then vets them against UI/UX heuristics and WCAG. Given a URL it fetches the running screen with Playwright and audits it. With --refine it takes screens that already exist and proposes a tighter version — before/after rationale plus spacing, type, and icon specs — without editing them. With --rework it makes those changes in an isolated worktree, checks that every number, label and link survived, and shows re-captured before/after images; landing it stays your call. --ppt and --claudedesign add output formats."
argument-hint: "[a description, a screen URL, or with --refine a screen/path/URL, or with --rework a screen/path] [--url <url>] [--refine] [--rework] [--a11y-level A|AA|AAA] [--constraints <path>] [--ppt] [--claudedesign] [--plan] [--persona <name>]"
---

# rig/design — designing and auditing 🎨

**Start the `rig:engine` skill with the Skill tool first and follow its SKILL.md** (PARSE → RESOLVE → COMPOSE → RUN, context-minimal, facet ordering, knowledge-layer injection). This command is only the entry point; the engine lives in the skill and is not repeated here. It is the same engine dev uses, pointed at the design domain.

## Four modes

| What you pass | recipe | What happens |
|---|---|---|
| a description (the default) | `design` | produce the design artefacts, then vet them for UI/UX and accessibility in parallel |
| a URL, or `--url <url>` | `design-audit` | fetch the running screen with Playwright, then audit it for UI/UX and accessibility |
| `--refine` with a screen name, a source path, or a URL | `design-refine` | take stock of screens that already exist, propose a tighter version with before/after rationale and specs, then vet the proposal |
| `--rework` with a screen name or a source path | `design-rework` | take stock, then actually redesign the screen in an isolated worktree, check mechanically that its content is unchanged, and show re-captured before/after images |

`--rework` means **rework mode** (`design-rework`) and is decided first. `--refine` means **refine mode** (`design-refine`) and is decided next, so a URL given with it is the screen to refine rather than one to score. Otherwise a `http(s)://…` in the arguments, or `--url`, means **audit mode** (`design-audit`); anything else means **create mode** (`design`).

Then PARSE the following arguments:

```
$ARGUMENTS
```

With no arguments, ask in one line what is being designed — the feature, who it is for, which artefacts are needed — or which screen to audit, refine, or rework. When both `--refine` and `--rework` are given, run `--refine`: it is the one that changes nothing. Do not invent it.

## What it does

- **Create (the default)**: hands the description, audience, and artefact types to the `design` recipe. The procedure — settle the requirements, produce the artefacts, choose the output backend, vet in parallel — is in `facets/instructions/design-draft` and `design-vet`. The artefacts are a design specification, component specs, wireframes or mockups, and an accessibility plan. Accessibility is built in at design time rather than added later, vetted by `ux-reviewer` (usability) and `a11y-reviewer` (WCAG 2.2), and converged at the acceptance gate. **Ground everything in what exists, claim nothing extra, and mark what is unknown `[to be filled in]`.** Where the project declares constraints, they bind the artefacts rather than merely informing them, and a shipped sensor checks them before the review — but the sensor reads values and names, not prose, so "no violations" is never reported as "the constraints are met".
- **Audit (a URL)**: hands the URL to the `design-audit` recipe. The procedure — screenshot, DOM, and axe results through Playwright, then a parallel review — is in `facets/instructions/design-audit` and `design-vet`. Read-only, no side effects.
- **Refine (`--refine`)**: hands the screens to the `design-refine` recipe. Four goals, in `facets/knowledge/ui-refinement-principles`: consistency first (components, colours, states, hierarchy, alignment, borders, and gaps on a 4/8/12/16/24/32/48 scale), strengthen the system (variants, elevation, radius, shadows, interaction states, type scale, icon style), usability (Don Norman and Steve Krug), and delete aggressively. The fixes are rule-driven rather than judged by eye: `facets/knowledge/ui-refinement-passes` gives every rule a way to find it, the value to change it to, its exceptions, and a way to check it, and the work runs in four passes — spacing, corners and surfaces, icons, then type — where each pass is measured, changed to the decided value, and measured again until nothing is left but listed exceptions before the next one starts. One pass never mixes in another kind of fix, and swapping what a screen says or shows is proposed, never applied. The deliverables are before/after rationale for the major changes, updated spacing, type and icon specs, and the redesigned screens. **The project owns its values**: a scale it has already declared wins over the built-in one, and a difference is raised as a proposal. Removing a feature, changing a workflow, or changing a token across the system is likewise put to a person instead of being cut into work. **The findings are drawn on the screen itself**: the run starts from a capture — taken from a URL or Storybook, or an image you hand it — and `rig-wb design-markup` overlays dimension lines, corner circles, alignment guides and touch areas, one kind per image, as before / marked / after sets plus one HTML page whose numbers match the findings table. A mark is a shape and a symbol as well as a colour, values measured from an image are labelled approximate, and an after image that was drawn rather than re-captured is labelled a sketch. With no capture it asks for one instead of quietly reviewing the source alone. Nothing is edited; each approved slice goes to `/rig:go`. The procedure is in `facets/instructions/design-refine-audit`, `design-refine`, `design-refine-markup`, and `design-vet`.
- **Rework (`--rework`)**: hands the screens to the `design-rework` recipe — one instruction, carried through to a redesigned screen you can look at. It uses the same rules and the same first four passes as `--refine`, adds two more — colour, then charts and details (`facets/knowledge/ui-rework-passes`) — and applies them one pass at a time, measuring again after each. **The content is a contract**: `rig-wb design-content` compares the rendered HTML before and after — text, numbers and accessible names in reading order, headings, links, buttons, form fields, test ids — and any difference that was not declared with a reason fails the pass. What it cannot see (canvas, images, script-attached handlers, states nobody captured) is listed, not assumed. The project's own scale, tokens, components and brand colour win; a small named set of defaults is used only where a project has declared nothing, and no reference screen's look is copied. Both images are captures taken the same way; if the screen cannot be rendered, or there is no source to change, it stops and points at `--refine`. **Everything is written in a disposable worktree.** The run does not pause between steps, but it always stops before your working tree: `rig-wb wb accept` lands it when you say so, and `rig-wb wb discard` throws it away. The procedure is in `facets/instructions/design-refine-audit`, `design-rework-baseline`, `design-rework-apply`, `design-refine-markup`, and `design-vet`.

## Output backends (create mode; they combine)

- Default: a Markdown design document.
- `--ppt`: slides through the `powerpoint-server` MCP server, in addition.
- `--claudedesign`: generated through claude.ai's design feature (the `claude_design` MCP server), in addition. When that server is not connected, say so and continue with Markdown alone.

## Flags

- `--url <url>` — audit mode explicitly (a bare URL argument is detected anyway).
- `--refine` — refine mode: propose a tighter version of screens that already exist.
- `--rework` — rework mode: redesign screens that already exist, in an isolated worktree, and show the before/after images.
- `--a11y-level A|AA|AAA` — the WCAG level to aim at. AA by default.
- `--constraints <path>` — the project's machine-readable design constraints: tokens, the component inventory, and prohibited expressions. Defaults to `<repo>/.claude/design-constraints.json`; the schema and a blank template are in `skills/engine/manifests/`. When the file exists, what it declares binds generation and is checked mechanically before the review. When it does not, the run reports that constraints were not checked — it does not report them as satisfied. The rules are in `facets/policies/design-constraint-rules`.
- `--ppt` / `--claudedesign` — extra output backends, in create mode.
- `--persona <name>` — add a custom reviewer to the vetting fan-out (as everywhere in the engine).
- `--plan` — present the composed harness and stop (as everywhere in the engine). A dry run.

## Examples

```
/rig:design a login screen for general users, with a spec and component specs
/rig:design wireframes and an accessibility plan for the settings page --a11y-level AA --ppt
/rig:design https://example.com/login                                      # audit a URL
/rig:design --url https://staging.example.com/signup --a11y-level AAA
/rig:design --refine the inventory list and detail screens                 # refine what exists
/rig:design --refine ui/src/features/orders                                 # refine from source
/rig:design --refine ./captures/order-list.png                              # mark up a capture
/rig:design --rework the inventory list screen                              # redesign it and show before/after
/rig:design --rework ui/src/features/orders --constraints design.json       # to the project's own values
/rig:design the dashboard --plan                                           # dry run
```

## run-continuity (SKILL.md §6)

While a RUN is active, restate this run-status header as a single line at the top of every turn. Do not drop it right after an interruption, a question, or tool output — the visibility is the evidence that the harness is driving:

```
▸ rig | recipe: <name[tier]|ad-hoc> | step: <id> (<n>/<N>) | gate: <none|pending|passed|REJECT> | backend: <manual|workflow> | mode: <gated|autonomous>
```

Exception (SKILL.md §6 ①): a turn woken only by a `<task-notification>` whose status is `completed` and whose result is only the harness's already-delivered sentence (the report was delivered to you as a message and is not repeated) gets no header and no narration; a result that merely quotes that sentence is not exempt, and a `failed`, `killed` or `stopped` notification never is.
