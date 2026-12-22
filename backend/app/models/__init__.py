from app.models.agent import AgentActivityLog, AgentAlert, AgentCollectionSequence, AgentJob
from app.models.agent_anomaly import AgentAnomaly
from app.models.agent_run_step import AgentRunStep
from app.models.agent_schedule import AgentSchedule
from app.models.outgoing_copy import OutgoingCopy
from app.models.payroll_report import (
    PAYROLL_EMPLOYEE_STATUSES,
    VACATION_STATUSES,
    PayrollEmployeeStatusChange,
    PayrollPriorYearFigures,
    PayrollVacation,
    PayrollVacationEntitlement,
    PayrollVacationPayment,
    PayrollRate,
    PayrollReportEmployee,
    PayrollRuleSet,
    PayrollWeek,
    PayrollWeekLine,
    PayrollWeekResult,
)
from app.models.payroll_hours_question import (
    OPEN,
    STATUSES,
    PayrollHoursQuestion,
)
from app.models.payroll_punch_change import (
    OT_RULE_DAILY,
    PayrollPunchChange,
)
from app.models.payroll_question_grant import PayrollQuestionGrant
from app.models.payroll_inbound import (
    ACCEPTING_OUTCOMES,
    OUTCOMES,
    RELEASE_REASONS,
    RETENTION_STATES,
    RETRY_RETENTION_DAYS,
    SOURCES,
    InboundPayrollMessage,
    PayrollInboundAddress,
    PayrollInboundAttachment,
)
from app.models.user_two_step import UserRecoveryCode, UserTwoStep
from app.models.period_lock import PeriodLock
from app.models.accounting_analysis import (
    TenantAccountingAnalysis,
    TenantAccountingImportStaging,
    TenantAlert,
    TenantGLMapping,
)
from app.models.accounting_connection import AccountingConnection
from app.models.announcement import Announcement
from app.models.ap_settings import APSettings
from app.models.announcement_read import AnnouncementRead
from app.models.assistant_profile import AssistantProfile
from app.models.api_key import ApiKey
from app.models.api_key_usage import ApiKeyUsage
from app.models.activity_log import ActivityLog
from app.models.ai_name_suggestion import AiNameSuggestion
from app.models.ai_pattern_alert import AiPatternAlert
from app.models.ai_settings import AiSettings, UserAiPreferences
from app.models.audit_log import AuditLog
from app.models.balance_adjustment import BalanceAdjustment
from app.models.batch_ticket import BatchTicket
from app.models.bom import BillOfMaterials, BOMLine
from app.models.company import Company
from app.models.company_entity import CompanyEntity
from app.models.company_migration_review import CompanyMigrationReview
from app.models.company_module import CompanyModule
from app.models.contact import Contact
from app.models.crm_opportunity import CrmOpportunity
from app.models.crm_settings import CrmSettings
from app.models.manufacturer_company_profile import ManufacturerCompanyProfile
from app.models.capture_session import CaptureSession
from app.models.cemetery import Cemetery
from app.models.cemetery_directory import CemeteryDirectory
from app.models.cemetery_directory_selection import CemeteryDirectorySelection
from app.models.cemetery_directory_fetch_log import CemeteryDirectoryFetchLog
from app.models.customer import Customer
from app.models.daily_note import DailyNote
from app.models.note_fragment_deferral import NoteFragmentDeferral
from app.models.note_fragment_render import NoteFragmentRender
from app.models.note_settled_record import NoteSettledRecord
from app.models.customer_accounting_mapping import CustomerAccountingMapping
from app.models.funeral_home_cemetery_history import FuneralHomeCemeteryHistory
from app.models.historical_order_import import HistoricalOrder, HistoricalOrderImport
from app.models.import_staging_company import ImportStagingCompany
from app.models.customer_contact import CustomerContact
from app.models.customer_note import CustomerNote
from app.models.carrier import Carrier
from app.models.charge_library_item import ChargeLibraryItem
from app.models.cure_schedule import CureSchedule
from app.models.customer_payment import CustomerPayment, CustomerPaymentApplication
from app.models.directory_fetch_log import DirectoryFetchLog
from app.models.disinterment_case import DisintermentCase
from app.models.disinterment_charge_type import DisintermentChargeType
from app.models.delivery import Delivery
from app.models.delivery_event import DeliveryEvent
from app.models.delivery_media import DeliveryMedia
from app.models.delivery_route import DeliveryRoute
from app.models.delivery_schedule import DeliverySchedule
from app.models.delivery_settings import DeliverySettings
from app.models.delivery_stop import DeliveryStop
from app.models.delivery_type_definition import DeliveryTypeDefinition
from app.models.department import Department
from app.models.driver import Driver
from app.models.document import Document
from app.models.canonical_document import (
    Document as CanonicalDocument,
    DocumentVersion,
)
from app.models.document_template import (
    DocumentTemplate,
    DocumentTemplateAuditLog,
    DocumentTemplateVersion,
)
from app.models.document_template_block import DocumentTemplateBlock
from app.models.coordination_focus import (
    CoordinationFocusInstance,
    FocusShare,
    FocusShareEvent,
    JCFThreadMessage,
)
from app.models.document_share import (
    DocumentShare,
    DocumentShareEvent,
)
from app.models.document_share_read import DocumentShareRead
from app.models.document_delivery import DocumentDelivery
from app.models.signature import (
    SignatureEnvelope,
    SignatureEvent,
    SignatureField,
    SignatureParty,
)
from app.models.employee_briefing import EmployeeBriefing
from app.models.employee_profile import EmployeeProfile
from app.models.focus_session import FocusLayoutDefault, FocusSession
from app.models.generation_focus_instance import GenerationFocusInstance
from app.models.equipment import Equipment
from app.models.extension_activity_log import ExtensionActivityLog
from app.models.extension_customer_onboarding import ExtensionCustomerOnboarding
from app.models.extension_definition import ExtensionDefinition
from app.models.extension_notify_request import ExtensionNotifyRequest
from app.models.funeral_home_directory import FuneralHomeDirectory
from app.models.feature_flag import FeatureFlag
from app.models.fh_case import FHCase
from app.models.fh_case_activity import FHCaseActivity
from app.models.fh_case_contact import FHCaseContact
from app.models.fh_document import FHDocument
from app.models.fh_invoice import FHInvoice
from app.models.fh_manufacturer_relationship import FHManufacturerRelationship
from app.models.fh_obituary import FHObituary
from app.models.fh_payment import FHPayment
from app.models.fh_portal_session import FHPortalSession
from app.models.fh_price_list import FHPriceListItem, FHPriceListVersion
from app.models.fh_service import FHService
from app.models.fh_vault_order import FHVaultOrder
from app.models.impersonation_session import ImpersonationSession
from app.models.job_queue import Job
from app.models.job_run import JobRun
from app.models.flag_audit_log import FlagAuditLog
from app.models.network_relationship import NetworkRelationship
from app.models.network_transaction import NetworkTransaction
from app.models.platform_fee import FeeRateConfig, PlatformFee
from app.models.platform_user import PlatformUser
from app.models.preset_module import PresetModule
from app.models.credit_memo import CreditMemo, CustomerCreditEntry
from app.models.tax_filing import TaxCertificate, TaxPeriod
from app.models.invoice import Invoice, InvoiceLine
from app.models.training import (
    CoachingObservation,
    ContextualExplanation,
    GuidedFlowSession,
    TrainingAssistantConversation,
    TrainingCurriculumTrack,
    TrainingProcedure,
    UserLearningProfile,
    UserTrackProgress,
)
from app.models.delivery_intelligence import (
    DeliveryCapacityBlock,
    DeliveryConflictLog,
    DeliveryDemandForecast,
    DriverProfile,
)
from app.models.cross_system_intelligence import (
    CrossSystemInsight,
    FinancialHealthScore,
    SeasonalReadinessReport,
)
from app.models.network_intelligence import (
    NetworkAnalyticsSnapshot,
    NetworkConnectionSuggestion,
    NetworkCoverageGap,
    OnboardingPatternData,
)
from app.models.report_intelligence import (
    AuditPreflightResult,
    ReportCommentary,
    ReportForecast,
    ReportSnapshot,
)
from app.models.behavioral_analytics import (
    BehavioralEvent,
    BehavioralInsight,
    EntityBehavioralProfile,
    InsightFeedback,
)
from app.models.finance_charge import FinanceChargeItem, FinanceChargeRun
from app.models.inter_licensee_pricing import (
    InterLicenseePriceList,
    InterLicenseePriceListItem,
    TransferPriceRequest,
)
from app.models.licensee_transfer import LicenseeTransfer, TransferNotification
from app.models.manufacturer_directory_selection import ManufacturerDirectorySelection
from app.models.mix_design import MixDesign
from app.models.module_definition import ModuleDefinition
from app.models.inventory_item import InventoryItem
from app.models.inventory_transaction import InventoryTransaction
from app.models.moc_page import MoCPage
from app.models.moc_planning_item import MoCPlanningItem
from app.models.moc_composition import MoCComposition, PonderEngagement
from app.models.moc_job import MoCJob, MoCJobRef
from app.models.plaid import (
    BankAccount, BankTransaction, PlaidCategoryMapping, PlaidItem,
)
from app.models.moc_task_catalog import MoCTaskCatalog, MoCTaskCatalogFocus
from app.models.moc_task_trigger import MoCTaskTrigger, MoCTriggerEventCatalog
from app.models.moc_domain_event import MoCDomainEvent
from app.models.moc_task_vocabulary import MoCTaskVocabulary
from app.models.moc_witness_marker import MoCWitnessMarker
from app.models.notification import Notification
from app.models.onboarding import OnboardingChecklist, OnboardingTemplate
from app.models.onboarding_checklist import TenantOnboardingChecklist
from app.models.onboarding_checklist_item import OnboardingChecklistItem
from app.models.onboarding_data_import import OnboardingDataImport
from app.models.onboarding_help_dismissal import OnboardingHelpDismissal
from app.models.onboarding_integration_setup import OnboardingIntegrationSetup
from app.models.onboarding_scenario import OnboardingScenario
from app.models.onboarding_scenario_step import OnboardingScenarioStep
from app.models.production_log_entry import ProductionLogEntry
from app.models.production_log_summary import ProductionLogSummary
from app.models.price_list_import import PriceListImport, PriceListImportItem
from app.models.product_catalog_template import ProductCatalogTemplate
from app.models.product_substitution_rule import ProductSubstitutionRule
from app.models.quick_quote_template import QuickQuoteTemplate
from app.models.template_season import TemplateSeason
from app.models.performance_note import PerformanceNote
from app.models.pour_event import PourEvent, PourEventWorkOrder
from app.models.product import Product
from app.models.product_bundle import ProductBundle, ProductBundleComponent
from app.models.project import Project, ProjectMilestone, ProjectTask
from app.models.qc import (
    QCDefectType,
    QCDisposition,
    QCInspection,
    QCInspectionStep,
    QCInspectionTemplate,
    QCMedia,
    QCReworkRecord,
    QCStepResult,
)
from app.models.safety_chemical import SafetyChemical
from app.models.safety_incident import SafetyIncident
from app.models.safety_inspection import (
    SafetyInspection,
    SafetyInspectionItem,
    SafetyInspectionResult,
    SafetyInspectionTemplate,
)
from app.models.safety_loto import SafetyLotoProcedure
from app.models.safety_program import SafetyProgram
from app.models.safety_program_generation import SafetyProgramGeneration
from app.models.safety_training import (
    EmployeeTrainingRecord,
    SafetyTrainingEvent,
    SafetyTrainingRequirement,
)
from app.models.platform_tenant_relationship import PlatformTenantRelationship
from app.models.received_statement import ReceivedStatement, StatementPayment
from app.models.safety_training_topic import SafetyTrainingTopic
from app.models.statement import CustomerStatement, StatementRun, StatementRunItem, StatementTemplate
from app.models.tenant_training_schedule import TenantTrainingSchedule
from app.models.toolbox_talk import ToolboxTalk
from app.models.toolbox_talk_suggestion import ToolboxTalkSuggestion
from app.models.operations_board import (
    AnnouncementReply,
    DailyProductionSummary,
    OperationsBoardSettings,
    OpsProductionLogEntry,
)
from app.models.financial_account import (
    FinancialAccount,
    ReconciliationAdjustment,
    ReconciliationException,
    ReconciliationFlag,
    ReconciliationMatchCandidate,
    ReconciliationPaymentClaim,
    ReconciliationRun,
    ReconciliationTransaction,
)
from app.models.journal_entry import AccountingPeriod, JournalEntry, JournalEntryLine, JournalEntryTemplate
from app.models.osha_300_entry import OSHA300Entry
from app.models.report import AuditHealthCheck, AuditPackage, ReportRun, ReportSchedule
from app.models.tax import PlatformTaxRate, TaxJurisdiction, TaxRate
from app.models.osha_300_year_end import OSHA300YearEndRecord
from app.models.tenant_training_doc import TenantTrainingDoc
from app.models.product_category import ProductCategory
from app.models.product_price_tier import ProductPriceTier
from app.models.quote import Quote, QuoteLine
from app.models.purchase_order import PurchaseOrder
from app.models.purchase_order_line import PurchaseOrderLine
from app.models.role import Role
from app.models.role_permission import RolePermission
from app.models.sage_export_config import SageExportConfig
from app.models.sales_order import SalesOrder, SalesOrderLine
from app.models.stock_replenishment_rule import StockReplenishmentRule
from app.models.subscription import BillingEvent, Subscription
from app.models.subscription_plan import SubscriptionPlan
from app.models.sync_log import SyncLog
from app.models.tenant_equipment_item import TenantEquipmentItem
from app.models.tenant_extension import TenantExtension
from app.models.tenant_feature_flag import TenantFeatureFlag
from app.models.tenant_module_config import TenantModuleConfig
from app.models.tenant_notification import TenantNotification
from app.models.union_rotation import (
    UnionRotationAssignment,
    UnionRotationList,
    UnionRotationMember,
)
from app.models.unified_import_session import UnifiedImportSession
from app.models.user import User
from app.models.user_permission_override import UserPermissionOverride
from app.models.permission_catalog import PermissionCatalog
from app.models.custom_permission import CustomPermission
from app.models.vehicle import Vehicle
from app.models.vertical_preset import VerticalPreset
from app.models.work_order import WorkOrder
from app.models.work_order_product import WorkOrderProduct
from app.models.vendor import Vendor
from app.models.vendor_bill import VendorBill
from app.models.vendor_bill_line import VendorBillLine
from app.models.vendor_contact import VendorContact
from app.models.vendor_note import VendorNote
from app.models.vendor_payment import VendorPayment
from app.models.vendor_payment_application import VendorPaymentApplication
from app.models.data_migration import DataMigrationRun
from app.models.website_intelligence import TenantWebsiteIntelligence, WebsiteIntelligenceSuggestion
from app.models.legacy_email_settings import LegacyEmailSettings, LegacyFHEmailConfig
from app.models.legacy_proof import LegacyProof, LegacyProofVersion, LegacyProofPhoto
from app.models.legacy_settings import LegacySettings, LegacyPrintShopContact
from app.models.ringcentral_call_log import RingCentralCallLog
from app.models.ringcentral_call_extraction import RingCentralCallExtraction
from app.models.kb_category import KBCategory
from app.models.kb_document import KBDocument
from app.models.kb_chunk import KBChunk
from app.models.kb_pricing_entry import KBPricingEntry
from app.models.kb_extension_notification import KBExtensionNotification
from app.models.order_personalization_photo import OrderPersonalizationPhoto
from app.models.opas_decision import OpasDecision
from app.models.opas_rule import OpasRule
from app.models.order_personalization_task import OrderPersonalizationTask
from app.models.production_mold_config import ProductionMoldConfig
from app.models.training_progress import TrainingProgress
from app.models.vault_supplier import VaultSupplier
from app.models.widget_definition import WidgetDefinition
from app.models.user_widget_layout import UserWidgetLayout
from app.models.dashboard_layout import DashboardLayout
from app.models.vertical import Vertical
from app.models.extension_widget import ExtensionWidget
from app.models.price_list_version import PriceListVersion
from app.models.price_list_item import PriceListItem
from app.models.price_list_template import PriceListTemplate
from app.models.price_update_settings import PriceUpdateSettings
from app.models.platform_email_settings import PlatformEmailSettings
from app.models.email_send import EmailSend
from app.models.email_primitive import (
    CrossTenantThreadPairing,
    EmailAccount,
    EmailAccountAccess,
    EmailAccountSyncState,
    EmailAttachment,
    EmailAuditLog,
    EmailLabel,
    EmailMessage,
    EmailParticipant,
    EmailThread,
    EmailThreadAssignmentLog,
    EmailThreadLabel,
    EmailThreadLinkage,
    EmailThreadStatus,
    InternalComment,
    MessageParticipant,
    OAuthStateNonce,
    UserMessageRead,
)
from app.models.calendar_primitive import (
    CalendarAccount,
    CalendarAccountAccess,
    CalendarAccountSyncState,
    CalendarAuditLog,
    CalendarEvent,
    CalendarEventAttendee,
    CalendarEventInstanceOverride,
    CalendarEventLinkage,
    CalendarEventReminder,
    CrossTenantEventPairing,
)
from app.models.platform_incident import PlatformIncident
from app.models.platform_notification import PlatformNotification
from app.models.platform_theme import PlatformTheme
from app.models.component_configuration import ComponentConfiguration
from app.models.component_class_configuration import ComponentClassConfiguration
from app.models.focus_core import FocusCore
from app.models.artifact_update import ArtifactPublish, ArtifactUpdateOffer
from app.models.focus_template import FocusTemplate
from app.models.focus_template_vertical import FocusTemplateVertical
from app.models.focus_composition import FocusComposition
from app.models.edge_panel_template import EdgePanelTemplate
from app.models.edge_panel_composition import EdgePanelComposition
from app.models.workflow_template import (
    TenantWorkflowFork,
    WorkflowTemplate,
)
from app.models.tenant_health_score import TenantHealthScore
from app.models.social_service_certificate import SocialServiceCertificate
from app.models.standing_set_config import StandingSetConfig
from app.models.urn_product import UrnProduct
from app.models.urn_inventory import UrnInventory
from app.models.urn_order import UrnOrder
from app.models.urn_engraving_job import UrnEngravingJob
from app.models.urn_catalog_sync_log import UrnCatalogSyncLog
from app.models.urn_tenant_settings import UrnTenantSettings
from app.models.user_action import UserAction
from app.models.user_space_affinity import UserSpaceAffinity
from app.models.portal_user import PortalUser
from app.models.location import Location
from app.models.user_location_access import UserLocationAccess
from app.models.vault import Vault
from app.models.vault_item import VaultItem
from app.models.wilbert_territory import WilbertTerritory
from app.models.wilbert_program_enrollment import WilbertProgramEnrollment
from app.models.historical_product import HistoricalProduct
from app.models.product_alias import ProductAlias
from app.models.platform_product_alias import PlatformProductAlias
from app.models.product_family import ProductFamily
from app.models.product_template import ProductTemplate
from app.models.product_variant_template import ProductVariantTemplate
from app.models.data_import_session import DataImportSession
from app.models.configurable_item_registry import ConfigurableItemRegistry
from app.models.tenant_item_config import TenantItemConfig
# Super admin portal models (admin_01_super_admin_tables)
from app.models.admin_impersonation_session import AdminImpersonationSession
from app.models.admin_audit_run import AdminAuditRun
from app.models.admin_staging_tenant import AdminStagingTenant
from app.models.admin_feature_flag import AdminFeatureFlag, AdminFeatureFlagOverride
from app.models.admin_saved_prompt import AdminSavedPrompt
from app.models.admin_deployment import AdminDeployment
from app.models.admin_smoke_test_result import AdminSmokeTestResult
from app.models.tenant_product_line import TenantProductLine
from app.models.program_legacy_print import ProgramLegacyPrint
# Funeral home vertical (fh_01_case_model)
from app.models.cemetery_plot import CemeteryPlot, CemeteryMapConfig
from app.models.workflow import (
    Workflow,
    WorkflowStep,
    WorkflowRun,
    WorkflowRunStep,
    WorkflowEnrollment,
    WorkflowSchedule,
    WorkflowStepParam,
)
from app.models.workflow_review_item import WorkflowReviewItem
from app.models.email_classification import (
    TenantWorkflowEmailRule,
    TenantWorkflowEmailCategory,
    WorkflowEmailClassification,
)
from app.models.intake_form_configuration import IntakeFormConfiguration
from app.models.intake_file_configuration import IntakeFileConfiguration
from app.models.intake_form_submission import IntakeFormSubmission
from app.models.intake_file_upload import IntakeFileUpload
from app.models.vault_document import VaultDocument
from app.models.command_bar import DocumentSearchIndex, CommandBarHistory
from app.models.intelligence import (
    IntelligenceConversation,
    IntelligenceExecution,
    IntelligenceExperiment,
    IntelligenceMessage,
    IntelligenceModelRoute,
    IntelligencePrompt,
    IntelligencePromptAuditLog,
    IntelligencePromptVersion,
)
from app.models.saved_order import SavedOrder
from app.models.tenant_external_account import TenantExternalAccount
from app.models.playwright_execution_log import PlaywrightExecutionLog
from app.models.funeral_case import (
    FuneralCase,
    CaseDeceased,
    CaseInformant,
    CaseService as FHCaseService,
    CaseDisposition,
    CaseCemetery,
    CaseCremation,
    CaseVeteran,
    CaseMerchandise,
    CaseFinancials,
    CasePreneed,
    CaseAftercare,
    FuneralCaseNote,
    CaseFieldConfig,
    FHCaseVault,
    VaultTribute,
    VaultAccessLog,
    CasketProduct,
)
# Phase 5 — Task + Triage infrastructure.
from app.models.task import Task, TASK_PRIORITIES, TASK_STATUSES
# Task substrate v1.0 — task_details join table (r107).
from app.models.task_details import (
    TaskDetails,
    ASSIGNEE_REALMS,
    LIFECYCLE_SHAPES,
    ACTION_STATES,
    REMINDER_STATES,
    PROVENANCE_KINDS,
    VISIBILITY_VALUES,
    TASK_DETAILS_PRIORITIES,
)
# Task substrate v1.5 — routing rules (r109).
from app.models.task_routing_rule import (
    TaskRoutingRule,
    ROUTING_SCOPES,
    ROUTING_MODES,
)
from app.models.triage import TriageSession, TriageSnooze
# Phase 6 — Briefings (new table, coexists with legacy employee_briefings).
from app.models.briefing import Briefing, BRIEFING_TYPES

__all__ = [
    "MessageDraft",
    "MessageDraftAttachment",
    "ACCEPTING_OUTCOMES",
    "OUTCOMES",
    "SOURCES",
    "InboundPayrollMessage",
    "PayrollInboundAddress",
    "PayrollInboundAttachment",
    "OT_RULE_DAILY",
    "PayrollPunchChange",
    "PayrollQuestionGrant",
    "PayrollHoursQuestion",
    "RELEASE_REASONS",
    "RETENTION_STATES",
    "RETRY_RETENTION_DAYS",
    "PayrollVacation",
    "PayrollVacationEntitlement",
    "PayrollVacationPayment",
    "PayrollPriorYearFigures",
    "VACATION_STATUSES",
    "PayrollEmployeeStatusChange",
    "PAYROLL_EMPLOYEE_STATUSES",
    "OutgoingCopy",
    "CaptureSession",
    "DailyNote",
    "NoteFragmentDeferral",
    "NoteFragmentRender",
    "NoteSettledRecord",
    "StandingSetConfig",
    "CoordinationFocusInstance",
    "MoCPage",
    "MoCPlanningItem",
    "MoCComposition",
    "MoCJob",
    "MoCJobRef",
    "PlaidItem",
    "BankAccount",
    "BankTransaction",
    "PlaidCategoryMapping",
    "PonderEngagement",
    "MoCTaskCatalog",
    "MoCTaskCatalogFocus",
    "MoCTaskTrigger",
    "MoCDomainEvent",
    "MoCWitnessMarker",
    "MoCTriggerEventCatalog",
    "MoCTaskVocabulary",
    "FocusShare",
    "FocusShareEvent",
    "JCFThreadMessage",
    "Task",
    "TASK_PRIORITIES",
    "TASK_STATUSES",
    "TaskDetails",
    "ASSIGNEE_REALMS",
    "LIFECYCLE_SHAPES",
    "ACTION_STATES",
    "REMINDER_STATES",
    "PROVENANCE_KINDS",
    "VISIBILITY_VALUES",
    "TASK_DETAILS_PRIORITIES",
    "TaskRoutingRule",
    "ROUTING_SCOPES",
    "ROUTING_MODES",
    "TriageSession",
    "TriageSnooze",
    "Briefing",
    "BRIEFING_TYPES",
    "AccountingConnection",
    "AgentActivityLog",
    "AgentAlert",
    "AgentAnomaly",
    "AgentCollectionSequence",
    "AgentJob",
    "AgentRunStep",
    "AgentSchedule",
    "Announcement",
    "AnnouncementRead",
    "APSettings",
    "AssistantProfile",
    "ApiKey",
    "ApiKeyUsage",
    "ActivityLog",
    "AiNameSuggestion",
    "AiPatternAlert",
    "AiSettings",
    "UserAiPreferences",
    "AuditLog",
    "BalanceAdjustment",
    "BatchTicket",
    "BillOfMaterials",
    "BOMLine",
    "Company",
    "CompanyEntity",
    "CompanyMigrationReview",
    "Contact",
    "CrmOpportunity",
    "CrmSettings",
    "ManufacturerCompanyProfile",
    "CompanyModule",
    "Cemetery",
    "Customer",
    "FuneralHomeCemeteryHistory",
    "CustomerAccountingMapping",
    "CustomerContact",
    "CustomerNote",
    "CustomerPayment",
    "Carrier",
    "ChargeLibraryItem",
    "CureSchedule",
    "CustomerPaymentApplication",
    "DirectoryFetchLog",
    "Delivery",
    "DeliveryEvent",
    "DeliveryMedia",
    "DeliveryRoute",
    "DeliverySchedule",
    "DeliverySettings",
    "DeliveryStop",
    "DeliveryTypeDefinition",
    "Department",
    "Driver",
    "CanonicalDocument",
    "Document",
    "DocumentDelivery",
    "DocumentShare",
    "DocumentShareEvent",
    "DocumentShareRead",
    "DocumentTemplate",
    "DocumentTemplateAuditLog",
    "DocumentTemplateBlock",
    "DocumentTemplateVersion",
    "DocumentVersion",
    "SignatureEnvelope",
    "SignatureEvent",
    "SignatureField",
    "SignatureParty",
    "EmployeeBriefing",
    "EmployeeProfile",
    "Equipment",
    "ExtensionActivityLog",
    "ExtensionCustomerOnboarding",
    "ExtensionDefinition",
    "ExtensionNotifyRequest",
    "FuneralHomeDirectory",
    "FeatureFlag",
    "FHCase",
    "FHCaseActivity",
    "FHCaseContact",
    "FHDocument",
    "FHInvoice",
    "FHManufacturerRelationship",
    "FHObituary",
    "FHPayment",
    "FHPortalSession",
    "FHPriceListItem",
    "FHPriceListVersion",
    "FHService",
    "FHVaultOrder",
    "Job",
    "JobRun",
    "FeeRateConfig",
    "FlagAuditLog",
    "NetworkRelationship",
    "NetworkTransaction",
    "PlatformFee",
    "PayrollRate",
    "PayrollReportEmployee",
    "PayrollRuleSet",
    "PayrollWeek",
    "PayrollWeekLine",
    "PayrollWeekResult",
    "UserRecoveryCode",
    "UserTwoStep",
    "PeriodLock",
    "PlatformUser",
    "PresetModule",
    "ImpersonationSession",
    "CreditMemo",
    "TaxCertificate",
    "TaxPeriod",
    "CustomerCreditEntry",
    "Invoice",
    "InvoiceLine",
    "ManufacturerDirectorySelection",
    "MixDesign",
    "ModuleDefinition",
    "InventoryItem",
    "InventoryTransaction",
    "Notification",
    "OnboardingChecklist",
    "OnboardingChecklistItem",
    "OnboardingDataImport",
    "OnboardingHelpDismissal",
    "OnboardingIntegrationSetup",
    "OnboardingScenario",
    "OnboardingScenarioStep",
    "OnboardingTemplate",
    "TenantOnboardingChecklist",
    "PerformanceNote",
    "PourEvent",
    "PourEventWorkOrder",
    "Product",
    "ProductBundle",
    "ProductBundleComponent",
    "ProductionLogEntry",
    "ProductionLogSummary",
    "PriceListImport",
    "PriceListImportItem",
    "ProductCatalogTemplate",
    "ProductCategory",
    "QuickQuoteTemplate",
    "TemplateSeason",
    "Project",
    "ProjectMilestone",
    "ProjectTask",
    "QCDefectType",
    "QCDisposition",
    "QCInspection",
    "QCInspectionStep",
    "QCInspectionTemplate",
    "QCMedia",
    "QCReworkRecord",
    "QCStepResult",
    "SafetyChemical",
    "SafetyIncident",
    "SafetyInspection",
    "SafetyInspectionItem",
    "SafetyInspectionResult",
    "SafetyInspectionTemplate",
    "SafetyLotoProcedure",
    "SafetyProgram",
    "SafetyProgramGeneration",
    "SafetyTrainingEvent",
    "SafetyTrainingRequirement",
    "PlatformTenantRelationship",
    "ReceivedStatement",
    "SafetyTrainingTopic",
    "StatementPayment",
    "StatementTemplate",
    "StatementRun",
    "CustomerStatement",
    "TenantTrainingSchedule",
    "ToolboxTalk",
    "ToolboxTalkSuggestion",
    "AnnouncementReply",
    "DailyProductionSummary",
    "OperationsBoardSettings",
    "OpsProductionLogEntry",
    "OSHA300Entry",
    "OSHA300YearEndRecord",
    "TenantTrainingDoc",
    "EmployeeTrainingRecord",
    "ProductPriceTier",
    "Quote",
    "QuoteLine",
    "PurchaseOrder",
    "PurchaseOrderLine",
    "Role",
    "RolePermission",
    "SageExportConfig",
    "SalesOrder",
    "SalesOrderLine",
    "SavedOrder",
    "TenantExternalAccount",
    "PlaywrightExecutionLog",
    "StockReplenishmentRule",
    "Subscription",
    "SubscriptionPlan",
    "BillingEvent",
    "SyncLog",
    "TenantEquipmentItem",
    "TenantExtension",
    "TenantFeatureFlag",
    "TenantModuleConfig",
    "TenantNotification",
    "UnifiedImportSession",
    "User",
    "UserPermissionOverride",
    "PermissionCatalog",
    "CustomPermission",
    "Vehicle",
    "VerticalPreset",
    "WorkOrder",
    "WorkOrderProduct",
    "Vendor",
    "VendorBill",
    "VendorBillLine",
    "VendorContact",
    "VendorNote",
    "VendorPayment",
    "VendorPaymentApplication",
    "DataMigrationRun",
    "TenantWebsiteIntelligence",
    "WebsiteIntelligenceSuggestion",
    "HistoricalOrderImport",
    "HistoricalOrder",
    "ImportStagingCompany",
    "LegacyEmailSettings",
    "LegacyFHEmailConfig",
    "LegacyPrintShopContact",
    "LegacyProof",
    "LegacyProofVersion",
    "LegacySettings",
    "LegacyProofPhoto",
    "OrderPersonalizationPhoto",
    "OrderPersonalizationTask",
    "ProductionMoldConfig",
    "TrainingProgress",
    "VaultSupplier",
    "WidgetDefinition",
    "UserWidgetLayout",
    "DashboardLayout",
    "Vertical",
    "ExtensionWidget",
    "RingCentralCallLog",
    "RingCentralCallExtraction",
    "KBCategory",
    "KBDocument",
    "KBChunk",
    "KBPricingEntry",
    "KBExtensionNotification",
    "PriceListVersion",
    "PriceListItem",
    "PriceListTemplate",
    "PriceUpdateSettings",
    "PlatformEmailSettings",
    "EmailSend",
    # Email Primitive (§3.26.15) — Phase W-4b Layer 1 Step 1
    "EmailAccount",
    "EmailAccountAccess",
    "EmailAccountSyncState",
    "EmailThread",
    "EmailMessage",
    "EmailAttachment",
    "EmailParticipant",
    "MessageParticipant",
    "UserMessageRead",
    "EmailThreadStatus",
    "InternalComment",
    "EmailThreadAssignmentLog",
    "EmailThreadLinkage",
    "CrossTenantThreadPairing",
    "EmailLabel",
    "EmailThreadLabel",
    "EmailAuditLog",
    "OAuthStateNonce",
    # Calendar Primitive (§3.26.16) — Phase W-4b Layer 1 Steps 1–2
    "CalendarAccount",
    "CalendarAccountAccess",
    "CalendarAccountSyncState",
    "CalendarEvent",
    "CalendarEventAttendee",
    "CalendarEventInstanceOverride",
    "CalendarEventReminder",
    "CalendarEventLinkage",
    "CrossTenantEventPairing",
    "CalendarAuditLog",
    "PlatformIncident",
    "PlatformNotification",
    "PlatformTheme",
    "ComponentConfiguration",
    "ComponentClassConfiguration",
    "FocusCore",
    "ArtifactPublish",
    "ArtifactUpdateOffer",
    "FocusTemplate",
    "FocusTemplateVertical",
    "FocusComposition",
    "EdgePanelTemplate",
    "EdgePanelComposition",
    "WorkflowTemplate",
    "TenantWorkflowFork",
    "TenantHealthScore",
    "DisintermentCase",
    "DisintermentChargeType",
    "UnionRotationList",
    "UnionRotationMember",
    "UnionRotationAssignment",
    "SocialServiceCertificate",
    "UrnProduct",
    "UrnInventory",
    "UrnOrder",
    "UrnEngravingJob",
    "UrnCatalogSyncLog",
    "UrnTenantSettings",
    "UserAction",
    "UserSpaceAffinity",
    "PortalUser",
    "Location",
    "UserLocationAccess",
    "Vault",
    "VaultItem",
    "WilbertTerritory",
    "WilbertProgramEnrollment",
    "HistoricalProduct",
    "ProductAlias",
    "PlatformProductAlias",
    "ProductVariantTemplate",
    "ProductTemplate",
    "ProductFamily",
    "DataImportSession",
    "ConfigurableItemRegistry",
    "TenantItemConfig",
    "AdminImpersonationSession",
    "AdminAuditRun",
    "AdminStagingTenant",
    "AdminFeatureFlag",
    "AdminFeatureFlagOverride",
    "AdminSavedPrompt",
    "AdminDeployment",
    "AdminSmokeTestResult",
    "TenantProductLine",
    "ProgramLegacyPrint",
    "FuneralCase",
    "CaseDeceased",
    "CaseInformant",
    "FHCaseService",
    "CaseDisposition",
    "CaseCemetery",
    "CaseCremation",
    "CaseVeteran",
    "CaseMerchandise",
    "CaseFinancials",
    "CasePreneed",
    "CaseAftercare",
    "FuneralCaseNote",
    "CaseFieldConfig",
    "FHCaseVault",
    "VaultTribute",
    "VaultAccessLog",
    "CasketProduct",
    "CemeteryPlot",
    "CemeteryMapConfig",
    "Workflow",
    "WorkflowStep",
    "WorkflowRun",
    "WorkflowRunStep",
    "WorkflowEnrollment",
    "WorkflowSchedule",
    "WorkflowStepParam",
    "WorkflowReviewItem",
    "TenantWorkflowEmailRule",
    "TenantWorkflowEmailCategory",
    "WorkflowEmailClassification",
    "IntakeFormConfiguration",
    "IntakeFileConfiguration",
    "IntakeFormSubmission",
    "IntakeFileUpload",
    "DocumentSearchIndex",
    "CommandBarHistory",
    "VaultDocument",
    "IntelligenceConversation",
    "IntelligenceExecution",
    "IntelligenceExperiment",
    "IntelligenceMessage",
    "IntelligenceModelRoute",
    "IntelligencePrompt",
    "IntelligencePromptAuditLog",
    "IntelligencePromptVersion",
    "OpasDecision",
    "OpasRule",
]

from app.models.message_draft import (  # noqa: E402
    MessageDraft,
    MessageDraftAttachment,
)
