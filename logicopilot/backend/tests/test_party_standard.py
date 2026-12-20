"""The party standard (app/core/party_standard.py): meanings, screen names, Branch Sl No."""
from app.core.party_standard import branch_sl_no, branch_sl_no_values, screen_name, standard_key_for


def test_branch_sl_no():
    assert branch_sl_no("CHENGALPATTU (0)") == "0"
    assert branch_sl_no("33 (33)") == "33"
    assert branch_sl_no("BRANCH # 12") == "12"
    assert branch_sl_no("BRANCH 1") == "1"
    assert branch_sl_no("15 - TUMKUR,KARNATAKA") == "15"
    assert branch_sl_no("33") == "33"
    assert branch_sl_no("ORAGADAM - BR-0") == "0"
    assert branch_sl_no("ORAGADAM") == ""
    assert branch_sl_no("SEZ SRIPERUMBUDUR") == ""
    assert branch_sl_no("") == "" and branch_sl_no(None) == ""
    assert branch_sl_no_values({"ERP Importer Address / Branch Code": "CHENGALPATTU (0)"}) == {"Party Branch Sl No": "0"}
    assert branch_sl_no_values({"ERP Importer Address / Branch Code": "ORAGADAM"}) == {}


def test_keys_same_everywhere():
    for mode in ("Sea Import", "Air Export", None):
        assert standard_key_for("ERP Consignee Name", "ERP Importer Name", mode, False) == "party.name"
        assert standard_key_for("ERP Importer Address / Branch Code", "", mode, False) == "party.branch"
        assert standard_key_for("Erp Entry Name", "ERP Quotation Name", mode, False) == "customer.name"
        assert standard_key_for("branch_name", "ERP Quotation Branch", mode, False) == "customer.branch"
        assert standard_key_for("quotation_address", "", mode, False) == "customer.address"


def test_uncertain_fields_left_alone():
    # Consignee on an export means the exporter only where 4S already says so
    assert standard_key_for("Consignee", "Document Exporter Name", "Air Export", False) == "party.doc_name"
    assert standard_key_for("Consignee", "Consignee", "Air Export", False) is None
    assert standard_key_for("Consignee", "Importer", "Sea Import", False) == "party.doc_name"
    # Destination is our office only where it is shown as ERP Branch
    assert standard_key_for("Destination", "ERP Branch", "Sea Import", False) == "own_branch"
    assert standard_key_for("Destination", "Destination", "Sea Import", False) is None
    # document marks: exporter name on exports only; consignee marks never
    assert standard_key_for("EXPORTER NAME", "", "Sea Export", True) == "party.doc_name"
    assert standard_key_for("CONSIGNEE NAME", "", "Sea Export", True) is None
    assert standard_key_for("Supplier Name", "", "Sea Import", False) is None


def test_screen_names():
    assert screen_name("party.doc_name", "Sea Import") == "Importer (as on document)"
    assert screen_name("party.doc_name", "Air Export") == "Exporter (as on document)"
    assert screen_name("party.branch", "Air Export") == "Party Branch"
    assert screen_name("own_branch", "Sea Import") == "Branch (our office)"
