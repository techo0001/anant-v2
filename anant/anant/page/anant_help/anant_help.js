// Help: a guide for people new to Anant. The parts for the person's own permissions come first and open;
// the rest stay folded below, then the words Anant uses.
anant.ui.register("anant-help", __("Help"), (page) => {
	const link = (route, label) => `<a href="/desk/${route}">${anant.esc(label)}</a>`;
	const steps = (items) => `<ol class="anant-help-steps">${items.map((s) => `<li>${s}</li>`).join("")}</ol>`;

	// Each guide: who it is for (permissions), a one-line purpose and its steps. Steps are written with
	// __() so they translate; screen names link to the screen.
	const GUIDES = [
		{
			key: "work",
			title: __("Doing the work"),
			access: ["WORK"],
			lead: __("You are a task user: the Task Owner, or a Contributor with a share of the work."),
			steps: () => [
				__("Open {0}. It lists the tasks you are on, what is waiting for you, and your requests.", [link("anant-my-work", __("My Work"))]),
				__("Click a task to open it on the side. The buttons there are the steps your workflow lets you take now, for example Start, then Submit for Review when the work is ready."),
				__("If the work comes back, the task shows the reason as Amendment Remarks. Make the changes, then Resubmit."),
				__("Need help? Use Request collaboration and pick a person. You can give them part of your share of the work; Anant asks you to confirm first."),
				__("Running late? Use Deadline Extension with the new date and a reason. Your manager approves it."),
				__("Leaving the task? Use Leave this task and tick the exit checklist. A manager approves it, and any share someone gave you goes back to them."),
				__("When your task is approved into a state such as Approved, complete it with the last step."),
			],
		},
		{
			key: "review",
			title: __("Reviewing work"),
			access: ["REVIEW"],
			lead: __("You check work that others submit, at one review level of the workflow."),
			steps: () => [
				__("Open {0}. It lists tasks waiting at the levels where your role acts.", [link("anant-review-queue", __("Review Queue"))]),
				__("Read the task, its files and the submission notes, then take a step: pass it on, approve it, or send it back with a reason the team can act on."),
				__("You never review a task you are on, and you act at only one level of the same review round."),
				__("Going away? Use Out of office to name someone who reviews in your place while you are gone."),
			],
		},
		{
			key: "decide",
			title: __("Running projects"),
			access: ["DECIDE"],
			lead: __("You assign work, give final decisions and approve requests."),
			steps: () => [
				__("Make a task with the Task Owner filled in (the new task pop-up asks for it). The owner is told."),
				__("Watch progress on {0}: tasks by state, workload by person, and bulk actions for many tasks at once.", [link("anant-team-board", __("Team Board"))]),
				__("Decide requests on {0}: more time, hand overs, people leaving a task and collaboration with people outside the project.", [link("anant-approvals", __("Approvals"))]),
				__("Move a task to someone else with Hand over task. The new owner accepts it."),
				__("You do not start or submit work on tasks you are not on; that is for the task users."),
				__("See the numbers in the reports: {0}, {1}, {2} and {3}. Each one can be downloaded, printed or emailed on a schedule.", [link("query-report/Anant Task Delivery", __("Task Delivery")), link("query-report/Anant Project Summary", __("Project Summary")), link("query-report/Anant Inspection Results", __("Inspection Results")), link("query-report/Anant Time in State", __("Time in State"))]),
			],
		},
		{
			key: "inspect",
			title: __("Carrying out inspections"),
			access: ["QUALITY", "SAFETY", "MANAGE_QUALITY", "MANAGE_SAFETY"],
			lead: __("You inspect tasks against a template's inspection points, with readings and photos."),
			steps: () => [
				__("Open {0} or {1}. Inspections assigned to you, and those due today, come first.", [link("anant-quality-inspections", __("Quality inspections")), link("anant-safety-inspections", __("Safety inspections"))]),
				__("Record each inspection point, add photos where they help, then finish the inspection. A certificate is made once it is finished."),
				__("If it fails, a re-inspection is opened once the fault is fixed, and a corrective action can be raised for the fixes."),
				__("A safety inspector can Stop work. Only a passing safety re-inspection lifts it."),
				__("Managers can reassign, postpone or waive an inspection, always with a reason."),
				__("Your company may hide who inspects from the task's users (blind audit)."),
			],
		},
		{
			key: "setup",
			title: __("Setting Anant up"),
			access: ["SETUP"],
			lead: __("You decide how Anant works for your company."),
			steps: () => [
				__("Build your Task workflow in the Workflow builder, and give each state its Meaning in Anant (To do, Working, Review, Final decision, Inspections, Changes needed, Done or Cancelled)."),
				__("Switch it on in {0} under Workflows. It lists states with no meaning and steps that cannot run on this site.", [link("anant-settings", __("Anant Settings"))]),
				__("Give your roles their Anant permissions in Role Permission Manager (for example Decide on Anant Review Round). Anant checks permissions, not role names, so your own roles work too."),
				__("Inspection templates are Quality Inspection Templates marked Quality or Safety for Anant; how long things may wait is set in Service Level Agreement."),
				__("Anant Settings also holds the features, the leave checklist, each company's own settings (Companies tab) and links to the standard screens (Connections tab)."),
			],
		},
	];
	const WORDS = [
		[__("Task Owner"), __("The one person responsible for a task. Every task has exactly one.")],
		[__("Contributor"), __("Someone else on the task, with a share of the work. Shares add up to 100%.")],
		[__("Task users"), __("The Task Owner and the Contributors.")],
		[__("Meaning"), __("What a workflow state means to Anant, set on each state in the Workflow builder.")],
		[__("Review round"), __("One pass of the work through review. Sent back and resubmitted, it starts round 2.")],
		[__("Amendment Remarks"), __("The reason written when work is sent back, shown to the task users.")],
		[__("Inspection"), __("A quality or safety inspection from a template, which must pass before the task is done.")],
		[__("Stop work"), __("A safety stop on a task. Nothing moves until a safety re-inspection passes.")],
		[__("Permission"), __("What someone may do in Anant, given to roles in Role Permission Manager.")],
		[__("Out of office"), __("Naming someone to act for you while you are away.")],
	];

	return () => {
		const mine = (g) => g.access.some((d) => anant.can(d));
		const ordered = [...GUIDES.filter(mine), ...GUIDES.filter((g) => !mine(g))];
		const guide = (g) => `<details class="anant-help-guide" ${mine(g) ? "open" : ""}>
			<summary><strong>${anant.esc(g.title)}</strong>${mine(g) ? ` <span class="indicator-pill blue anant-pill">${__("For you")}</span>` : ""}</summary>
			<p class="text-muted">${anant.esc(g.lead)}</p>${steps(g.steps())}</details>`;
		page.$body.html(`
			<div><h2 class="anant-greeting">${__("Getting started with Anant")}</h2>
			<p class="anant-sub">${__("Every task has an owner, moves through your company's workflow, is reviewed by someone who did not do it, and passes its inspections before it counts as done.")}</p></div>
			${anant.ui.section(__("Guides"), ordered.map(guide).join(""))}
			${anant.ui.section(__("Words you will see"), `<dl class="anant-summary">${WORDS.map(([k, v]) => `<dt>${anant.esc(k)}</dt><dd>${anant.esc(v)}</dd>`).join("")}</dl>`)}`);
	};
});
