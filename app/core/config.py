from functools import lru_cache

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    APP_NAME: str = "Smart-Hajj-Guardian"
    ENVIRONMENT: str = "development"
    DEBUG: bool = False

    DATABASE_URL: str

    JWT_SECRET_KEY: str
    JWT_ALGORITHM: str = "HS256"
    ACCESS_TOKEN_EXPIRE_MINUTES: int = 43200
    GEMINI_API_KEY_1: str
    GEMINI_API_KEY_2: str
    GEMINI_API_KEY_3: str
    GEMINI_API_KEY_4: str
    GEMINI_API_KEY_5: str
    CLOUDINARY_CLOUD_NAME: str = ""
    CLOUDINARY_API_KEY: str = ""
    CLOUDINARY_API_SECRET: str = ""
    GEMINI_MODEL: str = "gemini-flash-lite-latest"
    ALLOW_UNVERIFIED_DEV_GUIDANCE: bool = False
    FIREBASE_SERVICE_ACCOUNT_JSON_BASE64: str = ""
    VAULTSPAY_CLIENT_ID: str = ""
    VAULTSPAY_CLIENT_SECRET: str = ""
    VAULTSPAY_BASE_URL: str = (
        "https://testapi.vaultspay.com/public/external/v1"
    )
    VAULTSPAY_BASE_URL: str = (
        "https://testapi.vaultspay.com/public/external/v1"
    )

    VAULTSPAY_CALLBACK_URL: str = (
        "https://smart-hajj-guardian-sx3d.vercel.app/api/v1/payments/callback"
    )
    GUIDANCE_PRODUCT_ID: str = "hajj_umrah_guidance"
    GUIDANCE_PRICE: str = "100.00"
    GUIDANCE_CURRENCY: str = "AED"    
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )


@lru_cache
def get_settings() -> Settings:
    return Settings()