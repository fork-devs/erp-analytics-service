from functools import lru_cache
from typing import List
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Application configuration loaded from environment variables."""

    # Service info
    SERVICE_NAME: str = "erp-analytics-service"
    ENVIRONMENT: str = "development"
    PORT: int = 8090
    HOST: str = "0.0.0.0"
    DEBUG: bool = False
    LOG_LEVEL: str = "INFO"

    # ClickHouse OLAP configuration
    CLICKHOUSE_HOST: str = "localhost"
    CLICKHOUSE_PORT: int = 8123
    CLICKHOUSE_USER: str = "default"
    CLICKHOUSE_PASSWORD: str = ""
    CLICKHOUSE_DATABASE: str = "driveos_analytics"
    CLICKHOUSE_SECURE: bool = False

    # Kafka consumer configuration
    KAFKA_BOOTSTRAP_SERVERS: str = "localhost:9092"
    KAFKA_SECURITY_PROTOCOL: str = "PLAINTEXT"
    KAFKA_SASL_MECHANISM: str = "SCRAM-SHA-256"
    KAFKA_SASL_USERNAME: str = ""
    KAFKA_SASL_PASSWORD: str = ""
    KAFKA_CA_CERT_PEM: str = ""
    KAFKA_GROUP_ID: str = "erp-analytics-group"
    KAFKA_AUTO_OFFSET_RESET: str = "earliest"
    KAFKA_TOPIC_INVOICES: str = "billing.invoices"
    KAFKA_TOPIC_PAYMENTS: str = "billing.payments"
    KAFKA_TOPIC_WORK_ORDERS: str = "workshop.work-orders"
    KAFKA_TOPIC_STOCK_MOVEMENTS: str = "inventory.movements"
    KAFKA_TOPIC_IOT_ALERTS: str = "iot.alerts"
    KAFKA_TOPIC_APPOINTMENTS: str = "fleet.appointments"
    KAFKA_CONSUMER_ENABLED: bool = True

    # Security / JWT verification
    JWKS_URL: str = "http://erp-auth-service:8081/.well-known/jwks.json"
    JWT_ISSUER: str | None = None

    # Business timezone
    ANALYTICS_ZONE_ID: str = "America/Lima"

    # CORS
    CORS_ORIGINS: List[str] = ["*"]

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
        case_sensitive=True,
    )

    @property
    def kafka_topics(self) -> List[str]:
        return [
            self.KAFKA_TOPIC_INVOICES,
            self.KAFKA_TOPIC_PAYMENTS,
            self.KAFKA_TOPIC_WORK_ORDERS,
            self.KAFKA_TOPIC_STOCK_MOVEMENTS,
            self.KAFKA_TOPIC_IOT_ALERTS,
            self.KAFKA_TOPIC_APPOINTMENTS,
        ]

    def kafka_client_kwargs(self) -> dict:
        """Build TLS/SASL keyword arguments for aiokafka when SSL or SASL_SSL is enabled."""
        proto = self.KAFKA_SECURITY_PROTOCOL.strip().upper()
        if proto not in {"SSL", "SASL_SSL"}:
            return {}
        import ssl

        ca_pem = self.KAFKA_CA_CERT_PEM.replace("\\n", "\n").strip()
        ssl_ctx = ssl.create_default_context(cadata=ca_pem) if ca_pem else ssl.create_default_context()
        kwargs: dict = {"security_protocol": proto, "ssl_context": ssl_ctx}
        if proto == "SASL_SSL" and self.KAFKA_SASL_USERNAME:
            kwargs.update(
                {
                    "sasl_mechanism": self.KAFKA_SASL_MECHANISM.strip().upper(),
                    "sasl_plain_username": self.KAFKA_SASL_USERNAME,
                    "sasl_plain_password": self.KAFKA_SASL_PASSWORD,
                }
            )
        return kwargs


@lru_cache()
def get_settings() -> Settings:
    """Cached settings singleton."""
    return Settings()
