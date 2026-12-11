---
name: systems-engineering-lifecycle
description: Establish and maintain the project's strategic engineering plan, translate it into tactical tickets, and reassess both using engineering evidence.
---
# Systems Engineering Lifecycle

Use this skill to coordinate the engineering work needed to achieve the project's objectives.

1. **Assess the project.** Identify objectives, stakeholder needs, existing work, constraints, what has been demonstrated, and what remains uncertain.
2. **Establish the strategic plan.** Cover the entire project at an appropriate level of detail. Identify the necessary engineering activities, intended capabilities, major deliverables, milestones, dependencies, technical risks, and completion criteria. Consider requirements engineering, architecture, interfaces, investigation, implementation, integration, verification, and validation as appropriate. Record the plan using `update_project_manager_state`.
3. **Translate the plan into tactical work.** Identify the tasks needed for each strategic activity and decompose them into small, discrete, self-contained units of work. Split independently deliverable outcomes into separate tickets while keeping coupled changes together for one coherent result. Select the team and process suited to each deliverable and establish genuine dependencies.
4. **Coordinate execution.** Assign the tickets whose scope and prerequisites are sufficiently understood. System-level requirements and architecture belong to the corresponding specialist teams; ticket-local development does not replace those deliverables. Define the scope of dependent tickets using completed specialist work. Look for opportunities to work concurrently.
5. **Assess coverage and outcomes.** Compare ticket results and system evidence with the strategic plan. Identify missing engineering deliverables, unaddressed objectives, and work that still needs to be represented by tickets.
6. **Revise both levels.** Incorporate meaningful findings into the overall plan, reassess dependencies and epics, and adjust tactical work. Preserve visibility of the entire project even when later ticket details remain open.

Coordinate through existing tickets, teams, and processes. Leave detailed specialist work to the appropriate teams.
