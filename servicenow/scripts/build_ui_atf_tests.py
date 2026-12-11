"""Writes atf_ui_tests.xml: native ATF UI tests, linked to the suite in SN_ATF_SUITE_SYS_ID.

    python scripts/build_ui_atf_tests.py

Then, in ServiceNow as an admin: open any list (e.g. All > Automated Test Framework > Tests),
right-click a column header > Import XML, and upload atf_ui_tests.xml.

Why a file: ServiceNow's ACLs block the REST API from writing ATF step inputs
(sys_variable_value), while Import XML by an admin is allowed. The step types and their
input variables are read from your instance, so the file matches it exactly.
Re-importing the same file updates the same records (the sys_ids are fixed by name).
"""
import hashlib
import sys
from datetime import datetime, timezone
from pathlib import Path
from xml.sax.saxutils import escape, quoteattr

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from snow.settings import ATF_SUITE_SYS_ID, CATALOG_ITEM  # noqa: E402
from snow.client import SNClient  # noqa: E402

# ATF step types (sys_atf_step_config) by name
STEP_TYPES = [
    "Open a New Form", "Open an Existing Record", "Set Field Values", "Submit a Form",
    "Field Values Validation", "Field State Validation", "Record Insert", "Record Validation",
    "Open a Catalog Item (SP)", "Order a Catalog Item (SP)",
]
NAME_PREFIX = "PY - UI "


def pill(step_key: str, output: str = "record_id") -> str:
    """Placeholder for an earlier step's output; replaced by ATF's {{step['sys_id'].output}}."""
    return f"@@{step_key}.{output}@@"


def definitions(abel: str, laptop: str) -> list:
    """Each test: (name, description, [(key, step type, {input: value})])."""
    caller = f"caller_id={abel}"
    return [
        (f"{NAME_PREFIX}Create incident from form",
         "Opens a new incident form, fills Caller and Short description, submits it and "
         "checks the saved record.",
         [("open", "Open a New Form", {"table": "incident"}),
          ("set", "Set Field Values", {"table": "incident",
                                       "field_values": f"{caller}^short_description=ATF UI create^EQ"}),
          ("submit", "Submit a Form", {"assert_type": "form_submitted_to_server"}),
          ("check", "Record Validation", {"table": "incident", "record_id": pill("submit"),
                                          "assert_type": "record_validated",
                                          "field_values": f"{caller}^short_description=ATF UI create^EQ"})]),

        (f"{NAME_PREFIX}Caller is mandatory",
         "Checks that Caller is mandatory and that the form cannot be submitted without it.",
         [("open", "Open a New Form", {"table": "incident"}),
          ("state", "Field State Validation", {"table": "incident", "mandatory": "caller_id"}),
          ("set", "Set Field Values", {"table": "incident",
                                       "field_values": "short_description=ATF UI no caller^EQ"}),
          ("submit", "Submit a Form", {"assert_type": "form_submission_canceled_in_browser"})]),

        (f"{NAME_PREFIX}Priority calculated on form",
         "Sets Impact and Urgency to High on the form and checks Priority becomes 1 - Critical.",
         [("open", "Open a New Form", {"table": "incident"}),
          ("set", "Set Field Values", {"table": "incident", "field_values": "impact=1^urgency=1^EQ"}),
          ("check", "Field Values Validation", {"table": "incident", "conditions": "priority=1^EQ"})]),

        (f"{NAME_PREFIX}Resolve incident",
         "Creates an incident, opens it, resolves it on the form and checks the saved state.",
         [("insert", "Record Insert", {"table": "incident", "assert_type": "record_successfully_inserted",
                                       "field_values": f"{caller}^short_description=ATF UI resolve^EQ"}),
          ("open", "Open an Existing Record", {"table": "incident", "record_id": pill("insert")}),
          ("set", "Set Field Values", {"table": "incident", "field_values":
                                       "state=6^close_code=Resolved by caller"
                                       "^close_notes=Resolved by ATF UI test^EQ"}),
          ("submit", "Submit a Form", {"assert_type": "form_submitted_to_server"}),
          ("check", "Record Validation", {"table": "incident", "record_id": pill("insert"),
                                          "assert_type": "record_validated",
                                          "field_values": "state=6^EQ"})]),

        (f"{NAME_PREFIX}Create change request from form",
         "Opens a new change request form, fills Short description, submits and checks the record.",
         [("open", "Open a New Form", {"table": "change_request"}),
          ("set", "Set Field Values", {"table": "change_request",
                                       "field_values": "short_description=ATF UI change^EQ"}),
          ("submit", "Submit a Form", {"assert_type": "form_submitted_to_server"}),
          ("check", "Record Validation", {"table": "change_request", "record_id": pill("submit"),
                                          "assert_type": "record_validated",
                                          "field_values": "short_description=ATF UI change^EQ"})]),

        (f"{NAME_PREFIX}Create problem from form",
         "Opens a new problem form, fills Short description, submits and checks the record.",
         [("open", "Open a New Form", {"table": "problem"}),
          ("set", "Set Field Values", {"table": "problem",
                                       "field_values": "short_description=ATF UI problem^EQ"}),
          ("submit", "Submit a Form", {"assert_type": "form_submitted_to_server"}),
          ("check", "Record Validation", {"table": "problem", "record_id": pill("submit"),
                                          "assert_type": "record_validated",
                                          "field_values": "short_description=ATF UI problem^EQ"})]),

        (f"{NAME_PREFIX}Order catalog item in portal",
         f"Opens '{CATALOG_ITEM}' in the Service Portal, orders it and checks the request.",
         [("open", "Open a Catalog Item (SP)", {"catalog_item": laptop}),
          ("order", "Order a Catalog Item (SP)", {"assert_type": "form_submitted_to_server"}),
          ("check", "Record Validation", {"table": "sc_request", "record_id": pill("order"),
                                          "assert_type": "record_validated",
                                          "field_values": "numberSTARTSWITHREQ^EQ"})]),
    ]


def sid(*parts) -> str:
    """Stable 32-char sys_id, so importing the file again updates instead of duplicating."""
    return hashlib.md5("|".join(("snow-atf",) + parts).encode()).hexdigest()


def record(table: str, sys_id: str, fields: dict) -> str:
    body = "".join(
        f"<{k} display_value={quoteattr(v[1])}>{escape(v[0])}</{k}>" if isinstance(v, tuple)
        else f"<{k}>{escape(str(v))}</{k}>" for k, v in fields.items())
    return f'<{table} action="INSERT_OR_UPDATE">{body}<sys_id>{sys_id}</sys_id></{table}>'


def main():
    if not ATF_SUITE_SYS_ID:
        sys.exit("Set SN_ATF_SUITE_SYS_ID in .env first")
    sn = SNClient()

    configs = {r["name"]: r["sys_id"] for r in sn.query(
        "sys_atf_step_config", "active=true^nameIN" + ",".join(STEP_TYPES), limit=50,
        fields="name,sys_id")}
    missing = set(STEP_TYPES) - set(configs)
    if missing:
        sys.exit(f"Step types not found on this instance: {missing}")
    inputs = {}  # step type -> {input name: (variable sys_id, order, default)}
    for name, cfg in configs.items():
        inputs[name] = {v["element"]: (v["sys_id"], v["order"] or "100", v["default_value"])
                        for v in sn.query("sys_atf_variable",
                                          f"model={cfg}^sys_class_name=atf_input_variable",
                                          limit=50, fields="element,sys_id,order,default_value")}

    abel = sn.query("sys_user", "user_name=abel.tuter", limit=1, fields="sys_id")
    laptop = sn.query("sc_cat_item", f"active=true^name={CATALOG_ITEM}", limit=1, fields="sys_id")
    if not abel or not laptop:
        sys.exit("Demo user abel.tuter or the catalog item was not found")

    out = []
    for t_no, (name, description, steps) in enumerate(
            definitions(abel[0]["sys_id"], laptop[0]["sys_id"]), start=1):
        test_id = sid("test", name)
        out.append(record("sys_atf_test", test_id, {
            "name": name, "description": description, "active": "true",
            "fail_on_server_error": "true", "sys_scope": ("global", "Global")}))
        step_ids = {key: sid("step", name, key) for key, _, _ in steps}
        for order, (key, step_type, values) in enumerate(steps, start=1):
            out.append(record("sys_atf_step", step_ids[key], {
                "test": (test_id, name), "step_config": (configs[step_type], step_type),
                "order": str(order), "active": "true"}))
            for field, (var_id, var_order, default) in inputs[step_type].items():
                value = values.get(field, default or "")
                for k, step_sid in step_ids.items():  # pills -> {{step['sys_id'].output}}
                    value = value.replace(f"@@{k}.", "{{step['" + step_sid + "'].")
                value = value.replace("@@", "}}")
                out.append(record("sys_variable_value", sid("value", name, key, field), {
                    "document": "sys_atf_step", "document_key": step_ids[key],
                    "variable": var_id, "order": var_order, "value": value}))
        out.append(record("sys_atf_test_suite_test", sid("suite", name), {
            "test_suite": ATF_SUITE_SYS_ID, "test": (test_id, name), "order": str(1000 + t_no * 100)}))
        print(f"Added: {name} ({len(steps)} steps)")

    now = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S")
    path = Path(__file__).resolve().parent.parent / "atf_ui_tests.xml"
    path.write_text('<?xml version="1.0" encoding="UTF-8"?>'
                    f'<unload unload_date="{now}">' + "\n".join(out) + "</unload>\n",
                    encoding="utf-8")
    print(f"Wrote {path}")


if __name__ == "__main__":
    main()
