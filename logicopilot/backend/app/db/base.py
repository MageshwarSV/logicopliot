"""Imported by Alembic's env.py so autogenerate can see every model via Base.metadata."""

from app.db.base_class import Base  # noqa: F401
from app.models.tenant import Tenant  # noqa: F401
from app.models.user import User  # noqa: F401
from app.models.user_type import UserType  # noqa: F401
from app.models.refresh_token import RefreshToken  # noqa: F401
from app.models.template_group import TemplateGroup  # noqa: F401
from app.models.template_document import TemplateDocument  # noqa: F401
from app.models.field_mark import FieldMark  # noqa: F401
from app.models.notification_read import NotificationRead  # noqa: F401
from app.models.announcement_seen import AnnouncementSeen  # noqa: F401
from app.models.cross_doc_link import CrossDocLink  # noqa: F401
from app.models.job import Job, JobDocument, JobFieldValue, UnclassifiedFile, UnmatchedUploadPage  # noqa: F401
from app.models.template_review import TemplateReview  # noqa: F401
from app.models.user_template import UserTemplateAssignment  # noqa: F401
from app.models.erp_access import ErpAccessRequest  # noqa: F401
from app.models.erp_script import ErpScript  # noqa: F401
from app.models.erp_branch_session import ErpBranchSession  # noqa: F401
from app.models.mail_table_run import MailTableRun, MailTableRunItem  # noqa: F401
from app.models.erp_branch_session_user import ErpBranchSessionUser  # noqa: F401
from app.models.custom_field import CustomField  # noqa: F401
from app.models.custom_field_reference import CustomFieldReferenceValue  # noqa: F401
from app.models.composite_consignee_default import CompositeFieldConsigneeDefault  # noqa: F401
from app.models.document_sample import DocumentSample  # noqa: F401
from app.models.supporting_document import SupportingDocument  # noqa: F401
from app.models.job_irn_signature import JobIrnSignature  # noqa: F401
from app.models.job_failure import JobFailureReport  # noqa: F401
from app.models.duplicate_email import DuplicateEmail  # noqa: F401
from app.models.email_seen import EmailSeen  # noqa: F401
from app.models.job_event import JobEvent  # noqa: F401
from app.models.support_activity import SupportActivity  # noqa: F401
from app.models.value_fix import ValueFix, ValueFixWatch  # noqa: F401
from app.models.auto_number import AutoNumberIssue, AutoNumberSeries  # noqa: F401
from app.models.bi_whatsapp import BiChannel, BiDestination, BiLibraryItem, BiRender, BiSchedule, BiSend, BiSettings  # noqa: F401
from app.models.wa_cloud import WaCloudMessage, WaCloudStatusEvent  # noqa: F401
from app.models.support_whatsapp import SupportWaChannel, SupportWaGroup, SupportWaMessage, SupportWaQuestion, SupportWaReport  # noqa: F401
from app.models.addon_usage import AddonUsage  # noqa: F401
from app.models.ooc_copies import OocCharge, OocCopy, OocMailbox, OocQuotationEmail, OocSendLog  # noqa: F401
from app.models.boe_first_copy import BoeFirstCopy  # noqa: F401
from app.models.container_place import ContainerPlace, IgmContainer, JobMailFind  # noqa: F401
from app.models.dsr import DsrCell, DsrProfile, DsrSend, ErpJobDetail  # noqa: F401
from app.models.erp_extension import ErpObservation, ExtDevice, ExtSettings  # noqa: F401
from app.models.sales import SalesActivity, SalesAppointment, SalesContact, SalesCollectRun, SalesCustomer, SalesDailyPick, SalesErp, SalesFollowUp, SalesGoal, SalesLead, SalesMember, SalesProposal, SalesPushLog, SalesPushSubscription, SalesTarget  # noqa: F401
from app.models.sales_onboarding import SalesOnboarding  # noqa: F401
import app.core.sales_erp  # noqa: F401,E402 - its save hook files every lead's ERP under the ERP list
from app.models.support_app import SupportDevice, SupportKnownIssue  # noqa: F401
from app.models.support_item import SupportItem, SupportItemFile, SupportItemNote  # noqa: F401
from app.models.operator_app import OperatorDevice  # noqa: F401
from app.models.checklist_approval import ApprovalContact, ChecklistMailSettings, ChecklistSend  # noqa: F401
from app.models.mail_intake import MailGapRun, MailIntakeLog, MailIntakeRule, MailIntakeSource, MailRuleSuggestion  # noqa: F401
from app.models.portal_intake import PortalRoute, PortalShipment, PortalSource  # noqa: F401
from app.models.checklist_compare import ChecklistBatch, ChecklistBatchJob, ChecklistUpload  # noqa: F401
from app.models.print_agent import PrintAgent, Printer, PrintJob, PrintProfile  # noqa: F401
from app.models.manual_invoice import ManualInvoice  # noqa: F401
from app.models.job_deletion import JobDeletion  # noqa: F401
from app.models.field_value_edit import FieldValueEdit  # noqa: F401
from app.models.prompt_change import PromptChange  # noqa: F401
from app.models.api_cost import ApiCostDaily, ApiCostDailyCustomer, ApiCostRun, ApiTestSpend, OpenAICredit, SitAiCostDaily  # noqa: F401
from app.models.common_list import CommonListChange, CommonListItem  # noqa: F401
from app.models.customs_tariff import CthTariffSuggestion, CustomsTariff, CustomsTariffUpload  # noqa: F401
from app.models.pending_email import PendingEmail  # noqa: F401
from app.models.system_setting import SystemSetting  # noqa: F401
from app.models.custom_filter_page import CustomFilterPage  # noqa: F401
from app.models.tenant_billing_config import TenantBillingConfig  # noqa: F401
from app.models.invoice import Invoice  # noqa: F401
from app.models.billable_page_event import BillablePageEvent  # noqa: F401
from app.models.openai_api_key import OpenAIApiKey  # noqa: F401
from app.models.tenant_extraction_config import TenantExtractionConfig  # noqa: F401
from app.models.archive_password import ArchivePassword  # noqa: F401
from app.models.invoice_settings import InvoiceSettings  # noqa: F401
from app.models.invoice_payment import InvoicePayment  # noqa: F401
from app.models.screen_layout import ScreenLayout, ScreenLayoutHistory  # noqa: F401
from app.models.erp_mapping import ErpDocSample, ErpField, ErpFieldMark, ErpMappingHistory, ErpWorkbook  # noqa: F401
from app.models.skill import Skill, SkillJobCheck, SkillNote, SkillRequest, SkillRule, SkillSet  # noqa: F401
from app.models.returnable_default import ReturnableRowDefault  # noqa: F401
from app.models.bond_profile import BondProfile  # noqa: F401
from app.models.erp_screen_map import ErpMapElement, ErpMapLink, ErpMapRun, ErpMapScreen, ErpScreenMap  # noqa: F401
from app.models.erp_learning import (  # noqa: F401
    ErpCorrection, ErpFieldLink, ErpJobSnapshot, ErpLearningRun, ErpSkipField, ErpValueMap, ErpWorkPath)
from app.models.erp_job_register import ErpJobRegister  # noqa: F401
from app.models.cargora_brain import BrainJobCheck, BrainSetting  # noqa: F401
from app.models.dashboard_screen import DashboardScreen  # noqa: F401
from app.models.fixed_value_skill import FixedValueSkill, FixedValueSkillChange, FixedValueSkillHide, FixedValueSkillUse  # noqa: F401
from app.models.product_master import (  # noqa: F401
    DutyNotification, DutyType, Product, ProductDutyTreatment, ProductExtraField, ProductMasterChange,
    ProductColumnMapping, ProductImport, ProductLookupCheck, ProductMasterSwitch, ProductOutputMapping,
    ProductShadowLine)

# Importing this installs the before_flush listener that writes a job's history. It
# lives here so every entry point that touches the database gets it - the API, the
# email poller thread and the background ERP runner alike.
import app.db.job_history  # noqa: F401,E402
from app.models.expense import Expense, ExpenseCategory, FinanceCash, FinanceIncome, RecurringExpense, Staff  # noqa: F401
