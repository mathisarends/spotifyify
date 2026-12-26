from typing import Any, ClassVar

from pydantic import BaseModel, ConfigDict, JsonValue

type JsonPayload = BaseModel | dict[str, Any] | list[Any] | str | None
type SerializedJsonPayload = dict[str, JsonValue] | list[JsonValue] | str | None
type QueryScalar = str | int | float | bool | None
type QueryValue = QueryScalar | list[QueryScalar]


class QueryParams(BaseModel):
    model_config: ClassVar[ConfigDict] = ConfigDict(extra="allow")


def dump_params(
    params: QueryParams | BaseModel | dict[str, Any] | None,
) -> dict[str, QueryValue] | None:
    if params is None:
        return None
    if isinstance(params, BaseModel):
        return params.model_dump(mode="json", exclude_none=True)
    return QueryParams.model_validate(params).model_dump(mode="json", exclude_none=True)


def dump_payload(payload: JsonPayload) -> SerializedJsonPayload:
    if isinstance(payload, BaseModel):
        return payload.model_dump(mode="json", exclude_none=True)
    return payload
