trigger LeadTrigger on Lead (after insert, after update) {

    if (Trigger.isAfter && Trigger.isInsert) {
        // Each Lead is handled once, even if the trigger fires again
        // (see LeadTriggerGuard).
        List<Lead> created = LeadTriggerGuard.firstInsert(Trigger.new);
        if (!created.isEmpty()) {
            LeadStageHistoryHandler.handleAfterInsert(created);
            //Create initial follow-up tasks
            LeadTaskAutomationHandler.handleAfterInsert(created);
        }
    }

    if (Trigger.isAfter && Trigger.isUpdate) {
        // Assignment rules re-save the Lead and fire this trigger again with
        // the same Trigger.old: compare with what was already handled instead.
        Map<Id, Lead> oldMap = LeadTriggerGuard.effectiveOld(Trigger.new, Trigger.oldMap);
        LeadStageHistoryHandler.handleAfterUpdate(
            Trigger.new,
            oldMap
        );
        // Create tasks for stage changes
        // and Lead owner changes
        LeadTaskAutomationHandler.handleAfterUpdate(
            Trigger.new,
            oldMap
        );
    }
}
