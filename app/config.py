from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")
    database_url: str = "postgresql+psycopg://road:road_local_demo@db:5432/road_priority"
    auto_seed: bool = False
    dedup_radius_m: float = 15.0
    map_lat: float = 54.8733
    map_lon: float = 69.15
    # Reports farther than this from the map centre are refused; 0 turns the check off.
    city_radius_km: float = 40.0
    demo_bbox: str = "69.10,54.84,69.22,54.92"
    # Public demo protection. Empty token and zero limits keep local behaviour unchanged.
    admin_token: str = ""
    # Optional vision model that grades severity. Without a key the box size is used.
    gemini_api_key: str = ""
    gemini_model: str = "gemini-3.7-flash"
    # Tried in turn when the main model is overloaded or its free limit is used up.
    gemini_fallback_models: str = "gemini-3.8-flash,gemini-3.6-flash,gemini-3.5-flash-lite"
    photo_dir: str = "data/photos"
    detect_limit_per_hour: int = 0
    report_limit_per_hour: int = 0
    # Shared by all visitors, so that strangers cannot use up the AI keys.
    ai_limit_per_day: int = 0


settings = Settings()
