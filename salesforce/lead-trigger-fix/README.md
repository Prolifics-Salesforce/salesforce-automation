# Lead automation fix

Each Lead status change ran the Lead automation twice: the lead assignment
rule (applied by default to leads saved through the API) saves the lead
again, and the after-update trigger fired a second time with the same old
values, creating duplicate stage-history rows and follow-up tasks.

`LeadTriggerGuard` remembers what each lead looked like the last time the
trigger saw it in the transaction and gives the handlers that as the "old"
record, so a re-fire with no new change does nothing. `LeadTriggerTest`
reproduces the original bug (status change with the assignment rule on),
and covers a 200-lead bulk save.

Deployed to the Developer Edition org. To deploy elsewhere, validate first
(the portal's **Would it deploy?** or a check-only deploy), then deploy the
three files with `RunSpecifiedTests: LeadTriggerTest`.
