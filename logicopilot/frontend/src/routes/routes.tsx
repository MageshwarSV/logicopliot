import { useEffect } from "react";
import { Navigate, Route, Routes, useParams } from "react-router-dom";
import { ProtectedRoute } from "../auth/ProtectedRoute";
import { LivePage } from "../pages/live/LivePage";
import { TenantCoveragePage } from "../pages/coverage/CoveragePages";
import { TvPage } from "../pages/live/TvPage";
import { DesignSystemPage } from "../pages/super-admin/DesignSystemPage";
import { LoginPage } from "../pages/LoginPage";
import { HomePage } from "../pages/HomePage";
import { NotAuthorizedPage } from "../pages/NotAuthorizedPage";
import { SuperAdminDashboard } from "../pages/super-admin/DashboardShell";
import { TenantsPage } from "../pages/super-admin/TenantsPage";
import { TenantAdminsPage } from "../pages/super-admin/TenantAdminsPage";
import { PlatformTeamPage } from "../pages/super-admin/PlatformTeamPage";
import { TemplateCreationWizard } from "../pages/super-admin/template-wizard/TemplateCreationWizard";
import { TemplateListPage } from "../pages/super-admin/TemplateListPage";
import { ErpScriptsPage } from "../pages/super-admin/ErpScriptsPage";
import { ErpScriptRecorderPage } from "../pages/super-admin/ErpScriptRecorderPage";
import { ErpEntryBrowserPage } from "../pages/super-admin/ErpEntryBrowserPage";
import { TenantAdminDashboard } from "../pages/tenant-admin/DashboardShell";
import { DataAccuracyDashboardPage } from "../pages/tenant-admin/DataAccuracyDashboardPage";
import { JobProcessingTimeDashboardPage } from "../pages/tenant-admin/JobProcessingTimeDashboardPage";
import { WorkforceProductivityDashboardPage } from "../pages/tenant-admin/WorkforceProductivityDashboardPage";
import { InvoicesPage } from "../pages/tenant-admin/InvoicesPage";
import { SubscriptionPlansPage } from "../pages/tenant-admin/SubscriptionPlansPage";
import { TenantReportsPage } from "../pages/tenant-admin/TenantReportsPage";
import { UserJobSummaryPage } from "../pages/tenant-admin/UserJobSummaryPage";
import { MastersPage } from "../pages/tenant-admin/MastersPage";
import { QuotationMasterDataPage } from "../pages/tenant-admin/QuotationMasterDataPage";
import { CthMasterDataPage } from "../pages/tenant-admin/CthMasterDataPage";
import { ReturnablePackagingPage } from "../pages/tenant-admin/ReturnablePackagingPage";
import { BondedWarehousesPage } from "../pages/tenant-admin/BondedWarehousesPage";
import { ImporterMasterDataPage } from "../pages/tenant-admin/ImporterMasterDataPage";
import { UsersPage } from "../pages/tenant-admin/UsersPage";
import { OperatorDashboard } from "../pages/operator/DashboardShell";
import { ManagerDashboard } from "../pages/manager/DashboardShell";
import { JobsPage } from "../pages/jobs/JobsPage";
import { DuplicateEmailsPage } from "../pages/jobs/DuplicateEmailsPage";
import { ExbondJobsPage } from "../pages/jobs/ExbondJobsPage";
import { JobRunPage } from "../pages/jobs/JobRunPage";
import { EDocketPage } from "../pages/jobs/EDocketPage";
import { BondDocumentsPage } from "../pages/jobs/BondDocumentsPage";
import { IrnPendingListPage } from "../pages/irn/IrnPendingListPage";
import { IrnPendingDetailPage } from "../pages/irn/IrnPendingDetailPage";
import { CustomerListPage } from "../pages/tenant-admin/CustomerListPage";
import { ZipPasswordsPage } from "../pages/tenant-admin/ZipPasswordsPage";
import { CombinedDescriptionsPage } from "../pages/settings/CombinedDescriptionsPage";
import { FixedValueSkillsSettingsPage } from "../pages/tenant-admin/FixedValueSkillsPage";
import { PrintersPage } from "../pages/tenant-admin/PrintersPage";
import { WhatsAppReportsPage } from "../pages/tenant-admin/WhatsAppReportsPage";
import { DsrPage } from "../pages/tenant-admin/DsrPage";
import { JobOwnersPage } from "../pages/tenant-admin/JobOwnersPage";
import { ChecklistApprovalPage } from "../pages/tenant-admin/ChecklistApprovalPage";
import { TrackingPage } from "../modules/tracking/TrackingPage";
import { MySkillsPage } from "../pages/tenant-admin/MySkillsPage";
import { DataTransformationPage } from "../pages/super-admin/DataTransformationPage";
import { DataTransformationDetailPage } from "../pages/super-admin/DataTransformationDetailPage";
import { PendingMailPage } from "../pages/super-admin/PendingMailPage";
import { SettingsPage } from "../pages/super-admin/SettingsPage";
import { EmailPullerPage } from "../pages/super-admin/EmailPullerPage";
import { MailIntakePage } from "../pages/super-admin/MailIntakePage";
import { OocCopiesPage } from "../pages/super-admin/OocCopiesPage";
import { FirstCopiesPage } from "../pages/super-admin/FirstCopiesPage";
import { OocForwardingPage } from "../pages/tenant-admin/OocForwardingPage";
import { ErpRegisterPage } from "../pages/super-admin/ErpRegisterPage";
import { BiSnapshotLibraryPage } from "../pages/super-admin/BiSnapshotLibraryPage";
import { FilterPagesPage } from "../pages/super-admin/FilterPagesPage";
import { DocumentProcessingPage } from "../pages/super-admin/DocumentProcessingPage";
import { ExtractionCorrectionsPage } from "../pages/super-admin/ExtractionCorrectionsPage";
import { ScreenDesignerPage } from "../pages/super-admin/ScreenDesignerPage";
import { ErpFieldMappingPage } from "../pages/super-admin/ErpFieldMappingPage";
import { OnboardingStartPage } from "../pages/super-admin/OnboardingStartPage";
import { ErpFieldConfigPage } from "../pages/super-admin/ErpFieldConfigPage";
import { OnboardingTemplateSettingsPage } from "../pages/super-admin/OnboardingTemplateSettingsPage";
import { OnboardingPromptsPage } from "../pages/super-admin/OnboardingPromptsPage";
import { ErpDocumentMappingPage } from "../pages/super-admin/ErpDocumentMappingPage";
import { ApiCostPage } from "../pages/super-admin/ApiCostPage";
import { AutomaticJobsPage } from "../pages/super-admin/AutomaticJobsPage";
import { CommonListsPage } from "../pages/super-admin/CommonListsPage";
import { CustomsTariffPage } from "../pages/super-admin/CustomsTariffPage";
import { DutyNotificationsPage } from "../pages/super-admin/DutyNotificationsPage";
import { ProductMasterSetupPage } from "../pages/super-admin/ProductMasterSetupPage";
import { ProductMasterPage } from "../pages/tenant-admin/ProductMasterPage";
import { BillingUsagePage } from "../pages/billing/BillingUsagePage";
import { AccountSettingsPage } from "../pages/AccountSettingsPage";
import { SaasFinanceDashboardPage } from "../pages/saas-finance/DashboardPage";
import { SaasFinanceBusinessPerformancePage } from "../pages/saas-finance/BusinessPerformancePage";
import { ErpColumnRulesPage } from "../pages/super-admin/ErpColumnRulesPage";
import { KnowledgeHubPage } from "../pages/knowledge/KnowledgeHub";
import { SkillStudioPage } from "../pages/skills/SkillStudio";
import { SKILL_STUDIO_ENABLED } from "../features/skillStudio";
import { SalesPortal } from "../pages/sales/SalesPortal";
import { SupportDashboardHub, SupportJobsHub, SupportRedirect, SupportReportsHub } from "../pages/support/SupportHubs";
import { SupportItemsPage } from "../pages/support/items/SupportItemsPage";
import { SupportItemNewPage } from "../pages/support/items/SupportItemNewPage";
import { SupportItemDetailPage } from "../pages/support/items/SupportItemDetailPage";
import { BrainCustomerPage } from "../pages/support/BrainCustomerPage";
import { BrainJobPage } from "../pages/support/BrainJobPage";
import { BrainTeamPage } from "../pages/support/BrainTeamPage";
import { WhatsAppInboxPage } from "../pages/support/WhatsAppInboxPage";
import { SupportTicketsDashboardPage } from "../pages/support/items/SupportTicketsDashboardPage";
import { SaasFinanceCustomersPage } from "../pages/saas-finance/CustomersPage";
import { SaasFinanceCustomerDetailPage } from "../pages/saas-finance/CustomerDetailPage";
import { SaasFinanceUsageBillingPage } from "../pages/saas-finance/UsageBillingPage";
import { SaasFinanceInvoicesPage } from "../pages/saas-finance/InvoicesPage";
import { SaasFinancePaymentsPage } from "../pages/saas-finance/PaymentsPage";
import { SaasFinanceExpensesPage } from "../pages/saas-finance/ExpensesPage";
import { ProfitLossPage } from "../pages/saas-finance/ProfitLossPage";
import { PaymentRemindersPage } from "../pages/saas-finance/PaymentRemindersPage";
import { SaasFinancePricingPlansPage } from "../pages/saas-finance/PricingPlansPage";
import { SaasFinanceReportsPage } from "../pages/saas-finance/ReportsPage";
import { SaasFinanceInvoicePrintPage } from "../pages/saas-finance/InvoicePrintPage";
import { SaasFinanceInvoiceSettingsPage } from "../pages/saas-finance/InvoiceSettingsPage";

export function AppRoutes() {
  return (
    <Routes>
      <Route path="/login" element={<LoginPage />} />
      <Route path="/not-authorized" element={<NotAuthorizedPage />} />
      <Route
        path="/super-admin"
        element={
          <ProtectedRoute allowedRoles={["super_admin"]}>
            <SuperAdminDashboard />
          </ProtectedRoute>
        }
      />
      <Route path="/super-admin/bi-snapshots" element={<ProtectedRoute allowedRoles={["super_admin"]}><BiSnapshotLibraryPage /></ProtectedRoute>} />
      <Route path="/super-admin/design-system" element={<ProtectedRoute allowedRoles={["super_admin"]}><DesignSystemPage /></ProtectedRoute>} />
      <Route
        path="/super-admin/tenants"
        element={
          <ProtectedRoute allowedRoles={["super_admin"]}>
            <TenantsPage />
          </ProtectedRoute>
        }
      />
      <Route
        path="/super-admin/tenant-admins"
        element={
          <ProtectedRoute allowedRoles={["super_admin"]}>
            <TenantAdminsPage />
          </ProtectedRoute>
        }
      />
      <Route
        path="/super-admin/platform-team"
        element={
          <ProtectedRoute allowedRoles={["super_admin"]}>
            <PlatformTeamPage />
          </ProtectedRoute>
        }
      />
      {/* The old combined "Users & Tenant Admins" page (split 2026-11-29) - old links still land somewhere sensible. */}
      <Route path="/super-admin/users" element={<Navigate to="/super-admin/tenant-admins" replace />} />
      <Route
        path="/super-admin/template-creation"
        element={
          <ProtectedRoute allowedRoles={["super_admin"]}>
            <TemplateCreationWizard />
          </ProtectedRoute>
        }
      />
      <Route
        path="/super-admin/template-list"
        element={
          <ProtectedRoute allowedRoles={["super_admin"]}>
            <TemplateListPage />
          </ProtectedRoute>
        }
      />
      <Route
        path="/super-admin/erp-scripts"
        element={
          <ProtectedRoute allowedRoles={["super_admin"]}>
            <ErpScriptsPage />
          </ProtectedRoute>
        }
      />
      <Route
        path="/super-admin/erp-scripts/:scriptId"
        element={
          <ProtectedRoute allowedRoles={["super_admin"]}>
            <ErpScriptRecorderPage />
          </ProtectedRoute>
        }
      />
      <Route
        path="/super-admin/entry-browser"
        element={
          <ProtectedRoute allowedRoles={["super_admin"]}>
            <ErpEntryBrowserPage />
          </ProtectedRoute>
        }
      />
      <Route
        path="/super-admin/pending-mail"
        element={
          <ProtectedRoute allowedRoles={["super_admin"]}>
            <PendingMailPage />
          </ProtectedRoute>
        }
      />
      <Route
        path="/super-admin/settings"
        element={
          <ProtectedRoute allowedRoles={["super_admin"]}>
            <SettingsPage />
          </ProtectedRoute>
        }
      />
      <Route
        path="/super-admin/settings/:tab"
        element={
          <ProtectedRoute allowedRoles={["super_admin"]}>
            <SettingsPage />
          </ProtectedRoute>
        }
      />
      <Route
        path="/super-admin/mail-intake"
        element={
          <ProtectedRoute allowedRoles={["super_admin"]}>
            <MailIntakePage />
          </ProtectedRoute>
        }
      />
      <Route
        path="/super-admin/erp-register"
        element={
          <ProtectedRoute allowedRoles={["super_admin"]}>
            <ErpRegisterPage />
          </ProtectedRoute>
        }
      />
      {/* ERP job register moved out of Skill Studio (16 Dec 2026) */}
      <Route path="/skills/register" element={<Navigate to="/super-admin/erp-register" replace />} />
      <Route
        path="/super-admin/first-copies"
        element={
          <ProtectedRoute allowedRoles={["super_admin"]}>
            <FirstCopiesPage />
          </ProtectedRoute>
        }
      />
      <Route
        path="/super-admin/ooc-copies"
        element={
          <ProtectedRoute allowedRoles={["super_admin"]}>
            <OocCopiesPage />
          </ProtectedRoute>
        }
      />
      <Route
        path="/super-admin/mail-intake/:sourceId"
        element={
          <ProtectedRoute allowedRoles={["super_admin"]}>
            <MailIntakePage />
          </ProtectedRoute>
        }
      />
      <Route
        path="/super-admin/email-puller"
        element={
          <ProtectedRoute allowedRoles={["super_admin"]}>
            <EmailPullerPage />
          </ProtectedRoute>
        }
      />
      <Route
        path="/super-admin/document-processing"
        element={
          <ProtectedRoute allowedRoles={["super_admin"]}>
            <DocumentProcessingPage />
          </ProtectedRoute>
        }
      />
      <Route
        path="/super-admin/filter-pages"
        element={
          <ProtectedRoute allowedRoles={["super_admin"]}>
            <FilterPagesPage />
          </ProtectedRoute>
        }
      />
      <Route
        path="/super-admin/erp-column-rules"
        element={
          <ProtectedRoute allowedRoles={["super_admin"]}>
            <ErpColumnRulesPage />
          </ProtectedRoute>
        }
      />
      {/* ERP Screen Map and ERP Learning moved into Skill Studio (2026-12-04); old links still work. */}
      <Route path="/super-admin/erp-screen-map" element={<Navigate to="/skills" replace />} />
      <Route path="/super-admin/erp-learning" element={<Navigate to="/skills" replace />} />
      <Route
        path="/super-admin/customs-tariff"
        element={
          <ProtectedRoute allowedRoles={["super_admin"]}>
            <CustomsTariffPage />
          </ProtectedRoute>
        }
      />
      <Route
        path="/super-admin/common-lists"
        element={
          <ProtectedRoute allowedRoles={["super_admin"]}>
            <CommonListsPage />
          </ProtectedRoute>
        }
      />
      <Route
        path="/super-admin/duty-notifications"
        element={
          <ProtectedRoute allowedRoles={["super_admin"]}>
            <DutyNotificationsPage />
          </ProtectedRoute>
        }
      />
      <Route
        path="/super-admin/product-master"
        element={
          <ProtectedRoute allowedRoles={["super_admin"]}>
            <ProductMasterSetupPage />
          </ProtectedRoute>
        }
      />
      {/* Fixed value skills moved to the Skills portal / Skill Studio (13 Dec 2026) */}
      <Route path="/tenant-admin/master-data/fixed-value-skills" element={<Navigate to="/my-skills/fixed" replace />} />
      <Route path="/super-admin/fixed-value-skills" element={<Navigate to="/skills/fixed" replace />} />
      <Route
        path="/tenant-admin/ooc-forwarding"
        element={
          <ProtectedRoute allowedRoles={["tenant_admin"]}>
            <OocForwardingPage />
          </ProtectedRoute>
        }
      />
      <Route
        path="/tenant-admin/master-data/customs-tariff"
        element={
          <ProtectedRoute allowedRoles={["tenant_admin"]}>
            <CustomsTariffPage readOnly />
          </ProtectedRoute>
        }
      />
      <Route
        path="/tenant-admin/master-data/product-master"
        element={
          <ProtectedRoute allowedRoles={["tenant_admin"]}>
            <ProductMasterPage />
          </ProtectedRoute>
        }
      />
      <Route
        path="/super-admin/automatic-jobs"
        element={
          <ProtectedRoute allowedRoles={["super_admin"]}>
            <AutomaticJobsPage />
          </ProtectedRoute>
        }
      />
      <Route
        path="/super-admin/api-cost"
        element={
          <ProtectedRoute allowedRoles={["super_admin"]}>
            <ApiCostPage />
          </ProtectedRoute>
        }
      />
      <Route
        path="/super-admin/extraction-corrections"
        element={
          <ProtectedRoute allowedRoles={["super_admin"]}>
            <ExtractionCorrectionsPage />
          </ProtectedRoute>
        }
      />
      {/* Templates > Screen Designer was removed from the menu (not used); old links open Step 5. */}
      {/* Templates > Template Creation: the onboarding area opens on Step 0. */}
      <Route path="/super-admin/onboarding" element={<Navigate to="/super-admin/onboarding/start" replace />} />
      <Route path="/super-admin/screen-designer" element={<Navigate to="/super-admin/onboarding/screen-designer" replace />} />
      <Route
        path="/super-admin/onboarding/erp-fields"
        element={
          <ProtectedRoute allowedRoles={["super_admin"]}>
            <ErpFieldMappingPage />
          </ProtectedRoute>
        }
      />
      <Route
        path="/super-admin/onboarding/field-config"
        element={
          <ProtectedRoute allowedRoles={["super_admin"]}>
            <ErpFieldConfigPage />
          </ProtectedRoute>
        }
      />
      <Route
        path="/super-admin/onboarding/prompts"
        element={
          <ProtectedRoute allowedRoles={["super_admin"]}>
            <OnboardingPromptsPage />
          </ProtectedRoute>
        }
      />
      <Route
        path="/super-admin/onboarding/template-settings"
        element={
          <ProtectedRoute allowedRoles={["super_admin"]}>
            <OnboardingTemplateSettingsPage />
          </ProtectedRoute>
        }
      />
      <Route
        path="/super-admin/onboarding/start"
        element={
          <ProtectedRoute allowedRoles={["super_admin"]}>
            <OnboardingStartPage />
          </ProtectedRoute>
        }
      />
      <Route
        path="/super-admin/onboarding/screen-designer"
        element={
          <ProtectedRoute allowedRoles={["super_admin"]}>
            <ScreenDesignerPage />
          </ProtectedRoute>
        }
      />
      <Route
        path="/super-admin/onboarding/document-mapping"
        element={
          <ProtectedRoute allowedRoles={["super_admin"]}>
            <ErpDocumentMappingPage />
          </ProtectedRoute>
        }
      />
      <Route
        path="/super-admin/spend-analytics"
        element={
          <ProtectedRoute allowedRoles={["super_admin"]}>
            <Navigate to="/super-admin/api-cost" replace />
          </ProtectedRoute>
        }
      />
      <Route
        path="/tenant-admin/billing"
        element={
          <ProtectedRoute allowedRoles={["tenant_admin"]}>
            <BillingUsagePage />
          </ProtectedRoute>
        }
      />
      <Route
        path="/tenant-admin"
        element={
          <ProtectedRoute allowedRoles={["tenant_admin"]}>
            <TenantAdminDashboard />
          </ProtectedRoute>
        }
      />
      <Route
        path="/tenant-admin/dashboard/accuracy"
        element={
          <ProtectedRoute allowedRoles={["tenant_admin"]}>
            <DataAccuracyDashboardPage />
          </ProtectedRoute>
        }
      />
      <Route
        path="/tenant-admin/dashboard/processing-time"
        element={
          <ProtectedRoute allowedRoles={["tenant_admin"]}>
            <JobProcessingTimeDashboardPage />
          </ProtectedRoute>
        }
      />
      <Route
        path="/tenant-admin/dashboard/workforce"
        element={
          <ProtectedRoute allowedRoles={["tenant_admin"]}>
            <WorkforceProductivityDashboardPage />
          </ProtectedRoute>
        }
      />
      <Route
        path="/tenant-admin/invoices"
        element={
          <ProtectedRoute allowedRoles={["tenant_admin"]}>
            <InvoicesPage />
          </ProtectedRoute>
        }
      />
      <Route
        path="/tenant-admin/invoices/:tenantId/:invoiceId/print"
        element={
          <ProtectedRoute allowedRoles={["tenant_admin"]}>
            <SaasFinanceInvoicePrintPage />
          </ProtectedRoute>
        }
      />
      <Route
        path="/tenant-admin/subscription"
        element={
          <ProtectedRoute allowedRoles={["tenant_admin"]}>
            <SubscriptionPlansPage />
          </ProtectedRoute>
        }
      />
      <Route
        path="/tenant-admin/reports"
        element={
          <ProtectedRoute allowedRoles={["tenant_admin"]}>
            <TenantReportsPage />
          </ProtectedRoute>
        }
      />
      <Route
        path="/tenant-admin/reports/user-jobs"
        element={
          <ProtectedRoute allowedRoles={["tenant_admin", "manager"]}>
            <UserJobSummaryPage />
          </ProtectedRoute>
        }
      />
      <Route
        path="/combined-descriptions"
        element={
          <ProtectedRoute allowedRoles={["operator", "gk2", "manager", "tenant_admin"]}>
            <CombinedDescriptionsPage />
          </ProtectedRoute>
        }
      />
      <Route
        path="/fixed-value-skills"
        element={
          <ProtectedRoute allowedRoles={["operator", "manager", "tenant_admin"]}>
            <FixedValueSkillsSettingsPage />
          </ProtectedRoute>
        }
      />
      <Route
        path="/tenant-admin/master-data/zip-passwords"
        element={
          <ProtectedRoute allowedRoles={["tenant_admin"]}>
            <ZipPasswordsPage />
          </ProtectedRoute>
        }
      />
      <Route
        path="/tenant-admin/customers"
        element={
          <ProtectedRoute allowedRoles={["tenant_admin"]}>
            <CustomerListPage />
          </ProtectedRoute>
        }
      />
      <Route
        path="/tenant-admin/masters"
        element={
          <ProtectedRoute allowedRoles={["tenant_admin"]}>
            <MastersPage />
          </ProtectedRoute>
        }
      />
      <Route
        path="/tenant-admin/master-data/importer"
        element={
          <ProtectedRoute allowedRoles={["tenant_admin"]}>
            <ImporterMasterDataPage />
          </ProtectedRoute>
        }
      />
      <Route
        path="/tenant-admin/master-data/quotation"
        element={
          <ProtectedRoute allowedRoles={["tenant_admin"]}>
            <QuotationMasterDataPage />
          </ProtectedRoute>
        }
      />
      <Route
        path="/tenant-admin/master-data/cth"
        element={
          <ProtectedRoute allowedRoles={["tenant_admin"]}>
            <CthMasterDataPage />
          </ProtectedRoute>
        }
      />
      <Route
        path="/tenant-admin/master-data/returnable"
        element={
          <ProtectedRoute allowedRoles={["tenant_admin"]}>
            <ReturnablePackagingPage />
          </ProtectedRoute>
        }
      />
      <Route
        path="/tenant-admin/master-data/bonded-warehouses"
        element={
          <ProtectedRoute allowedRoles={["tenant_admin"]}>
            <BondedWarehousesPage />
          </ProtectedRoute>
        }
      />
      {/* Skills from Checklists moved into the Skills portal (13 Dec 2026): old links open the new place */}
      <Route path="/checklist-skills" element={<Navigate to="/my-skills/checklists" replace />} />
      <Route path="/checklist-skills/:batchId" element={<ChecklistRedirect />} />
      <Route
        path="/my-skills/*"
        element={
          <ProtectedRoute allowedRoles={["tenant_admin", "manager"]}>
            <MySkillsPage />
          </ProtectedRoute>
        }
      />
      <Route
        path="/tracking"
        element={
          <ProtectedRoute allowedRoles={["tenant_admin", "manager", "operator"]}>
            <TrackingPage />
          </ProtectedRoute>
        }
      />
      <Route
        path="/tenant-admin/tracking"
        element={
          <ProtectedRoute allowedRoles={["tenant_admin", "manager"]}>
            <TrackingPage />
          </ProtectedRoute>
        }
      />
      <Route
        path="/tenant-admin/printers"
        element={
          <ProtectedRoute allowedRoles={["tenant_admin"]}>
            <PrintersPage />
          </ProtectedRoute>
        }
      />
      <Route
        path="/tenant-admin/dsr"
        element={
          <ProtectedRoute allowedRoles={["tenant_admin"]}>
            <DsrPage />
          </ProtectedRoute>
        }
      />
      <Route
        path="/tenant-admin/whatsapp-reports"
        element={
          <ProtectedRoute allowedRoles={["tenant_admin"]}>
            <WhatsAppReportsPage />
          </ProtectedRoute>
        }
      />
      <Route
        path="/tenant-admin/checklist-approval"
        element={
          <ProtectedRoute allowedRoles={["tenant_admin", "manager"]}>
            <ChecklistApprovalPage />
          </ProtectedRoute>
        }
      />
      <Route
        path="/tenant-admin/job-owners"
        element={
          <ProtectedRoute allowedRoles={["tenant_admin", "manager"]}>
            <JobOwnersPage />
          </ProtectedRoute>
        }
      />
      <Route
        path="/tenant-admin/users"
        element={
          <ProtectedRoute allowedRoles={["tenant_admin"]}>
            <UsersPage />
          </ProtectedRoute>
        }
      />
      <Route
        path="/super-admin/data-transformation"
        element={
          <ProtectedRoute allowedRoles={["super_admin"]}>
            <DataTransformationPage />
          </ProtectedRoute>
        }
      />
      <Route
        path="/super-admin/data-transformation/:groupId"
        element={
          <ProtectedRoute allowedRoles={["super_admin"]}>
            <DataTransformationDetailPage />
          </ProtectedRoute>
        }
      />
      <Route
        path="/operator"
        element={
          <ProtectedRoute allowedRoles={["operator"]}>
            <OperatorDashboard />
          </ProtectedRoute>
        }
      />
      <Route
        path="/manager"
        element={
          <ProtectedRoute allowedRoles={["manager"]}>
            <ManagerDashboard />
          </ProtectedRoute>
        }
      />
      <Route
        path="/jobs"
        element={
          <ProtectedRoute allowedRoles={["operator", "super_admin", "admin", "gk2", "manager", "tenant_admin"]}>
            <JobsPage />
          </ProtectedRoute>
        }
      />
      {/* "Duplicate Jobs" (renamed from Duplicate Emails 2026-11-30); old links still land here. */}
      <Route
        path="/duplicate-jobs"
        element={
          <ProtectedRoute allowedRoles={["operator", "super_admin", "admin", "gk2", "manager", "tenant_admin"]}>
            <DuplicateEmailsPage />
          </ProtectedRoute>
        }
      />
      <Route path="/duplicate-emails" element={<Navigate to="/duplicate-jobs" replace />} />
      {/* Ex-Bond Jobs: who may open it is the Super Admin's per-user switch (checked by the API). */}
      <Route
        path="/exbond-jobs"
        element={
          <ProtectedRoute allowedRoles={["operator", "super_admin", "admin", "gk2", "manager", "tenant_admin"]}>
            <ExbondJobsPage />
          </ProtectedRoute>
        }
      />
      <Route
        path="/jobs/:jobId"
        element={
          <ProtectedRoute allowedRoles={["operator", "super_admin", "admin", "gk2", "manager", "tenant_admin", "support"]}>
            <JobRunPage />
          </ProtectedRoute>
        }
      />
      {/* The small window Job Buddy (the ERP extension) opens for a job that did not go into the ERP */}
      <Route
        path="/fix/:jobId"
        element={
          <ProtectedRoute allowedRoles={["operator", "super_admin", "gk2", "manager", "tenant_admin"]}>
            <JobRunPage popup />
          </ProtectedRoute>
        }
      />
      <Route
        path="/jobs/:jobId/e-docket"
        element={
          <ProtectedRoute allowedRoles={["operator", "super_admin", "admin", "gk2", "manager", "tenant_admin", "support"]}>
            <EDocketPage />
          </ProtectedRoute>
        }
      />
      <Route
        path="/jobs/:jobId/bond-documents"
        element={
          <ProtectedRoute allowedRoles={["operator", "super_admin", "admin", "gk2", "manager", "tenant_admin", "support"]}>
            <BondDocumentsPage />
          </ProtectedRoute>
        }
      />
      <Route
        path="/account"
        element={
          <ProtectedRoute allowedRoles={["super_admin", "tenant_admin", "admin", "operator", "gk2", "manager", "saas_finance", "support"]}>
            <AccountSettingsPage />
          </ProtectedRoute>
        }
      />
      <Route
        path="/sales/*"
        element={
          <ProtectedRoute allowedRoles={["sales", "super_admin"]}>
            <SalesPortal />
          </ProtectedRoute>
        }
      />
      <Route
        path="/support"
        element={
          <ProtectedRoute allowedRoles={["support"]}>
            <SupportDashboardHub />
          </ProtectedRoute>
        }
      />
      <Route
        path="/support/issues"
        element={
          <ProtectedRoute allowedRoles={["support"]}>
            <SupportRedirect to="/support/jobs" tab="attention" />
          </ProtectedRoute>
        }
      />
      <Route
        path="/support/health"
        element={
          <ProtectedRoute allowedRoles={["support"]}>
            <SupportRedirect to="/support" tab="health" />
          </ProtectedRoute>
        }
      />
      <Route
        path="/support/performance"
        element={
          <ProtectedRoute allowedRoles={["support"]}>
            <SupportRedirect to="/support/reports" tab="performance" />
          </ProtectedRoute>
        }
      />
      <Route
        path="/support/jobs"
        element={
          <ProtectedRoute allowedRoles={["support"]}>
            <SupportJobsHub />
          </ProtectedRoute>
        }
      />
      <Route
        path="/support/user-summary"
        element={
          <ProtectedRoute allowedRoles={["support"]}>
            <SupportRedirect to="/support/reports" tab="users" />
          </ProtectedRoute>
        }
      />
      <Route
        path="/support/customers"
        element={
          <ProtectedRoute allowedRoles={["support"]}>
            <SupportRedirect to="/support/reports" tab="customers" />
          </ProtectedRoute>
        }
      />
      <Route
        path="/support/activity"
        element={
          <ProtectedRoute allowedRoles={["support"]}>
            <SupportRedirect to="/support/reports" tab="log" />
          </ProtectedRoute>
        }
      />
      <Route
        path="/saas-finance"
        element={
          <ProtectedRoute allowedRoles={["saas_finance"]}>
            <SaasFinanceDashboardPage />
          </ProtectedRoute>
        }
      />
      <Route
        path="/saas-finance/business-performance"
        element={
          <ProtectedRoute allowedRoles={["saas_finance"]}>
            <SaasFinanceBusinessPerformancePage />
          </ProtectedRoute>
        }
      />
      <Route
        path="/saas-finance/customers"
        element={
          <ProtectedRoute allowedRoles={["saas_finance"]}>
            <SaasFinanceCustomersPage />
          </ProtectedRoute>
        }
      />
      <Route
        path="/saas-finance/customers/:tenantId"
        element={
          <ProtectedRoute allowedRoles={["saas_finance"]}>
            <SaasFinanceCustomerDetailPage />
          </ProtectedRoute>
        }
      />
      <Route
        path="/saas-finance/usage-billing"
        element={
          <ProtectedRoute allowedRoles={["saas_finance"]}>
            <SaasFinanceUsageBillingPage />
          </ProtectedRoute>
        }
      />
      <Route
        path="/saas-finance/invoices"
        element={
          <ProtectedRoute allowedRoles={["saas_finance"]}>
            <SaasFinanceInvoicesPage />
          </ProtectedRoute>
        }
      />
      <Route
        path="/saas-finance/invoices/:tenantId/:invoiceId/print"
        element={
          <ProtectedRoute allowedRoles={["saas_finance", "super_admin"]}>
            <SaasFinanceInvoicePrintPage />
          </ProtectedRoute>
        }
      />
      <Route
        path="/saas-finance/payments"
        element={
          <ProtectedRoute allowedRoles={["saas_finance"]}>
            <SaasFinancePaymentsPage />
          </ProtectedRoute>
        }
      />
      <Route
        path="/saas-finance/ai-cost"
        element={
          <ProtectedRoute allowedRoles={["saas_finance"]}>
            <ApiCostPage />
          </ProtectedRoute>
        }
      />
      <Route
        path="/saas-finance/expenses"
        element={
          <ProtectedRoute allowedRoles={["saas_finance"]}>
            <SaasFinanceExpensesPage />
          </ProtectedRoute>
        }
      />
      <Route
        path="/saas-finance/payment-reminders"
        element={
          <ProtectedRoute allowedRoles={["saas_finance"]}>
            <PaymentRemindersPage />
          </ProtectedRoute>
        }
      />
      <Route
        path="/saas-finance/profit-loss"
        element={
          <ProtectedRoute allowedRoles={["saas_finance"]}>
            <ProfitLossPage />
          </ProtectedRoute>
        }
      />
      <Route
        path="/saas-finance/invoice-settings"
        element={
          <ProtectedRoute allowedRoles={["saas_finance", "super_admin"]}>
            <SaasFinanceInvoiceSettingsPage />
          </ProtectedRoute>
        }
      />
      <Route
        path="/saas-finance/pricing-plans"
        element={
          <ProtectedRoute allowedRoles={["saas_finance"]}>
            <SaasFinancePricingPlansPage />
          </ProtectedRoute>
        }
      />
      <Route
        path="/saas-finance/reports"
        element={
          <ProtectedRoute allowedRoles={["saas_finance"]}>
            <SaasFinanceReportsPage />
          </ProtectedRoute>
        }
      />
      <Route
        path="/skills/*"
        element={
          SKILL_STUDIO_ENABLED ? (
            <ProtectedRoute allowedRoles={["super_admin"]}>
              <SkillStudioPage />
            </ProtectedRoute>
          ) : <Navigate to="/" replace />
        }
      />
      <Route
        path="/knowledge/*"
        element={
          <ProtectedRoute allowedRoles={["super_admin"]}>
            <KnowledgeHubPage />
          </ProtectedRoute>
        }
      />
      {/* Standalone and deliberately UNPROTECTED - no login screen. Reachable only by pasting
          this exact link (it must carry ?key=...) - see app/api/v1/public_irn.py on the
          backend for what actually gates access. Never linked from the normal job screens or
          any sidebar navigation. */}
      <Route path="/irn-pending" element={<IrnPendingListPage />} />
      <Route path="/irn-pending/:jobId" element={<IrnPendingDetailPage />} />
      {/* Public home page; a signed-in user is sent on to their own portal. */}
      <Route path="/" element={<HomePage />} />
      {/* Public case studies are static pages in public/case-studies/<name>.html (no login);
          the short address /case-studies/<name> forwards there. */}
      <Route path="/case-studies/:name" element={<CaseStudyRedirect />} />
      {/* The live dashboard on an office TV: a screen link, no login, counts only. */}
      <Route path="/tv/:token" element={<TvPage />} />
      <Route path="/support/whatsapp" element={<ProtectedRoute allowedRoles={["support"]}><WhatsAppInboxPage /></ProtectedRoute>} />
      <Route path="/support/items" element={<ProtectedRoute allowedRoles={["support", "developer"]}><SupportItemsPage /></ProtectedRoute>} />
      <Route path="/support/items/archived" element={<ProtectedRoute allowedRoles={["support", "developer"]}><SupportItemsPage archived /></ProtectedRoute>} />
      <Route path="/support/items/dashboard" element={<ProtectedRoute allowedRoles={["support", "developer"]}><SupportTicketsDashboardPage /></ProtectedRoute>} />
      <Route path="/support/items/new" element={<ProtectedRoute allowedRoles={["support", "developer"]}><SupportItemNewPage /></ProtectedRoute>} />
      <Route path="/support/items/:itemId" element={<ProtectedRoute allowedRoles={["support", "developer"]}><SupportItemDetailPage /></ProtectedRoute>} />
      <Route path="/support/coverage" element={<ProtectedRoute allowedRoles={["support"]}><SupportRedirect to="/support/reports" tab="growth" /></ProtectedRoute>} />
      <Route path="/support/brain" element={<ProtectedRoute allowedRoles={["support"]}><BrainTeamPage /></ProtectedRoute>} />
      <Route path="/support/brain/job/:tenantId/:jobId" element={<ProtectedRoute allowedRoles={["support"]}><BrainJobPage /></ProtectedRoute>} />
      <Route path="/support/brain/customer" element={<ProtectedRoute allowedRoles={["support"]}><BrainCustomerPage /></ProtectedRoute>} />
      <Route path="/support/reports" element={<ProtectedRoute allowedRoles={["support"]}><SupportReportsHub /></ProtectedRoute>} />
      <Route path="/tenant-admin/coverage" element={<ProtectedRoute allowedRoles={["tenant_admin", "manager"]}><TenantCoveragePage /></ProtectedRoute>} />
      <Route
        path="/tenant-admin/live"
        element={
          <ProtectedRoute allowedRoles={["tenant_admin"]}>
            <LivePage />
          </ProtectedRoute>
        }
      />
      <Route path="*" element={<Navigate to="/login" replace />} />
    </Routes>
  );
}

function CaseStudyRedirect() {
  const { name = "" } = useParams();
  useEffect(() => { window.location.replace(`/case-studies/${encodeURIComponent(name)}.html${window.location.hash}`); }, [name]);
  return null;
}

/** /checklist-skills/<id or "new"> -> the same comparison in the Skills portal. */
function ChecklistRedirect() {
  const { batchId } = useParams();
  return <Navigate to={`/my-skills/checklists/${batchId ?? ""}`} replace />;
}
