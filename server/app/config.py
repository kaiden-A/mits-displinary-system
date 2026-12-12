from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    database_url: str = ""

    # MITS Account / Zitadel (public PKCE client; FastAPI owns the code exchange)
    zitadel_issuer: str = ""
    zitadel_client_id: str = ""
    zitadel_org_id: str = ""
    zitadel_project_id: str = ""
    zitadel_redirect_uri: str = "http://localhost:3000/api/auth/callback"
    zitadel_post_logout_uri: str = "http://localhost:3000"
    zitadel_ui_locale: str = "ms"
    zitadel_required_role: str = (
        "guru_biasa,guru_disiplin,ketua_guru_disiplin,pentadbir,super_admin"
    )

    # Server-side sessions
    app_secret: str = "dev-only-secret-change-me"
    session_cookie_name: str = "spsm_session"
    oauth_cookie_name: str = "spsm_oauth"
    staff_session_hours: int = 12
    cookie_secure: bool = False
    app_url: str = "http://localhost:3000"

    # Brevo transactional email
    brevo_api_key: str = ""
    email_from: str = "info@elysiaa.com"
    email_from_name: str = "MITS SPSM"
    email_enabled: bool = True
    dev_email_recipients: str = ""
    discipline_notify_emails: str = "guru-disiplin@mits.edu.my"
    parent_notification_email: str = ""

    # Student data source (MITS student server)
    student_data_api: str = ""

    # Dev / pengawas kiosk
    dev_login_enabled: bool = True
    pengawas_session_minutes: int = 15
    pengawas_max_failed: int = 5
    pengawas_lock_minutes: int = 15
    cors_origins: str = "http://localhost:3000"

    @property
    def required_role_list(self) -> list[str]:
        return [role.strip() for role in self.zitadel_required_role.split(",") if role.strip()]

    @property
    def dev_email_recipient_list(self) -> list[str]:
        return [item.strip() for item in self.dev_email_recipients.split(",") if item.strip()]

    @property
    def discipline_notify_email_list(self) -> list[str]:
        return [item.strip() for item in self.discipline_notify_emails.split(",") if item.strip()]

    @property
    def secure_cookies(self) -> bool:
        return self.cookie_secure or self.app_url.startswith("https://")


settings = Settings()
