"""Application settings loaded from environment variables or a local .env file."""

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env", env_file_encoding="utf-8", extra="ignore"
    )

    app_name: str = "Audit Flow"
    app_version: str = "0.1.0"
    environment: str = "development"
    log_level: str = "INFO"
    database_url: str = (
        "postgresql+psycopg://postgres:postgres@db:5432/audit_flow"
    )
    # AI Providers & Keys
    gemini_api_key: str = ""
    gemini_model: str = "gemini-3.5-flash-lite"

    groq_api_key: str = ""
    groq_base_url: str = "https://api.groq.com/openai/v1"

    openrouter_api_key: str = ""
    openrouter_base_url: str = "https://openrouter.ai/api/v1"

    nvidia_nim_api_key: str = ""
    nvidia_nim_base_url: str = "https://integrate.api.nvidia.com/v1"

    # Reader 2 Models & Fallbacks
    second_reader_provider: str = "groq"
    second_reader_model: str = "openai/gpt-oss-120b"
    second_reader_fallback_model: str = "openai/gpt-oss-20b"
    nvidia_nim_model: str = "nvidia/nemotron-3.5-lightning-30b-a3b"
    openrouter_model: str = "nvidia/nemotron-3.5-lightning:free"

    agent_enabled: bool = True
    agent_max_tool_calls: int = 5
    agent_timeout_seconds: int = 30
    agent_max_cost_usd: float = 0.02

    modify_max_rounds: int = 5

    # Connectors
    slack_webhook_url: str = ""
    sheet_webhook_url: str = ""
    sheet_webhook_token: str = ""
    excel_path: str = "output/invoices.xlsx"
    word_template_path: str = ""
    xero_client_id: str = ""
    xero_client_secret: str = ""
    xero_tenant_id: str = ""
    xero_redirect_uri: str = "http://localhost:8000/connect/xero/callback"
    xero_account_code: str = ""
    xero_tax_type: str = ""
    xero_auto_push: bool = False

    # 1-Click OAuth & Encryption at Rest (All Connectors)
    slack_webhook_url: str = ""

    sheet_webhook_url: str = ""
    sheet_webhook_token: str = ""

    excel_path: str = "output/invoices.xlsx"

    word_template_path: str = ""

    xero_client_id: str = ""
    xero_client_secret: str = ""
    xero_tenant_id: str = ""
    xero_redirect_uri: str = "http://localhost:8000/connect/xero/callback"
    xero_account_code: str = ""
    xero_tax_type: str = ""
    xero_auto_push: bool = False

    connector_encryption_key: str = ""
    oauth_redirect_base_url: str = "http://localhost:8000"

    slack_client_id: str = ""
    slack_client_secret: str = ""

    google_client_id: str = ""
    google_client_secret: str = ""

    quickbooks_client_id: str = ""
    quickbooks_client_secret: str = ""
    quickbooks_environment: str = "sandbox"  # sandbox | production

    microsoft_client_id: str = ""
    microsoft_client_secret: str = ""
    microsoft_tenant_id: str = "common"  # common | organizations | <tenant-guid>

    dropbox_app_key: str = ""
    dropbox_app_secret: str = ""

    resend_api_key: str = ""
    resend_webhook_secret: str = ""
    resend_inbound_domain: str = "auditflow.resend.app"

    # Composio Managed Auth & Tool Execution
    composio_api_key: str = ""
    composio_auth_config_gmail: str = ""
    composio_auth_config_notion: str = ""
    composio_auth_config_slack: str = ""
    composio_auth_config_sheets: str = ""
    composio_auth_config_dropbox: str = ""
    composio_auth_config_quickbooks: str = ""
    composio_auth_config_outlook: str = ""
    composio_auth_config_onedrive: str = ""
    composio_auth_config_zoho_books: str = ""
    composio_auth_config_google_drive: str = ""
    composio_auth_config_box: str = ""
    composio_auth_config_freshbooks: str = ""
    composio_auth_config_teams: str = ""
    composio_auth_config_airtable: str = ""
    composio_auth_config_xero: str = ""
    composio_auth_config_zoho_mail: str = ""

    # Web access, Auth & Usage Caps
    cors_origins: str = "http://localhost:5173,http://127.0.0.1:5173"
    auth_secret: str = Field(min_length=32)
    auth_token_ttl_seconds: int = 86400

    creator_email: str = Field(min_length=1)
    creator_password: str = Field(min_length=1)
    creator_name: str = "AuditFlow Creator"
    free_tier_max_uses: int = 3

    # Embeddings & Search
    embedding_provider: str = "gemini"  # gemini | nvidia | local
    embedding_model: str = "gemini-embedding-2"
    nvidia_embedding_model: str = "nvidia/nemotron-3.5-embed-1b"
    local_embedding_model: str = "sentence-transformers/all-MiniLM-L6-v2"
    embedding_dimensions: int = 1536
    hybrid_search: bool = False  # 1.000 hit@1 achieved by gemini-embedding-2 alone; keyword fallback stays automatic
    reranker_model: str = ""  # dropped: +663 ms latency with 0.000 hit@1 gain
    retrieval_min_score: float = 0.73  # calibrated on 40-question retrieval exam

    # Chat Assistant & Pending Actions
    chat_model_provider: str = "gemini"  # gemini | groq | nvidia
    chat_model: str = "gemini-3.5-flash-lite"
    chat_max_tool_calls: int = 6
    chat_daily_messages_per_user: int = 100
    chat_max_cost_usd: float = 0.05
    pending_action_ttl_minutes: int = 15

    # Observability (LangFuse)
    langfuse_public_key: str = ""
    langfuse_secret_key: str = ""
    langfuse_host: str = "https://cloud.langfuse.com"

    # Downloads
    export_max_rows: int = 50000
    export_link_ttl_minutes: int = 15


settings = Settings()
