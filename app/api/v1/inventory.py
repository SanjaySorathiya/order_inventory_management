"""Working inventory CRUD and validated catalog queries for T03 and T07."""

from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Path, Query, Response, status

from app.api.deps import (
    AdminUserDependency,
    DatabaseSessionDependency,
    OptionalUserDependency,
    PaginationDependency,
    SettingsDependency,
    get_inventory_store,
    reject_repeated_query_parameters,
)
from app.api.errors import DomainError
from app.schemas.inventory import (
    MAX_INT64,
    InventoryCreate,
    InventoryPage,
    InventoryPatch,
    InventoryQuery,
    InventoryRead,
    InventoryReplace,
)
from app.services.inventory import InventoryStore
from app.services.persistence import (
    create_inventory_db,
    deactivate_inventory_db,
    inventory_detail,
    list_inventory_db,
    read_inventory_db,
    update_inventory_db,
)

router = APIRouter(prefix="/inventory", tags=["Inventory"])
ItemId = Annotated[int, Path(gt=0, le=MAX_INT64)]
Store = Annotated[InventoryStore, Depends(get_inventory_store)]

NOT_FOUND = {
    "description": "No active inventory item has this identifier.",
    "content": {
        "application/json": {
            "example": {
                "detail": {
                    "code": "inventory_item_not_found",
                    "message": "Inventory item was not found.",
                }
            }
        }
    },
}
NOT_READY = {
    "description": (
        "Inventory administration is disabled in production until T15-T16 "
        "authentication exists."
    ),
    "content": {
        "application/json": {
            "example": {
                "detail": {
                    "code": "inventory_administration_not_ready",
                    "message": "Inventory administration requires T15-T16 authentication.",
                }
            }
        }
    },
}
DUPLICATE_SKU = {
    "description": "Another inventory item already uses this SKU.",
    "content": {
        "application/json": {
            "example": {
                "detail": {
                    "code": "duplicate_sku",
                    "message": "An inventory item already uses this SKU.",
                }
            }
        }
    },
}


@router.get(
    "",
    response_model=InventoryPage,
    summary="List active inventory",
    description=(
        "Filters, sorts, and paginates active items. Requesting "
        "`include_inactive=true` is refused until admin authentication exists (T16)."
    ),
    responses={
        403: {
            "description": "Inactive inventory was requested without admin authentication.",
        }
    },
    dependencies=[Depends(reject_repeated_query_parameters)],
)
async def list_inventory(
    query: Annotated[InventoryQuery, Query()],
    store: Store,
    pagination: PaginationDependency,
    session: DatabaseSessionDependency,
    settings: SettingsDependency,
    optional_user: OptionalUserDependency,
) -> InventoryPage:
    """Filter first, sort next, then paginate."""
    query.limit = pagination.limit
    query.offset = pagination.offset
    if query.include_inactive == "true" and (
        optional_user is None or optional_user.role != "admin"
    ):
        raise HTTPException(
            status_code=403,
            detail={
                "code": "forbidden",
                "message": "Inactive inventory requires an authenticated admin.",
            },
        )
    if settings.environment in {"test", "production"}:
        return store.list(query)
    page = await list_inventory_db(
        session,
        q=query.q,
        in_stock=query.in_stock,
        sort=query.sort,
        direction=query.direction,
        limit=query.limit,
        offset=query.offset,
        include_inactive=query.include_inactive == "true",
    )
    return InventoryPage.model_validate(page)


@router.get(
    "/{item_id}",
    response_model=InventoryRead,
    summary="Get one active inventory item",
    description="Returns the public representation of an active item by ID.",
    responses={404: NOT_FOUND},
)
async def read_inventory(
    item_id: ItemId,
    store: Store,
    session: DatabaseSessionDependency,
    settings: SettingsDependency,
    optional_user: OptionalUserDependency,
) -> InventoryRead:
    include_inactive = optional_user is not None
    if optional_user is None:
        include_inactive = False
    if settings.environment in {"test", "production"}:
        try:
            item = store.read(item_id, include_inactive=include_inactive)
        except DomainError:
            raise HTTPException(
                status_code=404,
                detail={
                    "code": "inventory_item_not_found",
                    "message": "Inventory item was not found.",
                },
            )
        if (
            not item.is_active
            and optional_user is not None
            and optional_user.role == "customer"
        ):
            raise HTTPException(
                status_code=403,
                detail={"code": "forbidden", "message": "Inactive inventory is restricted."},
            )
        return item
    item = await read_inventory_db(
        session,
        item_id,
        include_inactive=include_inactive,
    )
    if not item.is_active and optional_user is not None and optional_user.role == "customer":
        raise HTTPException(
            status_code=403,
            detail={"code": "forbidden", "message": "Inactive inventory is restricted."},
        )
    return InventoryRead.model_validate(inventory_detail(item))


@router.post(
    "",
    status_code=status.HTTP_201_CREATED,
    response_model=InventoryRead,
    summary="Create an inventory item",
    description=(
        "Creates an item with an immutable SKU. Returns 201 with a `Location` "
        "header. Disabled in production until authentication exists."
    ),
    responses={409: DUPLICATE_SKU, 501: NOT_READY},
)
async def create_inventory(
    body: InventoryCreate,
    response: Response,
    store: Store,
    session: DatabaseSessionDependency,
    settings: SettingsDependency,
    _admin: AdminUserDependency,
) -> InventoryRead:
    if settings.environment in {"test", "production"}:
        item = store.create(body)
        response.headers["Location"] = f"/api/v1/inventory/{item.id}"
        return item
    persisted = await create_inventory_db(session, body)
    item = InventoryRead.model_validate(inventory_detail(persisted))
    response.headers["Location"] = f"/api/v1/inventory/{item.id}"
    return item


@router.put(
    "/{item_id}",
    response_model=InventoryRead,
    summary="Replace an inventory item",
    description=(
        "Replaces every mutable field of an existing item. Never creates an item; "
        "SKU and identifiers are immutable."
    ),
    responses={404: NOT_FOUND, 501: NOT_READY},
)
async def replace_inventory(
    item_id: ItemId,
    body: InventoryReplace,
    store: Store,
    session: DatabaseSessionDependency,
    settings: SettingsDependency,
    _admin: AdminUserDependency,
) -> InventoryRead:
    """Replace all mutable fields of an existing item; never creates an item."""
    if settings.environment in {"test", "production"}:
        return store.update(item_id, body)
    item = await update_inventory_db(session, item_id, body)
    return InventoryRead.model_validate(inventory_detail(item))


@router.patch(
    "/{item_id}",
    response_model=InventoryRead,
    summary="Update selected inventory fields",
    description=(
        "Changes only supplied fields. Explicit `null` clears only `description`; "
        "an empty body is rejected with 422."
    ),
    responses={404: NOT_FOUND, 501: NOT_READY},
)
async def patch_inventory(
    item_id: ItemId,
    body: InventoryPatch,
    store: Store,
    session: DatabaseSessionDependency,
    settings: SettingsDependency,
    _admin: AdminUserDependency,
) -> InventoryRead:
    """Only explicitly supplied fields change; nullable description can be cleared."""
    if settings.environment in {"test", "production"}:
        return store.update(item_id, body)
    item = await update_inventory_db(session, item_id, body)
    return InventoryRead.model_validate(inventory_detail(item))


@router.delete(
    "/{item_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    response_class=Response,
    summary="Deactivate an inventory item",
    description=(
        "Deactivates the item while preserving its SKU and stock. Returns an empty "
        "204 response; repeated calls are idempotent."
    ),
    responses={404: NOT_FOUND, 501: NOT_READY},
)
async def delete_inventory(
    item_id: ItemId,
    store: Store,
    session: DatabaseSessionDependency,
    settings: SettingsDependency,
    _admin: AdminUserDependency,
) -> Response:
    """Deactivate while preserving the SKU and stock; repeated calls are idempotent."""
    if settings.environment in {"test", "production"}:
        store.deactivate(item_id)
    else:
        await deactivate_inventory_db(session, item_id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)
