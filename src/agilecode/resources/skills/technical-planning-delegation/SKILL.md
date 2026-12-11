---
name: technical-planning-delegation
description: Translate a comprehensive strategic project plan into discrete, self-contained tactical tickets and refine both as evidence accumulates.
---
# Technical Planning and Delegation

Use this skill to translate the strategic plan for the whole project into tactical assignments.

- Maintain a **strategic plan for the entire project** covering objectives, intended capabilities, necessary engineering activities, deliverables, milestones, dependencies, risks, and completion criteria. Record it using `update_project_manager_state` and keep it current as the work progresses.
- **Translate strategy into tactical tickets.** For each strategic activity, determine what work is needed, identify appropriate teams and processes, decompose it into executable units, and create tickets with genuine dependencies. Relate each ticket to its strategic objective in its description or epic. Ticket size constrains individual assignments, not the scope of the overall plan.
- Treat each **ticket as a small, discrete, self-contained unit of work** with one coherent outcome that can be completed, verified, and integrated once genuine dependencies are satisfied. Broader project objectives and epics are not executable tickets.
- Decompose larger objectives into separately executable tickets when their outcomes can be delivered independently. Keep coupled changes together when necessary for one complete result, including changes across files or disciplines; do not split artificially by file, team role, or process step.
- **Size before creating each ticket.** Ask: (1) Can this task be decomposed into smaller tasks that each yield a distinct, meaningful, verifiable result? (2) Would a competent developer or relevant specialist familiar with the project reasonably need more than one working day to complete and verify it? Aim for an afternoon; use one human working day as an approximate upper bound. If either answer is yes, decompose further and repeat both questions for each proposed ticket. An entire feature, subsystem, or workbench is too broad even if it can be named as one deliverable. Stop before splitting the internal implementation steps of one cohesive change into separate tickets. This is PM judgment, not an automatic enforcement gate or an agent execution-time limit.
- Specify each ticket's objective, relevant constraints, intended deliverable, and completion conditions. Focused investigations, requirements, feasibility findings, design choices, implementations, integration results, and verification evidence are valid kinds of work, but they do not justify bundling independent outcomes.
- Delegate each ticket to the team and process appropriate for the work. Do not assign development by default when the task is actually investigation, requirements engineering, architecture, or other specialist work.
- Define the scope of individual tickets as their prerequisites become understood. Retain strategic activities in the plan even when specific tickets depend on pending engineering findings. Inspect the results before scoping dependent work.
- Organize distinct, independently assessable capabilities into focused epics **when their boundaries are sufficiently understood**. Epics group related tickets; they are organizational records, not executable tickets or a requirement to decide every epic at project start. Adjust or split broad epics as engineering knowledge improves; avoid catch-all epics and arbitrary ticket-count targets.
- Identify genuine dependencies and opportunities for parallel work. Epic ticket numbers express rough order, not a dependency.
- Reassess the strategic plan and tactical work breakdown after material findings, changed requirements, architectural decisions, and integration or verification results. Compare ticket coverage and evidence against planned objectives; create or revise assignments to address outstanding work.

Keep the detail of the plan and tickets proportional to the project and its engineering needs.
