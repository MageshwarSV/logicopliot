from sqlalchemy import Boolean, ForeignKey, String, Text, UniqueConstraint, false, true
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base_class import Base
from app.models.mixins import TimestampMixin, UUIDPrimaryKeyMixin


class BondProfile(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    """One customer's BONDED WAREHOUSE, and everything its bond paperwork repeats.

    A warehoused import is moved to the importer's own private bonded warehouse on a pack of
    three forms - a Note for Order, the transfer FORM of the Warehoused Goods (Removal)
    Regulations, and a Space Certificate. Most of what they say never changes from one
    shipment to the next: the general bond and its date, the warehouse's code, licence and
    address, the IEC, the transit insurance policy. Only a handful of values are the
    shipment's own.

    Keyed on the customer AND the warehouse, because one customer has several: Foxconn Hon Hai
    files against CDL1R019 at Sriperumbudur and against Plot 133 Devanahalli near Bangalore,
    with a different general bond for each. Keying on the customer alone would print one
    branch's bond number on the other branch's declaration.

    The customer is matched the way returnable_defaults matches it - see consignee_match_key -
    so a name printed "PVT LTD" on one document and "PRIVATE LIMITED" on the next still finds
    its warehouse.
    """

    __tablename__ = "bond_profiles"
    __table_args__ = (
        UniqueConstraint("tenant_id", "consignee_key", "warehouse_code",
                         name="uq_bond_profiles_customer_warehouse"),
    )

    tenant_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False, index=True
    )
    #: Whose warehouse this is - the job's consignee, matched past punctuation and company form.
    consignee_key: Mapped[str] = mapped_column(String(255), nullable=False, index=True)

    # --- the warehouse itself -------------------------------------------------------------
    #: The customs warehouse code, e.g. CDL1R036. Part of the key: one customer, several.
    warehouse_code: Mapped[str] = mapped_column(String(60), nullable=False, default="")
    #: What to call this one on screen when a customer has more than one, e.g. "Kancheepuram".
    branch_label: Mapped[str] = mapped_column(String(120), nullable=False, default="")
    #: The importer's branch in the ERP that this warehouse is - "WH-7", "33", "ORAGADAM - BR-0" (several:
    #: comma-separated). ICEGATE's first copy of a BE fills this warehouse's pack when the BE's ERP job
    #: (ERP job register) is this importer at this branch (app/core/boe_first_copy.py). Empty: never by branch.
    erp_branch: Mapped[str] = mapped_column(String(255), nullable=False, default="", server_default="")
    #: The importer's name exactly as the forms print it (not necessarily the ERP's spelling).
    importer_name: Mapped[str] = mapped_column(String(255), nullable=False, default="")
    #: Address of the importer's warehouse where the goods are to be sent (form field 2).
    warehouse_address: Mapped[str] = mapped_column(Text, nullable=False, default="")
    #: Private bonded warehouse licence, e.g. "MOOWR - LIC NO 26/2023" and its date.
    licence_no: Mapped[str] = mapped_column(String(120), nullable=False, default="")
    licence_date: Mapped[str] = mapped_column(String(40), nullable=False, default="")
    iec_no: Mapped[str] = mapped_column(String(40), nullable=False, default="")
    #: The sentence the Space Certificate prints about this warehouse's permission - who
    #: granted it and under which file. Kept whole, because no two customers word it alike.
    permission_text: Mapped[str] = mapped_column(Text, nullable=False, default="",
                                                 server_default="")

    # --- the general bond this import is debited against ----------------------------------
    bond_no: Mapped[str] = mapped_column(String(60), nullable=False, default="")
    bond_date: Mapped[str] = mapped_column(String(40), nullable=False, default="")
    #: "59(2)" on most, "65(2)" on one of Foxconn's - printed into the covering sentence.
    bond_section: Mapped[str] = mapped_column(String(20), nullable=False, default="59(2)")
    #: The section the Hindi request line names - "धारा 67 के अधीन". 67 is the transfer between
    #: warehouses; Flextronics and Yuzhan print 67 here while their own footer prints 65.
    request_section: Mapped[str] = mapped_column(String(10), nullable=False, default="65",
                                                 server_default="65")
    #: The section the English footer names - "transfer of goods u/s 65 may be permitted".
    transfer_section: Mapped[str] = mapped_column(String(10), nullable=False, default="65")
    #: The year the general bond covers, as printed: "2023-24", "2025-2026".
    bond_year: Mapped[str] = mapped_column(String(20), nullable=False, default="")

    # --- things the Note for Order repeats -------------------------------------------------
    #: Where the goods are lying now - "DPD", "DP WORLD" (form field 1).
    cfs_name: Mapped[str] = mapped_column(String(120), nullable=False, default="")
    insurance_policy: Mapped[str] = mapped_column(Text, nullable=False, default="")
    insurance_valid_to: Mapped[str] = mapped_column(String(40), nullable=False, default="")

    # --- the Space Certificate --------------------------------------------------------------
    #: "block" (Flextronics: a label/value list) or "table" (Yuzhan: one row per shipment).
    space_cert_style: Mapped[str] = mapped_column(String(10), nullable=False, default="block")
    #: Who it is addressed to, as printed over several lines.
    space_cert_to: Mapped[str] = mapped_column(Text, nullable=False, default="")
    #: The importer's own letterhead footer, printed under the certificate.
    letterhead_footer: Mapped[str] = mapped_column(Text, nullable=False, default="")
    #: The customs broker named on the certificate - 4S's own name, kept configurable.
    cha_name: Mapped[str] = mapped_column(String(255), nullable=False, default="")

    #: Flextronics prints its letterhead across the TOP of the certificate; Yuzhan carries the
    #: company block at the foot. Both are real, so it is asked, not guessed from the layout.
    letterhead_at_top: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False,
                                                    server_default=false())

    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True,
                                            server_default=true())
