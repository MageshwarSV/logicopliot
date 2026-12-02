from sqlalchemy import Boolean, ForeignKey, String, Text, UniqueConstraint, false, true
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base_class import Base
from app.models.mixins import TimestampMixin, UUIDPrimaryKeyMixin


class ReturnableRowDefault(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    """What ONE row field should say on a returnable-packaging line, for ONE customer.

    An invoice's second "DETAILS OF RETURNABLE PACKAGING" table prints only a material number,
    a container marking, a count and a price. Everything else a customs line needs - what the
    crate is called, its unit of measure, where it came from - is printed nowhere, and it is
    the same answer on every shipment from that customer. Allison's crates, for example, are
    always NOS, always US, and are always to be described as
    "DURABLE CONTAINERS- FOR RE- EXPORT PLASTIC CRATES MATERIAL #.../CNTR#...".

    So it is not extraction and it is not a guess: it is per-customer reference data, and it
    belongs where the customer's other reference data is - Tenant Admin > Master Data. One row
    here names one field (`label_name`, a row field of that template) and what to put in it
    (`value_pattern`). The pattern may quote this line's OWN other values by field label in
    braces, which is the only way a description can carry the crate's material and container
    code: "... MATERIAL #{item_material_code}/CNTR#{Customer Part code}".

    Deliberately a free list of field/value rules rather than three fixed columns: label names
    differ from template to template (Rule 2 - configurable, not hardcoded), and the next
    customer will want a fourth field nobody has thought of yet.
    """

    __tablename__ = "returnable_row_defaults"
    __table_args__ = (
        UniqueConstraint("group_id", "consignee_key", "label_name",
                         name="uq_returnable_row_defaults_field"),
    )

    tenant_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False, index=True
    )
    group_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("template_groups.id", ondelete="CASCADE"), nullable=False, index=True
    )
    #: WHOSE crate lines this rule is for - the job's consignee, exact text, as
    #: returnable_defaults.job_consignee reads it. Empty means every customer of the template.
    #: One template is not one customer (Sea import carries 11 consignees on SIT, Air import
    #: 28), so without this a rule would put one customer's wording on another's declaration.
    #: A rule naming a consignee beats the template-wide rule for that same field.
    consignee_key: Mapped[str] = mapped_column(String(255), nullable=False, default="",
                                               server_default="", index=True)
    #: The row field this rule fills - a field_marks.label_name of that template's documents.
    label_name: Mapped[str] = mapped_column(String(100), nullable=False)
    #: What to put in it. {another_label} is replaced with this same line's value for that field.
    value_pattern: Mapped[str] = mapped_column(Text, nullable=False, default="")
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True, server_default=true())
    #: Use this value even when the line already has one. Off by default: a value the invoice
    #: itself printed is the declaration. On for a field the table never prints but the row
    #: reader fills anyway - the country of origin of a crate, which it copies from the goods.
    always_apply: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False,
                                               server_default=false())
