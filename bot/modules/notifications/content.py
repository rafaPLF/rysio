from dataclasses import dataclass


@dataclass(slots=True)
class NotificationContent:
    content_id: str
    title: str
    url: str
    creator_name: str
    description: str | None = None
    thumbnail_url: str | None = None
    platform_label: str = ""
    published_at: int = 0
