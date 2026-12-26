from enum import StrEnum

SEARCH_WINDOW = 1000


class ApiMode(StrEnum):
    PERSONAL = "personal"
    BUSINESS = "business"
    DEVELOPMENT = "development"
    EXTENDED = "extended"

    @property
    def is_business(self) -> bool:
        return self in {ApiMode.BUSINESS, ApiMode.EXTENDED}

    @property
    def search_limit(self) -> int:
        return 50 if self.is_business else 10

    @property
    def track_batch_size(self) -> int:
        return 50 if self.is_business else 100
