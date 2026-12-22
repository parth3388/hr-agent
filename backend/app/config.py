from pydantic_settings import BaseSettings, SettingsConfigDict
from pydantic import SecretStr

class Settings(BaseSettings):
    DATABASE_URL: str
    GOOGLE_API_KEY: SecretStr 
    OPENAI_API_KEY: SecretStr = SecretStr('')  # no longer used
    HR_EMAIL: str = 'hr@example.com'
    FRONTEND_URL: str = 'http://localhost:8080'
    AUTOMATION_ENABLED: bool = False
    # Automatic shortlisting thresholds on the final score (0-100)
    SHORTLIST_MIN_SCORE: float = 70
    HOLD_MIN_SCORE: float = 50
    # Resume/JD similarity at or below the floor scores 0, at or above the ceiling scores 100
    RESUME_SIM_FLOOR: float = 0.45
    RESUME_SIM_CEIL: float = 0.75
    GITHUB_TOKEN: str = ''  # optional; raises the GitHub API limit from 60 to 5000 requests/hour  # reminders, joining day and HR digest every 15 minutes
    UPLOAD_DIR: str = 'uploads'  # new-hire documents (a Docker volume on the server)
    DOMAIN: str = ''
    # Supabase project (public values) - used to verify logins
    SUPABASE_URL: str = ''
    SUPABASE_PUBLISHABLE_KEY: str = ''  # public HTTPS domain served by Caddy, e.g. 3-110-124-214.sslip.io
    LANGCHAIN_TRACING_V2: str
    LANGCHAIN_ENDPOINT: str
    LANGCHAIN_API_KEY: SecretStr # Switched to Google

    model_config = SettingsConfigDict(env_file=".env")

settings = Settings()


def cors_origins(frontend_url: str, domain: str) -> list:
    """Browser origins allowed to call the API directly (the app itself uses same-origin /api)."""
    origins = [frontend_url.rstrip("/"), "http://localhost:8080", "http://127.0.0.1:8080"]
    if domain:
        origins.append(f"https://{domain}")
    return list(dict.fromkeys(origins))
