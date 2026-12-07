import json

from pydantic import field_validator
from pydantic_settings import BaseSettings


class Settings(BaseSettings):
    DATABASE_URL: str
    SECRET_KEY: str
    ALGORITHM: str = "HS256"
    ACCESS_TOKEN_EXPIRE_MINUTES: int = 30
    REFRESH_TOKEN_EXPIRE_DAYS: int = 7
    CONSOLE_TOKEN_EXPIRE_MINUTES: int = 480  # 8 hours for production/delivery
    CORS_ORIGINS: str = "http://localhost:5173"
    CORS_ORIGIN_REGEX: str = ""
    ANTHROPIC_API_KEY: str = ""

    # Google Places (optional — only needed for funeral home directory discovery)
    GOOGLE_PLACES_API_KEY: str = ""

    # Branding / identity
    APP_NAME: str = "Bridgeable"
    SUPPORT_EMAIL: str = "support@getbridgeable.com"

    # Environment: dev | staging | production
    ENVIRONMENT: str = "dev"

    # ⚠️ EMERGENCY OFF SWITCH FOR TWO-STEP SIGN-IN. Declared here so it shows
    # up in the settings surface, but **the live read is `os.getenv` in
    # `app.core.two_step.two_step_enforcement_disabled`** — deliberately, so it
    # works during a partial or failed restart, which is when it is needed.
    # Enforcement is skipped ONLY for "false"/"0"/"no"/"off"; anything else,
    # including a typo or an empty value, leaves it ENFORCED. Every request
    # served while it is off is logged at WARNING.
    TWO_STEP_ENFORCED: bool = True

    # Domain configuration
    FRONTEND_URL: str = "http://localhost:5173"
    PLATFORM_DOMAIN: str = "getbridgeable.com"

    # Redis (optional — job queue degrades to DB polling without it)
    REDIS_URL: str = ""

    # Stripe (optional — only needed if billing is configured)
    STRIPE_SECRET_KEY: str = ""
    STRIPE_WEBHOOK_SECRET: str = ""

    # Plaid (optional — bank/credit-card feed; sandbox default. Values are
    # operator-set in Railway + dev .env, never the repo. The access-token
    # encryption key is CREDENTIAL_ENCRYPTION_KEY, read from os.environ by
    # the crypto modules — deliberately NOT declared here.)
    PLAID_CLIENT_ID: str = ""
    PLAID_SECRET: str = ""
    PLAID_ENV: str = "sandbox"

    # QuickBooks Online OAuth (optional — only needed if QBO integration is used)
    QBO_CLIENT_ID: str = ""
    QBO_CLIENT_SECRET: str = ""
    QBO_REDIRECT_URI: str = ""

    # Email (optional — falls back to console logging when not set)
    RESEND_API_KEY: str = ""
    FROM_EMAIL: str = "noreply@getbridgeable.com"
    FROM_NAME: str = "Bridgeable"

    # ── Payroll inbound email — Payroll 6 ──────────────────────────────────
    #
    # ⚠️ **A SUBDOMAIN, SO THE MAIN DOMAIN'S MAIL IS UNTOUCHED.** Receiving
    # requires an MX record on the domain that receives. Putting it on
    # `getbridgeable.com` would redirect the company's own mail; the MX goes on
    # `in.getbridgeable.com`, which exists only for this.
    PAYROLL_INBOUND_DOMAIN: str = "in.getbridgeable.com"
    # The Svix signing secret from the Resend webhook's details page
    # (`whsec_...`). ⚠️ EMPTY MEANS THE DOOR IS SHUT — see
    # `inbound_webhook.verify`. It does NOT mean "skip verification": a
    # signature check that turns itself off when unconfigured is not a check.
    PAYROLL_INBOUND_WEBHOOK_SECRET: str = ""

    # Cloudflare Turnstile (CAPTCHA) — R-6.2b.
    # Missing key in non-production: log warning + allow submission
    # (dev-friendly per R-6.2a.1 graceful-degradation canon).
    # Missing key in production: reject with explicit configuration
    # error (prevents silent insecurity).
    TURNSTILE_SECRET_KEY: str = ""

    # Twilio (optional — only needed for SMS notifications)
    TWILIO_ACCOUNT_SID: str = ""
    TWILIO_AUTH_TOKEN: str = ""
    TWILIO_FROM_NUMBER: str = ""
    DEEPGRAM_API_KEY: str = ""

    # RingCentral (Call Intelligence)
    RINGCENTRAL_CLIENT_ID: str = ""
    RINGCENTRAL_CLIENT_SECRET: str = ""
    RINGCENTRAL_SERVER_URL: str = "https://platform.ringcentral.com"

    # Internal API key for automated systems (Playwright reporter, healthchecks)
    INTERNAL_API_KEY: str = ""

    # Platform admin seed (optional — creates initial super admin on startup)
    PLATFORM_ADMIN_EMAIL: str = ""
    PLATFORM_ADMIN_PASSWORD: str = ""

    # Cloudflare R2 storage (S3-compatible)
    R2_ACCOUNT_ID: str = ""
    R2_ACCESS_KEY_ID: str = ""
    R2_SECRET_ACCESS_KEY: str = ""
    R2_BUCKET_NAME: str = "bridgeable-legacy"
    R2_PUBLIC_URL: str = ""

    # Dropbox OAuth (Legacy Studio)
    DROPBOX_APP_KEY: str = ""
    DROPBOX_APP_SECRET: str = ""

    # Google Drive OAuth (Legacy Studio)
    GDRIVE_CLIENT_ID: str = ""
    GDRIVE_CLIENT_SECRET: str = ""

    @field_validator("DATABASE_URL", mode="before")
    @classmethod
    def strip_database_url(cls, v):
        if isinstance(v, str):
            return v.strip()
        return v

    @property
    def cors_origins_list(self) -> list[str]:
        v = self.CORS_ORIGINS.strip()
        try:
            parsed = json.loads(v)
            if isinstance(parsed, list):
                return parsed
        except (json.JSONDecodeError, TypeError):
            pass
        return [origin.strip() for origin in v.split(",") if origin.strip()]

    model_config = {"env_file": ".env"}


settings = Settings()
