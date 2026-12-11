"""Browser tests for Change Request and Problem forms and lists."""
import pytest

from snow.settings import TEST_PREFIX
from snow.client import wait_for
from snow.ui import field, get_value, open_form, open_list, submit, unique_text

pytestmark = [pytest.mark.ui, pytest.mark.writes]

TABLES = [("change_request", "CHG"), ("problem", "PRB")]


@pytest.mark.parametrize("table, prefix", TABLES)
def test_create_from_form(page, sn, cleanup, table, prefix):
    frame = open_form(page, table)
    number = get_value(frame, "number")
    assert number.startswith(prefix)

    text = unique_text(f"{table} from UI")
    frame.fill(field(table, "short_description"), text)
    submit(frame)

    # Find it by number AND our unique text: numbers can be duplicated on an instance
    rows = wait_for(lambda: sn.query(table, f"number={number}^short_description={text}", limit=1),
                    timeout=60, message=f"{number} was not created")
    cleanup(table, rows[0]["sys_id"])


@pytest.mark.parametrize("table, prefix", TABLES)
def test_existing_record_shows_saved_values(page, sn, cleanup, table, prefix):
    rec = sn.create(table, {"short_description": f"{TEST_PREFIX} {table} open test"})
    cleanup(table, rec["sys_id"])

    frame = open_form(page, table, rec["sys_id"])
    assert get_value(frame, "number") == rec["number"]
    assert get_value(frame, "short_description") == f"{TEST_PREFIX} {table} open test"


@pytest.mark.parametrize("table, prefix", TABLES)
def test_list_filter_finds_record(page, sn, cleanup, table, prefix):
    rec = sn.create(table, {"short_description": f"{TEST_PREFIX} {table} list test"})
    cleanup(table, rec["sys_id"])

    frame = open_list(page, table, f"number={rec['number']}")
    frame.get_by_text(rec["number"], exact=True).first.wait_for(timeout=30_000)
