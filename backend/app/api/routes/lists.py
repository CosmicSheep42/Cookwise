from __future__ import annotations

from fastapi import APIRouter, Body, Depends, HTTPException, status
from sqlalchemy.orm import Session, selectinload

from app.api.deps import get_db, get_current_user
from app.core.time import utc_now_naive
from app.models.friend_group import FriendGroup
from app.models.friend_group_member import FriendGroupMember
from app.models.list_item import ListItem
from app.models.list_member import ListMember
from app.models.list_recipe import ListRecipe
from app.models.shopping_list import ShoppingList
from app.models.user import User
from app.services.friendships import are_friends
from app.services.lists import (
    get_accessible_list as _get_accessible_list,
    get_accessible_list_query as _get_accessible_list_query,
    get_editable_item as _get_editable_item,
    get_editable_list as _get_editable_list,
    require_list_member_manager as _require_list_member_manager,
    require_list_owner as _require_list_owner,
    get_recipe_with_ingredients as _get_recipe_with_ingredients_or_404,
    merge_recipe_ingredients_into_list as _merge_recipe_ingredients_into_list,
    resolve_list_recipe_servings as _resolve_list_recipe_servings,
    subtract_recipe_ingredients_from_list as _subtract_recipe_ingredients_from_list,
    upsert_saved_recipe as _upsert_saved_recipe,
)
from app.schemas.list import (
    BulkDeleteListItemsPayload,
    ListItemCreate,
    ListRecipeCreate,
    ListItemResponse,
    ListItemUpdate,
    ShareListPayload,
    ShoppingListCreate,
    ShoppingListResponse,
    ShoppingListUpdate,
)

router = APIRouter(prefix="/lists", tags=["lists"])


@router.get("", response_model=list[ShoppingListResponse])
def get_lists(
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> list[ShoppingList]:
    return _get_accessible_list_query(db, current_user.id).order_by(ShoppingList.id.desc()).all()


@router.post("", response_model=ShoppingListResponse, status_code=status.HTTP_201_CREATED)
def create_list(
    payload: ShoppingListCreate,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> ShoppingList:
    shopping_list = ShoppingList(user_id=current_user.id, **payload.model_dump())
    db.add(shopping_list)
    db.commit()
    return _get_accessible_list(db, current_user.id, shopping_list.id)


@router.patch("/{list_id}", response_model=ShoppingListResponse)
def update_list(
    list_id: int,
    payload: ShoppingListUpdate,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> ShoppingList:
    shopping_list = _get_editable_list(db, current_user.id, list_id)

    for field, value in payload.model_dump(exclude_unset=True).items():
        setattr(shopping_list, field, value)

    db.add(shopping_list)
    db.commit()
    return _get_accessible_list(db, current_user.id, list_id)


@router.delete("/{list_id}")
def delete_list(
    list_id: int,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict[str, bool]:
    shopping_list = _require_list_owner(db, current_user.id, list_id)
    db.delete(shopping_list)
    db.commit()
    return {"success": True}


@router.post("/{list_id}/share", response_model=ShoppingListResponse)
def share_list_with_friend(
    list_id: int,
    payload: ShareListPayload,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> ShoppingList:
    shopping_list = _require_list_member_manager(db, current_user.id, list_id)

    group_ids = sorted(set(payload.group_ids))
    grouped_friend_ids: set[int] = set()
    if group_ids:
        groups = (
            db.query(FriendGroup)
            .options(selectinload(FriendGroup.members))
            .filter(FriendGroup.user_id == current_user.id, FriendGroup.id.in_(group_ids))
            .all()
        )
        if len(groups) != len(group_ids):
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="One or more groups were not found")
        for group in groups:
            grouped_friend_ids.update(member.friend_user_id for member in group.members)

    explicit_friend_ids = set(payload.friend_user_ids)
    if payload.friend_user_id is not None:
        explicit_friend_ids.add(payload.friend_user_id)

    candidate_friend_ids = sorted(explicit_friend_ids | grouped_friend_ids)
    if not candidate_friend_ids:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Select at least one friend or group")

    existing_member_ids = {shopping_list.user_id} | {
        membership.user_id for membership in shopping_list.shared_memberships
    }
    friend_users = {
        user.id: user
        for user in db.query(User).filter(User.id.in_(candidate_friend_ids)).all()
    }
    if len(friend_users) != len(candidate_friend_ids):
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="One or more friends were not found")

    ids_to_add: list[int] = []
    for friend_user_id in candidate_friend_ids:
        if friend_user_id == current_user.id:
            continue
        if friend_user_id in existing_member_ids:
            continue
        friend_user = friend_users[friend_user_id]
        if not are_friends(db, current_user.id, friend_user.id):
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="You can only share lists with friends")
        ids_to_add.append(friend_user_id)

    if not ids_to_add:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="All selected friends already have access to the list")

    now = utc_now_naive()
    for friend_user_id in ids_to_add:
        db.add(
            ListMember(
                list_id=shopping_list.id,
                user_id=friend_user_id,
                invited_by_user_id=current_user.id,
                created_at=now,
            )
        )
    db.commit()
    return _get_accessible_list(db, current_user.id, shopping_list.id)


@router.delete("/{list_id}/members/{member_user_id}", response_model=ShoppingListResponse)
def remove_list_member(
    list_id: int,
    member_user_id: int,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> ShoppingList:
    shopping_list = _require_list_member_manager(db, current_user.id, list_id)

    if member_user_id == shopping_list.user_id:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="The list owner cannot be removed")

    membership = (
        db.query(ListMember)
        .filter(ListMember.list_id == shopping_list.id, ListMember.user_id == member_user_id)
        .first()
    )
    if membership is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Collaborator not found")

    db.delete(membership)
    db.commit()
    return _get_accessible_list(db, current_user.id, shopping_list.id)


@router.post("/{list_id}/items", response_model=ListItemResponse, status_code=status.HTTP_201_CREATED)
def create_list_item(
    list_id: int,
    payload: ListItemCreate,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> ListItem:
    _get_editable_list(db, current_user.id, list_id)

    item = ListItem(list_id=list_id, **payload.model_dump())
    db.add(item)
    db.commit()
    db.refresh(item)
    return item


@router.post("/{list_id}/recipes/{recipe_id}", response_model=ShoppingListResponse)
def add_recipe_to_list(
    list_id: int,
    recipe_id: int,
    payload: ListRecipeCreate | None = Body(default=None),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> ShoppingList:
    shopping_list = _get_editable_list(db, current_user.id, list_id)

    recipe = _get_recipe_with_ingredients_or_404(db, recipe_id)
    resolved_servings = _resolve_list_recipe_servings(
        payload.servings if payload is not None else None,
        recipe.servings,
    )

    existing_link = (
        db.query(ListRecipe)
        .filter(ListRecipe.list_id == list_id, ListRecipe.recipe_id == recipe_id)
        .first()
    )
    if existing_link:
        _upsert_saved_recipe(db, current_user.id, recipe_id, resolved_servings)
        if existing_link.servings != resolved_servings:
            _subtract_recipe_ingredients_from_list(db, shopping_list, recipe, existing_link.servings)
            existing_link.servings = resolved_servings
            _merge_recipe_ingredients_into_list(db, shopping_list, recipe, existing_link.servings)
            db.add(existing_link)
        db.commit()
        return _get_accessible_list(db, current_user.id, shopping_list.id)

    db.add(ListRecipe(list_id=list_id, recipe_id=recipe_id, servings=resolved_servings))
    _merge_recipe_ingredients_into_list(db, shopping_list, recipe, resolved_servings)
    _upsert_saved_recipe(db, current_user.id, recipe_id, resolved_servings)
    db.commit()

    return _get_accessible_list(db, current_user.id, shopping_list.id)


@router.delete("/{list_id}/recipes/{recipe_id}", response_model=ShoppingListResponse)
def remove_recipe_from_list(
    list_id: int,
    recipe_id: int,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> ShoppingList:
    shopping_list = _get_editable_list(db, current_user.id, list_id)
    recipe = _get_recipe_with_ingredients_or_404(db, recipe_id)

    link = (
        db.query(ListRecipe)
        .filter(ListRecipe.list_id == list_id, ListRecipe.recipe_id == recipe_id)
        .first()
    )
    if link:
        db.delete(link)
        _subtract_recipe_ingredients_from_list(db, shopping_list, recipe, link.servings)
        db.commit()

    return _get_accessible_list(db, current_user.id, shopping_list.id)


@router.post("/{list_id}/items/bulk-delete")
def bulk_delete_list_items(
    list_id: int,
    payload: BulkDeleteListItemsPayload,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict[str, bool]:
    _get_editable_list(db, current_user.id, list_id)

    if payload.item_ids:
        (
            db.query(ListItem)
            .filter(ListItem.list_id == list_id, ListItem.id.in_(payload.item_ids))
            .delete(synchronize_session=False)
        )
        db.commit()

    return {"success": True}


@router.patch("/items/{item_id}", response_model=ListItemResponse)
def update_list_item(
    item_id: int,
    payload: ListItemUpdate,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> ListItem:
    item = _get_editable_item(db, current_user.id, item_id)

    for field, value in payload.model_dump(exclude_unset=True).items():
        setattr(item, field, value)

    db.add(item)
    db.commit()
    db.refresh(item)
    return item


@router.delete("/items/{item_id}")
def delete_list_item(
    item_id: int,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict[str, bool]:
    item = _get_editable_item(db, current_user.id, item_id)
    db.delete(item)
    db.commit()
    return {"success": True}
