from fastapi import APIRouter

from app.api.v1.auth import router as auth_router
from app.api.v1.tenants import router as tenants_router
from app.api.v1.users import router as users_router
from app.api.v1.user_types import router as user_types_router
from app.api.v1.template_groups import router as template_groups_router
from app.api.v1.template_documents import router as template_documents_router
from app.api.v1.field_marks import router as field_marks_router
from app.api.v1.jobs import router as jobs_router
from app.api.v1.job_actions import router as job_actions_router
from app.api.v1.sales import router as sales_router
from app.api.v1.sales_onboarding import router as sales_onboarding_router
from app.api.v1.public_site import router as public_site_router
from app.api.v1.erp_register import router as erp_register_router
from app.api.v1.live_dashboard import router as live_dashboard_router
from app.api.v1.coverage import router as coverage_router
from app.api.v1.portal_themes import router as portal_themes_router
from app.api.v1.notifications import router as notifications_router
from app.api.v1.zip_passwords import router as zip_passwords_router
from app.api.v1.fixed_value_skills import router as fixed_value_skills_router
from app.api.v1.combined_descriptions import router as combined_descriptions_router
from app.api.v1.product_master import router as product_master_router
from app.api.v1.product_master_products import router as product_master_products_router
from app.api.v1.reviews import router as reviews_router
from app.api.v1.erp_scripts import router as erp_scripts_router
from app.api.v1.erp_branch_sessions import router as erp_branch_sessions_router
from app.api.v1.spare_login import router as spare_login_router
from app.api.v1.email import router as email_router
from app.api.v1.email_puller_mailboxes import router as email_puller_mailboxes_router
from app.api.v1.mail_table_runs import router as mail_table_runs_router
from app.api.v1.exbond_jobs import router as exbond_jobs_router
from app.api.v1.mail_intake import router as mail_intake_router
from app.api.v1.portal_intake import router as portal_intake_router
from app.api.v1.ooc_copies import router as ooc_copies_router
from app.api.v1.boe_first_copies import router as boe_first_copies_router
from app.api.v1.checklist_compare import router as checklist_compare_router
from app.api.v1.entry_browser import router as entry_browser_router
from app.api.v1.pending_mail import router as pending_mail_router
from app.api.v1.system_settings import router as system_settings_router
from app.api.v1.custom_filter_pages import router as custom_filter_pages_router
from app.api.v1.duplicate_emails import router as duplicate_emails_router
from app.api.v1.public_irn import router as public_irn_router
from app.api.v1.saas_finance import router as saas_finance_router
from app.api.v1.brain import router as brain_router
from app.api.v1.support import router as support_router
from app.api.v1.support_app import router as support_app_router
from app.api.v1.support_items import router as support_items_router
from app.api.v1.support_whatsapp import router as support_whatsapp_router
from app.api.v1.customer_tickets import router as customer_tickets_router
from app.api.v1.operator_app import router as operator_app_router
from app.api.v1.job_owners import router as job_owners_router
from app.api.v1.dsr import router as dsr_router
from app.api.v1.checklist_approval import router as checklist_approval_router
from app.api.v1.knowledge import router as knowledge_router
from app.api.v1.announcements import router as announcements_router
from app.api.v1.skills import router as skills_router
from app.api.v1.my_skills import router as my_skills_router
from app.api.v1.erp_screen_map import router as erp_screen_map_router
from app.api.v1.erp_learning import router as erp_learning_router
from app.api.v1.system_info import router as system_info_router
from app.api.v1.printing import agent_router as print_agent_router, router as printing_router
from app.api.v1.bi_whatsapp import internal_router as wa_internal_router, router as bi_whatsapp_router
from app.api.v1.erp_extension import admin_router as ext_admin_router, router as ext_router
from app.api.v1.erp_rules import router as erp_rules_router
from app.api.v1.manual_invoices import router as manual_invoices_router
from app.api.v1.expenses import router as expenses_router
from app.api.v1.invoice_email import router as invoice_email_router
from app.api.v1.payments import router as payments_router
from app.api.v1.wa_cloud import router as wa_cloud_router, webhook_router as wa_cloud_webhook_router
from app.api.v1.classifier_test import router as classifier_test_router
from app.api.v1.manager_app import router as manager_app_router
from app.api.v1.master_data_importer import router as master_data_importer_router
from app.api.v1.master_data_quotation import router as master_data_quotation_router
from app.api.v1.master_data_cth import router as master_data_cth_router
from app.api.v1.master_data_returnable import router as master_data_returnable_router
from app.api.v1.master_data_bond import router as master_data_bond_router
from app.api.v1.bond_documents import router as bond_documents_router
from app.api.v1.extraction_corrections import router as extraction_corrections_router
from app.api.v1.api_cost import router as api_cost_router
from app.api.v1.edocket import router as edocket_router
from app.api.v1.screen_designer import router as screen_designer_router
from app.api.v1.onboarding_erp import router as onboarding_erp_router
from app.api.v1.onboarding_erp_docs import router as onboarding_erp_docs_router
from app.api.v1.auto_erp import router as auto_erp_router
from app.api.v1.auto_erp_items import router as auto_erp_items_router
from app.api.v1.auto_numbers import router as auto_numbers_router
from app.api.v1.automatic_jobs import router as automatic_jobs_router
from app.api.v1.common_lists import router as common_lists_router
from app.api.v1.customs_tariff import router as customs_tariff_router
from app.api.v1.onboarding_template import router as onboarding_template_router

api_router = APIRouter(prefix="/api/v1")
api_router.include_router(auth_router)
api_router.include_router(zip_passwords_router)
api_router.include_router(fixed_value_skills_router)
api_router.include_router(combined_descriptions_router)
api_router.include_router(product_master_router)
api_router.include_router(product_master_products_router)
api_router.include_router(tenants_router)
api_router.include_router(users_router)
api_router.include_router(user_types_router)
api_router.include_router(template_groups_router)
api_router.include_router(template_documents_router)
api_router.include_router(field_marks_router)
api_router.include_router(jobs_router)
api_router.include_router(job_actions_router)
api_router.include_router(sales_router)
api_router.include_router(sales_onboarding_router)
api_router.include_router(public_site_router)
api_router.include_router(erp_register_router)
api_router.include_router(live_dashboard_router)
api_router.include_router(coverage_router)
api_router.include_router(portal_themes_router)
api_router.include_router(notifications_router)
api_router.include_router(reviews_router)
api_router.include_router(erp_scripts_router)
api_router.include_router(erp_branch_sessions_router)
api_router.include_router(spare_login_router)
api_router.include_router(email_router)
api_router.include_router(email_puller_mailboxes_router)
api_router.include_router(mail_table_runs_router)
api_router.include_router(exbond_jobs_router)
api_router.include_router(mail_intake_router)
api_router.include_router(portal_intake_router)
api_router.include_router(ooc_copies_router)
api_router.include_router(boe_first_copies_router)
api_router.include_router(checklist_compare_router)
api_router.include_router(entry_browser_router)
api_router.include_router(pending_mail_router)
api_router.include_router(system_settings_router)
api_router.include_router(custom_filter_pages_router)
api_router.include_router(duplicate_emails_router)
api_router.include_router(public_irn_router)
api_router.include_router(saas_finance_router)
api_router.include_router(support_items_router)
api_router.include_router(support_whatsapp_router)
api_router.include_router(customer_tickets_router)
api_router.include_router(brain_router)
api_router.include_router(support_router)
api_router.include_router(support_app_router)
api_router.include_router(operator_app_router)
api_router.include_router(job_owners_router)
api_router.include_router(dsr_router)
api_router.include_router(checklist_approval_router)
api_router.include_router(knowledge_router)
api_router.include_router(announcements_router)
api_router.include_router(skills_router)
api_router.include_router(my_skills_router)
api_router.include_router(erp_screen_map_router)
api_router.include_router(erp_learning_router)
api_router.include_router(system_info_router)
api_router.include_router(printing_router)
api_router.include_router(bi_whatsapp_router)
api_router.include_router(wa_internal_router)
api_router.include_router(ext_router)
api_router.include_router(ext_admin_router)
api_router.include_router(print_agent_router)
api_router.include_router(erp_rules_router)
api_router.include_router(manual_invoices_router)
api_router.include_router(expenses_router)
api_router.include_router(invoice_email_router)
api_router.include_router(payments_router)
api_router.include_router(wa_cloud_webhook_router)
api_router.include_router(wa_cloud_router)
# The native Manager app's own read-only API. Registered last because it is the newest,
# and kept as its own router so every route the app can reach is listed in one file.
api_router.include_router(manager_app_router)
api_router.include_router(master_data_importer_router)
api_router.include_router(master_data_quotation_router)
api_router.include_router(master_data_cth_router)
api_router.include_router(master_data_returnable_router)
api_router.include_router(master_data_bond_router)
api_router.include_router(bond_documents_router)
api_router.include_router(classifier_test_router)
api_router.include_router(extraction_corrections_router)
api_router.include_router(api_cost_router)
api_router.include_router(edocket_router)
api_router.include_router(screen_designer_router)
api_router.include_router(onboarding_erp_router)
api_router.include_router(onboarding_erp_docs_router)
api_router.include_router(auto_erp_router)
api_router.include_router(auto_erp_items_router)
api_router.include_router(customs_tariff_router)
api_router.include_router(common_lists_router)
api_router.include_router(automatic_jobs_router)
api_router.include_router(onboarding_template_router)
api_router.include_router(auto_numbers_router)
