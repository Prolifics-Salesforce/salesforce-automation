"""Access: what each kind of user may see and do (config/access.yaml).

Object and field rights and admin-level permissions are read from the
persona's profile and permission sets. Record-level sharing is checked
with UserRecordAccess: the org-wide default decides whether a user sees
another user's records, and sharing a record grants exactly what was
shared. The tests sign in as the integration user only; Salesforce
reports the persona's access, so no persona password is needed.
"""

import os
from pathlib import Path

import pytest
import yaml

from framework.utilities.records import unique_name



def _load_config():
    """config/access.yaml from the project (the test may run from a copy of
    the tests folder, so look upwards and in PORTAL_PROJECT_ROOT)."""
    here = Path(__file__).resolve()
    roots = [Path(os.environ["PORTAL_PROJECT_ROOT"])] if os.getenv("PORTAL_PROJECT_ROOT") else []
    for root in roots + list(here.parents):
        path = root / "config" / "access.yaml"
        if path.is_file():
            return yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    return None


CONFIG = _load_config()
if CONFIG is None:
    pytest.skip("config/access.yaml not found: access tests need it", allow_module_level=True)
PERSONAS = CONFIG.get("personas") or {}
LETTERS = (("C", "Create"), ("R", "Read"), ("E", "Edit"), ("D", "Delete"),
           ("V", "ViewAllRecords"), ("M", "ModifyAllRecords"))

pytestmark = pytest.mark.security


class Persona:
    def __init__(self, sf_client, key, spec):
        self.key, self.spec = key, spec
        users = sf_client.query(
            "SELECT Id, Name, IsActive, Profile.Name FROM User "
            f"WHERE Username LIKE '{spec['user']}' AND IsActive = true LIMIT 1"
        )
        if not users:
            pytest.skip(f"This org has no active user for the {key} persona ({spec['user']})")
        self.user = users[0]
        self.id = self.user["Id"]
        self.permission_sets = [r["PermissionSetId"] for r in sf_client.query(
            f"SELECT PermissionSetId FROM PermissionSetAssignment WHERE AssigneeId = '{self.id}'")]
        self._in = ", ".join(f"'{p}'" for p in self.permission_sets)
        self.sf = sf_client

    def object_rights(self, objects):
        names = ", ".join(f"'{o}'" for o in objects)
        rights = {o: set() for o in objects}
        fields = ", ".join(f"Permissions{word}" for _, word in LETTERS)
        for row in self.sf.query(
            f"SELECT SobjectType, {fields} FROM ObjectPermissions "
            f"WHERE ParentId IN ({self._in}) AND SobjectType IN ({names})"
        ):
            rights[row["SobjectType"]] |= {letter for letter, word in LETTERS if row[f"Permissions{word}"]}
        return {o: "".join(letter for letter, _ in LETTERS if letter in r) for o, r in rights.items()}

    def field_rights(self, fields):
        names = ", ".join(f"'{f}'" for f in fields)
        objects = ", ".join(f"'{o}'" for o in {f.split('.')[0] for f in fields})
        out = {f: "none" for f in fields}
        for row in self.sf.query(
            "SELECT Field, PermissionsRead, PermissionsEdit FROM FieldPermissions "
            f"WHERE ParentId IN ({self._in}) AND SobjectType IN ({objects}) AND Field IN ({names})"
        ):
            level = "edit" if row["PermissionsEdit"] else "read" if row["PermissionsRead"] else "none"
            if level == "edit" or out[row["Field"]] == "none":
                out[row["Field"]] = level
        return out

    def system_permissions(self, names):
        rows = self.sf.query(
            "SELECT " + ", ".join(f"Permissions{n}" for n in names) + f" FROM PermissionSet WHERE Id IN ({self._in})")
        return {n for n in names if any(r[f"Permissions{n}"] for r in rows)}

    def access(self, record_id):
        rows = self.sf.query(
            "SELECT RecordId, HasReadAccess, HasEditAccess, HasDeleteAccess, MaxAccessLevel FROM UserRecordAccess "
            f"WHERE UserId = '{self.id}' AND RecordId = '{record_id}'"
        )
        return rows[0]


def persona_params(need):
    return [pytest.param(k, id=k) for k, spec in PERSONAS.items() if spec.get(need)]


@pytest.fixture
def persona_of(sf_client):
    return lambda key: Persona(sf_client, key, PERSONAS[key])


@pytest.mark.regression
@pytest.mark.parametrize("key", persona_params("objects"))
def test_object_rights_match_the_access_matrix(persona_of, org_objects, key):
    """Each persona has exactly the object rights written down for it."""
    p = persona_of(key)
    expected = {o: r for o, r in p.spec["objects"].items() if o in org_objects}
    actual = p.object_rights(list(expected))
    differences = {o: f"expected '{expected[o]}', has '{actual[o]}'" for o in expected if actual[o] != expected[o]}
    assert not differences, f"{p.user['Name']} ({p.user['Profile']['Name']}): {differences}"


@pytest.mark.regression
@pytest.mark.parametrize("key", persona_params("fields"))
def test_field_rights_match_the_access_matrix(persona_of, key):
    p = persona_of(key)
    expected = p.spec["fields"]
    actual = p.field_rights(list(expected))
    differences = {f: f"expected {expected[f]}, has {actual[f]}" for f in expected if actual[f] != expected[f]}
    assert not differences, f"{p.user['Name']}: {differences}"


@pytest.mark.smoke
@pytest.mark.parametrize("key", persona_params("must_not_have"))
def test_persona_has_no_admin_permissions(persona_of, key):
    """Least privilege: no permission that would let the persona change setup or see everything."""
    p = persona_of(key)
    granted = p.system_permissions(p.spec["must_not_have"])
    assert not granted, f"{p.user['Name']} must not have: {', '.join(sorted(granted))}"


@pytest.mark.regression
@pytest.mark.parametrize("key", persona_params("should_see"))
def test_persona_can_read_what_the_job_needs(persona_of, org_objects, key):
    p = persona_of(key)
    needed = [o for o in p.spec["should_see"] if o in org_objects]
    if not needed:
        pytest.skip("None of these objects exist in this org")
    rights = p.object_rights(needed)
    missing = [o for o in needed if "R" not in rights[o]]
    assert not missing, (
        f"{p.user['Name']} cannot read {', '.join(missing)}: give the profile or a permission set read access "
        "(the rep cannot see these records at all)"
    )


# ------------------------------------------------------- record sharing

# Organization.Default<Object>Access -> what a user sees of a record someone else owns.
DEFAULT_ACCESS = {
    "None": (False, False), "Private": (False, False), "Read": (True, False),
    "Edit": (True, True), "ReadEdit": (True, True), "ReadEditTransfer": (True, True), "All": (True, True),
}


@pytest.fixture
def sales_rep(persona_of):
    if "sales_rep" not in PERSONAS:
        pytest.skip("No sales_rep persona in config/access.yaml")
    return persona_of("sales_rep")


@pytest.fixture(scope="module")
def defaults(sf_client):
    return sf_client.query(
        "SELECT DefaultLeadAccess, DefaultAccountAccess, DefaultOpportunityAccess, DefaultCaseAccess FROM Organization"
    )[0]


@pytest.mark.regression
@pytest.mark.parametrize("sobject,fields", [
    ("Lead", {"LastName": "Sharing", "Company": "TestHub Sharing"}),
    ("Account", {"Name": "TestHub Sharing"}),
    ("Case", {"Subject": "TestHub Sharing", "Status": "New"}),
])
def test_others_records_follow_the_org_wide_default(sf_client, records, sales_rep, defaults, tag, sobject, fields):
    """A record the rep does not own is visible / editable exactly as the org-wide default says."""
    fields = {k: (unique_name(v, tag) if isinstance(v, str) and v.startswith("TestHub") else v) for k, v in fields.items()}
    record_id = records.create(sobject, fields)
    default = defaults[f"Default{sobject}Access"]
    if default not in DEFAULT_ACCESS:
        pytest.skip(f"{sobject} org-wide default is {default}")
    read, edit = DEFAULT_ACCESS[default]
    access = sales_rep.access(record_id)
    # Roles or sharing rules may give more, never less.
    assert access["HasReadAccess"] >= read and access["HasEditAccess"] >= edit, (sobject, default, access)
    assert access["HasDeleteAccess"] is False, f"Only the owner (and admins) may delete a {sobject}"


@pytest.mark.regression
def test_sharing_a_private_lead_gives_exactly_the_shared_access(sf_client, records, sales_rep, defaults, tag):
    """With leads private, the rep sees a colleague's lead only once it is shared, and only as shared."""
    if defaults["DefaultLeadAccess"] not in ("None", "Private"):
        pytest.skip("Leads are not private in this org")
    lead_id = records.create("Lead", {"LastName": "Private", "Company": unique_name("Private Lead", tag)})
    before = sales_rep.access(lead_id)
    if before["HasReadAccess"]:
        pytest.skip("The rep already sees this lead (role hierarchy or a sharing rule)")

    share_id = records.create("LeadShare", {"LeadId": lead_id, "UserOrGroupId": sales_rep.id, "LeadAccessLevel": "Read"})
    shared = sales_rep.access(lead_id)
    assert (shared["HasReadAccess"], shared["HasEditAccess"]) == (True, False)

    sf_client.update("LeadShare", share_id, {"LeadAccessLevel": "Edit"})
    edit = sales_rep.access(lead_id)
    assert (edit["HasReadAccess"], edit["HasEditAccess"], edit["HasDeleteAccess"]) == (True, True, False)

    sf_client.delete_record("LeadShare", share_id)
    records.forget(share_id)
    assert sales_rep.access(lead_id)["HasReadAccess"] is False, "Removing the share takes the access away again"


@pytest.mark.regression
def test_the_owner_has_full_access(sf_client, records, sales_rep, tag):
    """Records the rep owns: read, edit and delete."""
    # Without Sforce-Auto-Assign: FALSE the org's lead assignment rules
    # would hand the new lead to someone else.
    response = sf_client.post(f"{sf_client.api}/sobjects/Lead",
                              {"LastName": "Owned", "Company": unique_name("Owned Lead", tag), "OwnerId": sales_rep.id},
                              headers={"Sforce-Auto-Assign": "FALSE"})
    assert response.status_code == 201, response.text
    lead_id = records.add("Lead", response.json()["id"])
    assert sf_client.get_record("Lead", lead_id, ["OwnerId"])["OwnerId"] == sales_rep.id
    access = sales_rep.access(lead_id)
    assert (access["HasReadAccess"], access["HasEditAccess"], access["HasDeleteAccess"]) == (True, True, True)
