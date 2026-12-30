// Help: a guide for people new to Anant. The parts for the person's own permissions come first and open;
// the rest stay folded below, then a glossary of the terms Anant uses.
anant.ui.register("anant-help", __("Help"), (page) => {
	const link = (route, label) => `<a href="/desk/${route}">${anant.esc(label)}</a>`;
	const steps = (items) => `<ol class="anant-help-steps">${items.map((s) => `<li>${s}</li>`).join("")}</ol>`;

	// Each guide: who it is for (permissions), a one-line purpose and its steps. Steps are written with
	// __() so they translate; screen names link to the screen.
	const GUIDES = [
		{
			key: "work",
			title: __("Task Execution"),
			access: ["WORK"],
			lead: __("For Task Owners and Contributors assigned to tasks."),
			steps: () => [
				__("Open {0}. It lists your assigned tasks, items requiring your action, and your open requests.", [link("anant-my-work", __("My Work"))]),
				__("Select a task to open its details. The buttons show the workflow steps available to you, for example Start, and Submit for Review once the work is complete."),
				__("In the task details you can attach files and add comments. Type @ in a comment to mention a user who has access to the task; they are notified."),
				__("If the task is returned, the reason is shown as Amendment Remarks. Complete the amendments and resubmit the task."),
				__("Use Request Collaboration to involve another user. You may offer part of your work share; Anant asks for confirmation before it is transferred."),
				__("Use Deadline Extension to propose a revised due date with a justification. Your project manager approves the request."),
				__("Use Exit Task to be released from a task. Complete the exit checklist; a project manager approves the request, and any work share you received reverts to its original holder."),
				__("After final approval, close the task with the last workflow step."),
			],
		},
		{
			key: "review",
			title: __("Review and Approval"),
			access: ["REVIEW"],
			lead: __("For reviewers who evaluate submitted work at a review level of the workflow."),
			steps: () => [
				__("Open {0}. It lists the tasks pending at the review levels assigned to your role.", [link("anant-review-queue", __("Review Queue"))]),
				__("Open a row to see the submission remarks and the files attached to the task."),
				__("Examine the task, its attachments and the submission remarks, then recommend, approve or return it for amendment with specific remarks."),
				__("Separation of duties applies: you cannot review a task you are assigned to, and you can act at only one level of a review round."),
				__("Before an absence, use Out of Office to nominate a delegate for your reviews and approvals."),
			],
		},
		{
			key: "decide",
			title: __("Project Management"),
			access: ["DECIDE"],
			lead: __("For project managers who assign work, take final decisions and approve requests."),
			steps: () => [
				__("Create a task and assign a Task Owner. The Task Owner is notified automatically."),
				__("Monitor progress on the {0}: tasks by status, workload by user, and bulk actions.", [link("anant-team-board", __("Team Board"))]),
				__("Decide requests in {0}: deadline extensions, task handovers, task exits and collaboration with users outside the project.", [link("anant-approvals", __("Approvals"))]),
				__("To approve several requests together, select them in Approvals and choose Approve Selected. Requests that need a new Task Owner or exceed a rule limit are decided individually."),
				__("Gantt View and Calendar View, in the menu of the Team Board, show the tasks of the selected project on the standard schedule."),
				__("Use Task Handover to transfer a task to a new Task Owner. The transfer takes effect when the new owner accepts."),
				__("Only assigned users can start or submit a task. Project managers who are not assigned to it cannot do so on their behalf."),
				__("Analyse performance in the reports: {0}, {1}, {2} and {3}. Reports can be exported, printed or scheduled by email.", [link("query-report/Anant Task Delivery", __("Task Delivery")), link("query-report/Anant Project Summary", __("Project Summary")), link("query-report/Anant Inspection Results", __("Inspection Results")), link("query-report/Anant Time in State", __("Time in State"))]),
			],
		},
		{
			key: "inspect",
			title: __("Quality and Safety Inspections"),
			access: ["QUALITY", "SAFETY", "MANAGE_QUALITY", "MANAGE_SAFETY"],
			lead: __("For inspectors who assess tasks against the inspection points of a template."),
			steps: () => [
				__("Open {0} or {1}. Inspections that are due or overdue are listed first.", [link("anant-quality-inspections", __("Quality Inspections")), link("anant-safety-inspections", __("Safety Inspections"))]),
				__("Record the result of each inspection point, attach photographs where required, and complete the inspection. A certificate is then available to print."),
				__("If an inspection fails, raise a corrective action and re-inspect once the corrective measures are closed."),
				__("A safety inspector can issue a Stop Work Order. It is lifted only when a safety re-inspection is passed."),
				__("Managers can reassign, postpone or waive an inspection. A reason is mandatory for postponement and waiver."),
				__("Your company may withhold the inspector's identity from assigned users (blind audit)."),
			],
		},
		{
			key: "setup",
			title: __("Configuration"),
			access: ["SETUP"],
			lead: __("For administrators who configure Anant for the company."),
			steps: () => [
				__("Design the Task workflow in Workflow Builder and assign a Status Category to each state (To Do, Working, Review, Final Decision, Inspections, Amendment Required, Done or Cancelled)."),
				__("Activate the workflow in {0} under Workflows. The page lists states without a category and transitions that cannot run on this site.", [link("anant-settings", __("Anant Settings"))]),
				__("Assign Anant permissions to your roles in Role Permission Manager, for example Decide on Anant Review Round. Anant checks permissions rather than role names, so custom roles are supported."),
				__("Inspection templates are Quality Inspection Templates classified as Quality or Safety for Anant. Service levels are defined in Service Level Agreement."),
				__("Under Features, Task Reminders enables a reminder on the due date and another on the day after it."),
				__("Anant Settings also contains the feature switches, the exit checklist, company-specific settings (Companies tab) and links to the standard screens (Connections tab)."),
			],
		},
	];
	const WORDS = [
		[__("Task Owner"), __("The user accountable for a task. Every task has exactly one.")],
		[__("Contributor"), __("An additional user assigned to a task with a share of the work.")],
		[__("Work Share"), __("The percentage of a task's work allocated to each assigned user. The shares of a task total 100%.")],
		[__("Assigned Users"), __("The Task Owner and the Contributors of a task.")],
		[__("Status Category"), __("How Anant interprets a workflow state. It is set on each state in Workflow Builder.")],
		[__("Review Round"), __("One complete review cycle. A task that is returned and resubmitted starts a new round.")],
		[__("Amendment Remarks"), __("The reason recorded when work is returned, visible to the assigned users.")],
		[__("SLA"), __("Service Level Agreement: the time within which a review or request must be completed.")],
		[__("Task Handover"), __("The transfer of a task to a new Task Owner, initiated by a project manager.")],
		[__("Task Exit"), __("The release of an assigned user from a task, approved by a project manager.")],
		[__("Stop Work Order"), __("A safety instruction that suspends a task until a safety re-inspection is passed.")],
		[__("Out of Office"), __("The nomination of a delegate who acts on your reviews and approvals during an absence.")],
	];

	return () => {
		const mine = (g) => g.access.some((d) => anant.can(d));
		const ordered = [...GUIDES.filter(mine), ...GUIDES.filter((g) => !mine(g))];
		const guide = (g) => `<details class="anant-help-guide" ${mine(g) ? "open" : ""}>
			<summary><strong>${anant.esc(g.title)}</strong>${mine(g) ? ` <span class="indicator-pill blue anant-pill">${__("Your Role")}</span>` : ""}</summary>
			<p class="text-muted">${anant.esc(g.lead)}</p>${steps(g.steps())}</details>`;
		page.$body.html(`
			${anant.ui.section(__("Guides"), ordered.map(guide).join(""))}
			${anant.ui.section(__("Glossary"), `<dl class="anant-summary">${WORDS.map(([k, v]) => `<dt>${anant.esc(k)}</dt><dd>${anant.esc(v)}</dd>`).join("")}</dl>`)}`);
	};
});
