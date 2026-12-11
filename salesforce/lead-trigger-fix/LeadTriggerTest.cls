/**
 * Tests for LeadTrigger, LeadTriggerGuard, LeadStageHistoryHandler and
 * LeadTaskAutomationHandler.
 *
 * Lead data satisfies this org's stage-gate validation rules, and leaves
 * Service Interest empty on create so the "Lead Auto Update Status" flow does
 * not move the Lead on its own.
 */
@isTest
private class LeadTriggerTest {

    private static Integer counter = 0;

    private static Lead newLead(String suffix) {
        counter++;
        return new Lead(
            Status = 'New',
            FirstName = 'Test',
            LastName = 'Lead ' + suffix,
            Company = 'TestHub Apex ' + suffix,
            Title = 'Buyer',
            Email = 'testhub.apex.' + suffix + '@example.com',
            Phone = '+1 415 55' + String.valueOf(10000 + counter),
            Industry = 'Education',
            LeadSource = 'Webinar',
            Rating = 'Warm',
            AnnualRevenue = 1000000,
            Marketing_Owner__c = UserInfo.getUserId()
        );
    }

    private static List<String> stages(Id leadId) {
        List<String> out = new List<String>();
        for (Lead_Stage_History__c h : [
            SELECT Stage__c FROM Lead_Stage_History__c
            WHERE Lead__c = :leadId ORDER BY Stage_Entry_Date__c, CreatedDate, Id
        ]) {
            out.add(h.Stage__c);
        }
        return out;
    }

    private static Integer tasks(Id leadId, String subject) {
        return [SELECT COUNT() FROM Task WHERE WhoId = :leadId AND Subject = :subject];
    }

    private static void updateWithAssignmentRules(Lead leadRecord) {
        Database.DMLOptions options = new Database.DMLOptions();
        options.assignmentRuleHeader.useDefaultRule = true;
        Database.SaveResult result = Database.update(leadRecord, options);
        System.assert(result.isSuccess(), String.valueOf(result.getErrors()));
    }

    @isTest
    static void creatingALeadStartsHistoryAndCreatesTasks() {
        Lead leadRecord = newLead('create');
        Test.startTest();
        insert leadRecord;
        Test.stopTest();

        System.assertEquals(new List<String>{ 'New' }, stages(leadRecord.Id));
        System.assertEquals(1, [SELECT COUNT() FROM Lead_Stage_History__c WHERE Lead__c = :leadRecord.Id AND Is_Current_Stage__c = TRUE]);
        System.assertEquals(1, tasks(leadRecord.Id, 'Initial Lead Contact'));
        System.assertEquals(1, tasks(leadRecord.Id, 'Review New Lead'));
    }

    @isTest
    static void aStageChangeIsRecordedOnceEvenWhenAssignmentRulesRun() {
        // Assignment rules re-save the Lead and fire the trigger twice: the
        // bug this guards against wrote every change twice.
        Lead leadRecord = newLead('once');
        insert leadRecord;

        Test.startTest();
        leadRecord.Status = 'Contacted';
        updateWithAssignmentRules(leadRecord);
        Test.stopTest();

        System.assertEquals(new List<String>{ 'New', 'Contacted' }, stages(leadRecord.Id));
        System.assertEquals(1, tasks(leadRecord.Id, 'Complete Initial Discussion'));
        System.assertEquals(1, tasks(leadRecord.Id, 'Update Lead Engagement Details'));
    }

    @isTest
    static void eachStageOnThePathCreatesItsTasks() {
        Lead leadRecord = newLead('path');
        insert leadRecord;

        Test.startTest();
        leadRecord.Status = 'Contacted';
        update leadRecord;
        leadRecord.Status = 'Nurturing';
        leadRecord.Service_Interest__c = 'AI';
        update leadRecord;
        leadRecord.Status = 'MQL';
        update leadRecord;
        leadRecord.Status = 'SQL';
        update leadRecord;
        Test.stopTest();

        System.assertEquals(new List<String>{ 'New', 'Contacted', 'Nurturing', 'MQL', 'SQL' }, stages(leadRecord.Id));
        System.assertEquals(1, [SELECT COUNT() FROM Lead_Stage_History__c WHERE Lead__c = :leadRecord.Id AND Is_Current_Stage__c = TRUE]);
        System.assertEquals(4, [SELECT COUNT() FROM Lead_Stage_History__c WHERE Lead__c = :leadRecord.Id AND Stage_Exit_Date__c != null]);
        for (String subject : new List<String>{
            'Complete Initial Discussion', 'Update Lead Engagement Details',
            'Schedule Next Prospect Follow-up', 'Plan Nurturing Campaign Follow-up',
            'Review MQL Qualification', 'Review and Accept MQL',
            'Schedule Discovery Meeting', 'Update Marketing Feedback'
        }) {
            System.assertEquals(1, tasks(leadRecord.Id, subject), subject);
        }
    }

    @isTest
    static void disqualifyingCreatesTheFeedbackTask() {
        Lead leadRecord = newLead('dq');
        insert leadRecord;

        Test.startTest();
        leadRecord.Status = 'Disqualified';
        leadRecord.Disqualification_Reason__c = 'No budget this year';
        update leadRecord;
        Test.stopTest();

        System.assertEquals(new List<String>{ 'New', 'Disqualified' }, stages(leadRecord.Id));
        System.assertEquals(1, tasks(leadRecord.Id, 'Review Disqualification Feedback'));
    }

    @isTest
    static void reassigningTheLeadCreatesAFollowUpTask() {
        List<User> others = [
            SELECT Id FROM User
            WHERE IsActive = TRUE AND UserType = 'Standard' AND Id != :UserInfo.getUserId()
            AND Profile.Name IN ('System Administrator', 'Standard User')
            LIMIT 1
        ];
        if (others.isEmpty()) {
            return; // the org has no second user to reassign to
        }
        Lead leadRecord = newLead('owner');
        insert leadRecord;

        Test.startTest();
        leadRecord.OwnerId = others[0].Id;
        update leadRecord;
        Test.stopTest();

        System.assertEquals(1, tasks(leadRecord.Id, 'Follow Up on Reassigned Lead'));
        System.assertEquals(new List<String>{ 'New' }, stages(leadRecord.Id), 'An owner change is not a stage change');
    }

    @isTest
    static void aConvertedLeadGetsNoNewTasks() {
        Lead leadRecord = newLead('convert');
        // The Opportunity stage needs a service interest (validation rule);
        // with one, the Lead Auto Update Status flow starts it at Nurturing.
        leadRecord.Service_Interest__c = 'AI';
        insert leadRecord;
        LeadStatus converted = [SELECT ApiName FROM LeadStatus WHERE IsConverted = TRUE LIMIT 1];

        Test.startTest();
        Database.LeadConvert conversion = new Database.LeadConvert();
        conversion.setLeadId(leadRecord.Id);
        conversion.setConvertedStatus(converted.ApiName);
        conversion.setDoNotCreateOpportunity(true);
        Database.LeadConvertResult result = Database.convertLead(conversion);
        Test.stopTest();

        System.assert(result.isSuccess(), String.valueOf(result.getErrors()));
        System.assertEquals(2, [SELECT COUNT() FROM Task WHERE WhoId = :leadRecord.Id OR WhoId = :result.getContactId()],
            'Only the two tasks from creating the Lead');
    }

    @isTest
    static void stageChangesWorkInBulk() {
        List<Lead> leads = new List<Lead>();
        for (Integer i = 0; i < 200; i++) {
            leads.add(newLead('bulk' + i));
        }
        insert leads;

        Test.startTest();
        for (Lead leadRecord : leads) {
            leadRecord.Status = 'Contacted';
        }
        update leads;
        Test.stopTest();

        Set<Id> ids = new Map<Id, Lead>(leads).keySet();
        System.assertEquals(400, [SELECT COUNT() FROM Lead_Stage_History__c WHERE Lead__c IN :ids]);
        System.assertEquals(200, [SELECT COUNT() FROM Task WHERE WhoId IN :ids AND Subject = 'Complete Initial Discussion']);
    }

    @isTest
    static void theGuardComparesWithWhatWasAlreadyHandled() {
        Lead before = newLead('guard');
        insert before;
        Lead after = before.clone(true, true, true, true);
        after.Status = 'Contacted';
        Map<Id, Lead> oldMap = new Map<Id, Lead>{ before.Id => before };

        System.assertEquals('New', LeadTriggerGuard.effectiveOld(new List<Lead>{ after }, oldMap).get(before.Id).Status);
        System.assertEquals('Contacted', LeadTriggerGuard.effectiveOld(new List<Lead>{ after }, oldMap).get(before.Id).Status,
            'A second firing compares with the change already handled, so it sees no change');
        System.assertEquals(0, LeadTriggerGuard.firstInsert(new List<Lead>{ before }).size(), 'Creation already handled');
    }
}
