from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")
    database_url: str = "postgresql+psycopg://road:road_local_demo@db:5432/road_priority"
    auto_seed: bool = False
    dedup_radius_m: float = 15.0
    map_lat: float = 54.8733
    map_lon: float = 69.15
    demo_bbox: str = "69.10,54.84,69.22,54.92"
    # Public demo protection. Empty token and zero limits keep local behaviour unchanged.
    admin_token: str = ""
    photo_dir: str = "data/photos"
    detect_limit_per_hour: int = 0
    report_limit_per_hour: int = 0


settings = Settings()
