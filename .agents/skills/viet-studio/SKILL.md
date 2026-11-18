---
name: viet-studio
description: Bộ workflow Codex tiếng Việt cho dự án phần mềm và thiết kế. Dùng khi cần phối hợp thiết kế giao diện, motion, slide, báo cáo hoặc thực hiện một workflow kỹ thuật của agent-skills-v2.
---

# Viet Studio

Use the route that matches the deliverable. Each bundled guide owns its adjacent scripts, assets and references. Resolve example command paths relative to that guide and pass the actual project or input path explicitly. Existing project instructions, permissions, stack, visual identity and requested output govern the work. Read only the sections needed for this job.

## Design routes

| Deliverable | Start here | Combine with the existing design kit |
| --- | --- | --- |
| New screen or landing page | [UI craft](references/ui-craft/guide.md), with theme previews and Vietnamese font coverage | Use the existing brand palette and voice. Use design for logo/icon work, ui-styling for component implementation, and ui-ux-pro-max for a concrete interaction or chart choice. |
| Cinematic hero or scroll story | [UI craft](references/ui-craft/guide.md) for art direction, [motion craft](references/motion-craft/guide.md) for timing | Apply the scroll-craft depth and verification method below. If the installed scroll-craft is available, its hero-depth and verify references cover layered assets and browser capture. |
| Existing UI or motion issue | [UI audit](references/ui-audit/guide.md) or [motion craft](references/motion-craft/guide.md) | Use the current design system and compare the same view before and after. Use ui-ux-pro-max for keyboard, touch and chart behavior. |
| Design system or existing brand | [Design tokens](references/design-tokens/guide.md) | Map brand roles into design-system's primitive, semantic and component tokens. Use the installed brand and design resources for voice, logo, and identity deliverables. |
| Banner or campaign creative | [UI craft imagery](references/ui-craft/references/imagery-and-icons.md) | Use banner-design for platform dimensions and safe crop. Compose each format around its focal subject and check the type at actual display size. |
| Page starter | [Page templates](references/page-templates/guide.md) | Carry the project's ui-styling components and tokens into the selected layout. |
| Presentation | [Slide craft](references/slide-craft/guide.md) | Use slides for chart and layout choices and design-system for token reuse. Check the exported deck at presentation size. |
| Report or Vietnamese copy | [Report craft](references/report-craft/guide.md), [plain writing](references/plain-writing/guide.md) | Apply existing brand voice when supplied. |

Installed companion skills keep their own names. Look up the companion by name in the current Codex catalog, or alongside the resolved viet-studio folder for a linked installation. For example, scroll-craft/references/hero-depth.md covers contact points and clean plates, scroll-craft/references/verify.md covers sampling, and ui-styling/references/shadcn-accessibility.md covers component behavior. Resolve older examples written as `.claude/skills/<name>/...` against the actual companion directory and check that the helper exists before using it. The bundled guides and the design method below also work in projects without those companions. For a focused follow-up, the existing anatomy skill covers interactive technical figures, fixing-motion-performance diagnoses dropped frames, and fixing-accessibility covers keyboard and assistive technology.

### Art direction and motion review

For an expressive brief, identify the recognizable subject, what the viewer should see change, and which action follows. Give the composition a foreground and background with a purposeful overlap. Keep the silhouette and headline legible at the narrowest requested width. Pick assets with enough material detail to survive a close crop. If the focal idea is a process, show an actual change of state.

Draw the first, middle and final frames of the signature interaction before implementing the transitions. Give objects at different depths distinct movement while preserving contact points. Leave a readable hold at the payoff. Compose the phone frame independently and choose a stable reduced-motion frame that still explains the subject. Use this treatment where it serves the brief.

Capture the rendered entrance and sweep the interaction forward and back in a browser. Inspect the in-between frames, phone crop, final hold, reduced-motion view and primary action. For a “wow” review, name the most memorable visible frame, where the sense of depth or timing breaks, and what the smaller viewport loses. Separate what was seen from what was only inspected in code.

## Engineering routes

| Work | Guides |
| --- | --- |
| Define scope, understand code, implement a spec | [Shape idea](references/shape-idea/guide.md) · [Read codebase](references/read-codebase/guide.md) · [Plan and build](references/plan-and-build/guide.md) |
| Test, diagnose a failure, review a diff | [Test first](references/test-first/guide.md) · [Root cause](references/root-cause/guide.md) · [Review deep](references/review-deep/guide.md) |
| Refactor, change dependencies or improve speed | [Tidy code](references/tidy-code/guide.md) · [Upgrade dependencies](references/upgrade-deps/guide.md) · [Performance tuning](references/perf-tuning/guide.md) |
| Design APIs, databases or React features | [API contracts](references/api-contracts/guide.md) · [Database craft](references/db-craft/guide.md) · [React patterns](references/react-patterns/guide.md) |
| Harden application code, recover git or release | [Secure code](references/secure-code/guide.md) · [Git recovery](references/git-recover/guide.md) · [Ship safely](references/ship-safely/guide.md) |
| Create or evaluate an agent skill | [Skill forge](references/skill-forge/guide.md). For Codex use a named SKILL.md directory under .agents/skills, AGENTS.md for project instructions, and the dollar-prefixed skill name for explicit invocation. |

When an existing Codex specialty fits part of an engineering job, reuse it for that step. For example, pair the test-first guide with browser-testing-with-devtools for a browser regression, performance tuning with observability-and-instrumentation for a production measurement, or API contracts with deprecation-and-migration for an existing public endpoint. Use the project's own test and release commands. The review and release guides apply only within the requested scope.
