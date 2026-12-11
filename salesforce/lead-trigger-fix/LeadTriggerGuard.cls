/**
 * Lets LeadTrigger act on each Lead change once per transaction.
 *
 * When lead assignment rules (or workflow field updates) run after a save,
 * Salesforce saves the Lead again and fires the after-update trigger a second
 * time, with Trigger.old still holding the values from before the first save.
 * Without this guard every stage change wrote two stage-history rows and two
 * follow-up tasks.
 *
 * effectiveOld() gives the handlers, for each Lead, the values the trigger
 * last handled in this transaction (or Trigger.old the first time), so a
 * second firing only sees what really changed since: nothing, or an owner
 * change made by the assignment rule.
 */
public class LeadTriggerGuard {

    private static Map<Id, Lead> lastSeen = new Map<Id, Lead>();

    // Leads whose creation has not been handled yet in this transaction.
    public static List<Lead> firstInsert(List<Lead> leads) {
        List<Lead> fresh = new List<Lead>();
        for (Lead leadRecord : leads) {
            if (!lastSeen.containsKey(leadRecord.Id)) {
                fresh.add(leadRecord);
                lastSeen.put(leadRecord.Id, leadRecord.clone(true, true, true, true));
            }
        }
        return fresh;
    }

    // The values to compare with: what this transaction already handled, else Trigger.old.
    public static Map<Id, Lead> effectiveOld(List<Lead> leads, Map<Id, Lead> oldMap) {
        Map<Id, Lead> result = new Map<Id, Lead>();
        for (Lead leadRecord : leads) {
            Lead seen = lastSeen.get(leadRecord.Id);
            result.put(leadRecord.Id, seen != null ? seen : oldMap.get(leadRecord.Id));
            lastSeen.put(leadRecord.Id, leadRecord.clone(true, true, true, true));
        }
        return result;
    }
}
