import uuid
from datetime import datetime
from typing import Annotated, Literal, Union
from pydantic import BaseModel, Field


class CategorySummary(BaseModel):
    id: uuid.UUID
    name: str
    color: str

    model_config = {"from_attributes": True}


class SourceSummary(BaseModel):
    id: uuid.UUID
    name: str
    source_type: str

    model_config = {"from_attributes": True}


class NewsItemOut(BaseModel):
    kind: Literal["item"] = "item"
    id: uuid.UUID
    title: str
    url: str
    abstract: str | None
    extracted_keywords: list[str] | None = None
    image_url: str | None
    relevance_score: int | None
    impact_score: int | None
    llm_processed: bool
    llm_provider: str | None = None
    llm_model: str | None = None
    is_read: bool
    is_relevant: bool
    is_disliked: bool
    read_later: bool
    published_at: datetime | None
    fetched_at: datetime
    last_shown_at: datetime | None = None
    source: SourceSummary | None = None
    categories: list[CategorySummary] = []

    model_config = {"from_attributes": True}


class ClusterItemOut(BaseModel):
    id: uuid.UUID
    title: str
    url: str
    image_url: str | None = None
    source_summary: str | None
    fetched_at: datetime
    source: SourceSummary | None = None
    llm_provider: str | None = None
    llm_model: str | None = None

    model_config = {"from_attributes": True}


class NewsClusterOut(BaseModel):
    kind: Literal["cluster"] = "cluster"
    id: uuid.UUID
    title: str | None = None
    unified_abstract: str | None
    extracted_keywords: list[str] | None = None
    relevance_score: int | None
    impact_score: int | None
    is_read: bool
    last_read_at: datetime | None = None
    is_relevant: bool
    is_disliked: bool = False
    read_later: bool
    llm_processed: bool
    llm_provider: str | None = None
    llm_model: str | None = None
    published_at: datetime | None
    categories: list[CategorySummary] = []
    items: list[ClusterItemOut] = []

    model_config = {"from_attributes": True}


FeedEntry = Annotated[Union[NewsItemOut, NewsClusterOut], Field(discriminator="kind")]


class NewsItemPatch(BaseModel):
    is_read: bool | None = None
    is_relevant: bool | None = None
    read_later: bool | None = None


class ProviderInfo(BaseModel):
    name: str
    is_primary: bool
    model: str | None = None
    base_url: str | None = None


class LLMConfigOut(BaseModel):
    providers: list[ProviderInfo]


class LLMConfigUpdate(BaseModel):
    llm_provider: str | None = None
    anthropic_model: str | None = None
    ollama_base_url: str | None = None
    ollama_model: str | None = None


class ProviderHealth(BaseModel):
    name: str
    healthy: bool


class HealthOut(BaseModel):
    db: bool
    redis: bool
    llm: bool
    provider_health: list[ProviderHealth] = []


class ModelUsageOut(BaseModel):
    model: str
    # Successful requests in rolling windows ending now -- not calendar
    # hour/day buckets. See services/llm/usage.py.
    hour: int
    day: int


class LLMUsageOut(BaseModel):
    models: list[ModelUsageOut]


class ProcessingBacklogOut(BaseModel):
    """How much is waiting on the concurrency-1 `process` queue.

    Processing is LIFO (newest first), which is what keeps this morning's
    news ahead of yesterday's leftovers -- but it means a backlog that grows
    faster than throughput never drains its tail. Nothing in the app
    reported that before, so the one documented symptom of the tradeoff was
    invisible. `oldest_unprocessed_at` is the real signal: a count that
    hovers is fine, a count whose oldest entry keeps receding is starvation.
    """

    items: int
    clusters: int
    total: int
    oldest_unprocessed_at: datetime | None = None


class EmbeddingHealthOut(BaseModel):
    """Why semantic clustering is or isn't working.

    `configured` separates "off by design" from "broken" -- embeddings come
    from Ollama whichever provider handles text generation, so an
    Anthropic-only deployment legitimately has none.

    `dimensions` is what this endpoint exists for: a wrong
    OLLAMA_EMBEDDING_MODEL that is pulled and answering succeeds on every
    call, returns the wrong vector width, and gets silently discarded, so
    clustering degrades to keyword overlap with no visible symptom.
    """

    configured: bool
    model: str | None = None
    healthy: bool
    expected_dimensions: int
    dimensions: int | None = None
    dimension_mismatch: bool = False
    error: str | None = None


class TTSHealthOut(BaseModel):
    provider: str  # "piper" or "network"
    healthy: bool
    base_url: str | None = None  # only set for "network"
    # Whether the configured engine actually honors PodcastShow.speech_rate
    # (Chatterbox doesn't) -- lets the podcast show form warn instead of
    # showing a Speech Speed slider that silently does nothing.
    supports_speech_rate: bool = True
    # Whether the configured engine honors a per-host exaggeration value
    # (only Chatterbox does) -- lets the podcast show form show that control
    # only when it would actually do something.
    supports_exaggeration: bool = False
    # Whether TTS_SERVICE_URL is set, i.e. whether "network" is usable as a
    # per-host engine pin (PodcastHostSchema.tts_provider) regardless of
    # which provider is the deployment's global default -- Piper needs no
    # such check since it's always available in-process.
    network_configured: bool = False
    # Which engine actually synthesizes ("piper" in-process, or whatever
    # TTS_ENGINE the remote tts_service runs). None when the provider is
    # "network" and the health check couldn't reach it to find out.
    engine: str | None = None
