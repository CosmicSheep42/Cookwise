from __future__ import annotations

from datetime import date as dt_date
from typing import Any

from fastapi import HTTPException
from sqlalchemy import func
from sqlalchemy.orm import selectinload

from app.services.friendships import are_friends
from app.services.lists import (
    get_editable_item as _get_editable_item,
    get_accessible_list as _get_accessible_list,
    get_editable_list as _get_editable_list,
    get_accessible_list_query as _get_accessible_list_query,
    get_owned_list_query as _get_owned_list_query,
    require_list_member_manager as _require_list_member_manager,
    require_list_owner as _require_list_owner,
    get_recipe_with_ingredients as _get_recipe_with_ingredients_or_404,
    merge_recipe_ingredients_into_list as _merge_recipe_ingredients_into_list,
    resolve_list_recipe_servings as _resolve_list_recipe_servings,
    subtract_recipe_ingredients_from_list as _subtract_recipe_ingredients_from_list,
    upsert_saved_recipe as _upsert_saved_recipe,
)
from app.chat.tool_registry import ToolRegistry
from app.chat.tool_runtime import ToolExecutionContext, ToolExecutionResult
from app.core.normalization import normalize_item_name
from app.core.time import utc_now_naive
from app.db.session import SessionLocal
from app.models.friend_group import FriendGroup
from app.models.list_item import ListItem
from app.models.list_member import ListMember
from app.models.list_recipe import ListRecipe
from app.models.recipe import Recipe
from app.models.shopping_list import ShoppingList
from app.models.user import User

DEFAULT_LIST_COLOR = "green"


def register_list_tools(registry: ToolRegistry) -> None:
    registry.register("get_lists", get_lists_tool)
    registry.register("create_list", create_list_tool)
    registry.register("update_list", update_list_tool)
    registry.register("delete_list", delete_list_tool)
    registry.register("create_list_item", create_list_item_tool)
    registry.register("update_list_item", update_list_item_tool)
    registry.register("delete_list_item", delete_list_item_tool)
    registry.register("add_recipe_to_list", add_recipe_to_list_tool)
    registry.register("remove_recipe_from_list", remove_recipe_from_list_tool)
    registry.register("add_people_to_list", add_people_to_list_tool)


def get_lists_tool(context: ToolExecutionContext, arguments: dict[str, object]) -> ToolExecutionResult:
    db = SessionLocal()
    try:
        limit = _read_optional_int(arguments, "limit")
        name_query = _read_optional_string(arguments, "name_query")
        query = _get_accessible_list_query(db, context.user_id).order_by(ShoppingList.id.desc())
        if name_query is not None:
            like_term = f"%{name_query.lower()}%"
            query = query.filter(func.lower(ShoppingList.name).like(like_term))
        if limit is not None:
            query = query.limit(max(1, min(limit, 20)))
        shopping_lists = query.all()
        return ToolExecutionResult(
            success=True,
            message=f"Found {len(shopping_lists)} lists.",
            data={"type": "shopping_lists", "lists": [_serialize_list(shopping_list) for shopping_list in shopping_lists]},
        )
    finally:
        db.close()


def create_list_tool(context: ToolExecutionContext, arguments: dict[str, object]) -> ToolExecutionResult:
    db = SessionLocal()
    try:
        name = _read_required_string(arguments, "name")
        color = _read_optional_string(arguments, "color") or DEFAULT_LIST_COLOR
        date_value = _read_optional_date(arguments, "date")

        shopping_list = ShoppingList(user_id=context.user_id, name=name, color=color, date=date_value)
        db.add(shopping_list)
        db.commit()
        created_list = _get_accessible_list(db, context.user_id, shopping_list.id)
        return ToolExecutionResult(
            success=True,
            message=f"Created list '{created_list.name}'.",
            data={"type": "shopping_list", "list": _serialize_list(created_list)},
        )
    except HTTPException as exc:
        return _http_error_result("Could not create the list.", exc)
    except ValueError as exc:
        return _validation_error_result("Could not create the list.", exc)
    finally:
        db.close()


def update_list_tool(context: ToolExecutionContext, arguments: dict[str, object]) -> ToolExecutionResult:
    db = SessionLocal()
    try:
        shopping_list = _resolve_list(db, context.user_id, arguments)

        changed = False
        name = _read_optional_string(arguments, "new_name")
        if name is not None:
            shopping_list.name = name
            changed = True

        color = _read_optional_string(arguments, "new_color")
        if color is not None:
            shopping_list.color = color
            changed = True

        if "new_date" in arguments:
            shopping_list.date = _read_optional_date(arguments, "new_date")
            changed = True

        if not changed:
            return ToolExecutionResult(
                success=False,
                message="No list fields were provided to update.",
                error="Expected at least one of: new_name, new_color, new_date.",
            )

        db.add(shopping_list)
        db.commit()
        updated_list = _get_accessible_list(db, context.user_id, shopping_list.id)
        return ToolExecutionResult(
            success=True,
            message=f"Updated list '{updated_list.name}'.",
            data={"type": "shopping_list", "list": _serialize_list(updated_list)},
        )
    except HTTPException as exc:
        return _http_error_result("Could not update the list.", exc)
    except ValueError as exc:
        return _validation_error_result("Could not update the list.", exc)
    finally:
        db.close()


def delete_list_tool(context: ToolExecutionContext, arguments: dict[str, object]) -> ToolExecutionResult:
    db = SessionLocal()
    try:
        if _read_optional_bool(arguments, "delete_all") is True:
            shopping_lists = _get_owned_list_query(db, context.user_id).all()
            deleted_lists = [{"id": shopping_list.id, "name": shopping_list.name} for shopping_list in shopping_lists]
            for shopping_list in shopping_lists:
                db.delete(shopping_list)
            db.commit()
            return ToolExecutionResult(
                success=True,
                message=f"Deleted {len(deleted_lists)} lists.",
                data={"type": "delete_result", "deleted": True, "deleted_lists": deleted_lists},
            )

        shopping_list = _resolve_list(db, context.user_id, arguments)
        _require_list_owner(db, context.user_id, shopping_list.id)
        deleted_name = shopping_list.name
        deleted_list_id = shopping_list.id
        db.delete(shopping_list)
        db.commit()
        return ToolExecutionResult(
            success=True,
            message=f"Deleted list '{deleted_name}'.",
            data={"type": "delete_result", "deleted": True, "list_id": deleted_list_id, "list_name": deleted_name},
        )
    except HTTPException as exc:
        return _http_error_result("Could not delete the list.", exc)
    except ValueError as exc:
        return _validation_error_result("Could not delete the list.", exc)
    finally:
        db.close()


def create_list_item_tool(context: ToolExecutionContext, arguments: dict[str, object]) -> ToolExecutionResult:
    db = SessionLocal()
    try:
        shopping_list = _resolve_list(db, context.user_id, arguments)
        item = ListItem(
            list_id=shopping_list.id,
            name=_read_required_string(arguments, "item_name"),
            quantity=_read_optional_number(arguments, "quantity"),
            unit=_read_optional_string(arguments, "unit"),
            checked=_read_optional_bool(arguments, "checked") or False,
        )
        db.add(item)
        db.commit()
        db.refresh(item)
        return ToolExecutionResult(
            success=True,
            message=f"Added item '{item.name}' to the list.",
            data={"type": "list_item", "item": _serialize_item(item)},
        )
    except HTTPException as exc:
        return _http_error_result("Could not add the list item.", exc)
    except ValueError as exc:
        return _validation_error_result("Could not add the list item.", exc)
    finally:
        db.close()


def update_list_item_tool(context: ToolExecutionContext, arguments: dict[str, object]) -> ToolExecutionResult:
    db = SessionLocal()
    try:
        item = _resolve_list_item(db, context.user_id, arguments)
        changed = False

        name = _read_optional_string(arguments, "new_item_name")
        if name is not None:
            item.name = name
            changed = True

        if "quantity" in arguments:
            item.quantity = _read_optional_number(arguments, "quantity")
            changed = True

        if "unit" in arguments:
            item.unit = _read_optional_string(arguments, "unit")
            changed = True

        checked = _read_optional_bool(arguments, "checked")
        if checked is not None:
            item.checked = checked
            changed = True

        if not changed:
            return ToolExecutionResult(
                success=False,
                message="No item fields were provided to update.",
                error="Expected at least one of: new_item_name, quantity, unit, checked.",
            )

        db.add(item)
        db.commit()
        db.refresh(item)
        return ToolExecutionResult(
            success=True,
            message=f"Updated item '{item.name}'.",
            data={"type": "list_item", "item": _serialize_item(item)},
        )
    except HTTPException as exc:
        return _http_error_result("Could not update the list item.", exc)
    except ValueError as exc:
        return _validation_error_result("Could not update the list item.", exc)
    finally:
        db.close()


def delete_list_item_tool(context: ToolExecutionContext, arguments: dict[str, object]) -> ToolExecutionResult:
    db = SessionLocal()
    try:
        item = _resolve_list_item(db, context.user_id, arguments)
        deleted_name = item.name
        list_id = item.list_id
        item_id = item.id
        db.delete(item)
        db.commit()
        return ToolExecutionResult(
            success=True,
            message=f"Deleted item '{deleted_name}'.",
            data={"type": "delete_result", "deleted": True, "item_id": item_id, "list_id": list_id},
        )
    except HTTPException as exc:
        return _http_error_result("Could not delete the list item.", exc)
    except ValueError as exc:
        return _validation_error_result("Could not delete the list item.", exc)
    finally:
        db.close()


def add_recipe_to_list_tool(context: ToolExecutionContext, arguments: dict[str, object]) -> ToolExecutionResult:
    db = SessionLocal()
    try:
        shopping_list = _resolve_list(db, context.user_id, arguments)
        recipe = _resolve_recipe(db, arguments)
        list_id = shopping_list.id
        recipe_id = recipe.id
        resolved_servings = _resolve_list_recipe_servings(_read_optional_int(arguments, "servings"), recipe.servings)

        existing_link = (
            db.query(ListRecipe)
            .filter(ListRecipe.list_id == list_id, ListRecipe.recipe_id == recipe_id)
            .first()
        )
        if existing_link is not None:
            _upsert_saved_recipe(db, context.user_id, recipe_id, resolved_servings)
            if existing_link.servings != resolved_servings:
                _subtract_recipe_ingredients_from_list(db, shopping_list, recipe, existing_link.servings)
                existing_link.servings = resolved_servings
                _merge_recipe_ingredients_into_list(db, shopping_list, recipe, existing_link.servings)
                db.add(existing_link)
            db.commit()
            updated_list = _get_accessible_list(db, context.user_id, list_id)
            return ToolExecutionResult(
                success=True,
                message=f"Updated recipe {recipe_id} in list '{updated_list.name}'.",
                data={"type": "shopping_list", "list": _serialize_list(updated_list)},
            )

        db.add(ListRecipe(list_id=list_id, recipe_id=recipe_id, servings=resolved_servings))
        _merge_recipe_ingredients_into_list(db, shopping_list, recipe, resolved_servings)
        _upsert_saved_recipe(db, context.user_id, recipe_id, resolved_servings)
        db.commit()
        updated_list = _get_accessible_list(db, context.user_id, list_id)
        return ToolExecutionResult(
            success=True,
            message=f"Added recipe {recipe_id} to list '{updated_list.name}'.",
            data={"type": "shopping_list", "list": _serialize_list(updated_list)},
        )
    except HTTPException as exc:
        return _http_error_result("Could not add the recipe to the list.", exc)
    except ValueError as exc:
        return _validation_error_result("Could not add the recipe to the list.", exc)
    finally:
        db.close()


def remove_recipe_from_list_tool(context: ToolExecutionContext, arguments: dict[str, object]) -> ToolExecutionResult:
    db = SessionLocal()
    try:
        shopping_list = _resolve_list(db, context.user_id, arguments)
        recipe = _resolve_recipe(db, arguments)
        list_id = shopping_list.id
        recipe_id = recipe.id

        link = (
            db.query(ListRecipe)
            .filter(ListRecipe.list_id == list_id, ListRecipe.recipe_id == recipe_id)
            .first()
        )
        if link is not None:
            db.delete(link)
            _subtract_recipe_ingredients_from_list(db, shopping_list, recipe, link.servings)
            db.commit()

        updated_list = _get_accessible_list(db, context.user_id, list_id)
        return ToolExecutionResult(
            success=True,
            message=f"Removed recipe {recipe_id} from list '{updated_list.name}'.",
            data={"type": "shopping_list", "list": _serialize_list(updated_list)},
        )
    except HTTPException as exc:
        return _http_error_result("Could not remove the recipe from the list.", exc)
    except ValueError as exc:
        return _validation_error_result("Could not remove the recipe from the list.", exc)
    finally:
        db.close()


def add_people_to_list_tool(context: ToolExecutionContext, arguments: dict[str, object]) -> ToolExecutionResult:
    db = SessionLocal()
    try:
        shopping_list = _resolve_list(db, context.user_id, arguments)
        _require_list_member_manager(db, context.user_id, shopping_list.id)
        friend_usernames = _read_string_list(arguments, "friend_usernames")
        group_names = _read_string_list(arguments, "group_names")
        mention_tokens = _read_string_list(arguments, "mentions")
        parsed_friend_usernames, parsed_group_names = _parse_mentions(mention_tokens)

        merged_friend_usernames = _merge_unique_names(friend_usernames, parsed_friend_usernames)
        merged_group_names = _merge_unique_names(group_names, parsed_group_names)

        if not merged_friend_usernames and not merged_group_names:
            return ToolExecutionResult(
                success=False,
                message="No collaborators were provided.",
                error="Provide at least one friend_usernames, group_names, or mentions entry.",
            )

        candidate_friend_ids = set(_resolve_friend_user_ids(db, context.user_id, merged_friend_usernames))
        candidate_friend_ids.update(_resolve_group_member_user_ids(db, context.user_id, merged_group_names))

        if not candidate_friend_ids:
            return ToolExecutionResult(
                success=False,
                message="No collaborators were resolved from the provided mentions.",
                error="No matching friends or group members were found.",
            )

        existing_member_ids = {shopping_list.user_id} | {
            membership.user_id for membership in shopping_list.shared_memberships
        }
        friend_users = {
            user.id: user
            for user in db.query(User).filter(User.id.in_(sorted(candidate_friend_ids))).all()
        }

        ids_to_add: list[int] = []
        for friend_user_id in sorted(candidate_friend_ids):
            if friend_user_id == context.user_id:
                continue
            if friend_user_id in existing_member_ids:
                continue
            friend_user = friend_users.get(friend_user_id)
            if friend_user is None:
                continue
            if not are_friends(db, context.user_id, friend_user.id):
                raise ValueError(f"@{friend_user.username} is not a friend of the current user.")
            ids_to_add.append(friend_user_id)

        if not ids_to_add:
            return ToolExecutionResult(
                success=False,
                message="Everyone mentioned already has access to the list.",
                error="All resolved collaborators already have access.",
            )

        now = utc_now_naive()
        for friend_user_id in ids_to_add:
            db.add(
                ListMember(
                    list_id=shopping_list.id,
                    user_id=friend_user_id,
                    invited_by_user_id=context.user_id,
                    created_at=now,
                )
            )

        db.commit()
        updated_list = _get_accessible_list(db, context.user_id, shopping_list.id)
        added_usernames = [
            user.username
            for user_id in ids_to_add
            if (user := friend_users.get(user_id)) is not None and user.username
        ]
        return ToolExecutionResult(
            success=True,
            message=f"Added {len(ids_to_add)} collaborators to list '{updated_list.name}'.",
            data={
                "type": "shopping_list",
                "list": _serialize_list(updated_list),
                "added_usernames": added_usernames,
            },
        )
    except HTTPException as exc:
        return _http_error_result("Could not add collaborators to the list.", exc)
    except ValueError as exc:
        return _validation_error_result("Could not add collaborators to the list.", exc)
    finally:
        db.close()


def _serialize_list(shopping_list: ShoppingList) -> dict[str, Any]:
    return {
        "id": shopping_list.id,
        "name": shopping_list.name,
        "color": shopping_list.color,
        "date": shopping_list.date.isoformat() if shopping_list.date is not None else None,
        "owner": _serialize_user_summary(shopping_list.owner),
        "collaborators": [_serialize_user_summary(user) for user in shopping_list.collaborators],
        "items": [_serialize_item(item) for item in shopping_list.items],
        "recipe_ids": shopping_list.recipe_ids,
        "list_recipes": [
            {"recipe_id": link.recipe_id, "servings": link.servings}
            for link in shopping_list.list_recipes
        ],
    }


def _serialize_item(item: ListItem) -> dict[str, Any]:
    return {
        "id": item.id,
        "list_id": item.list_id,
        "name": item.name,
        "quantity": item.quantity,
        "unit": item.unit,
        "checked": item.checked,
    }


def _serialize_user_summary(user: Any) -> dict[str, Any] | None:
    if user is None:
        return None
    return {
        "id": user.id,
        "username": user.username,
        "auth_user_id": user.auth_user_id,
    }


def _parse_mentions(mentions: list[str]) -> tuple[list[str], list[str]]:
    friend_usernames: list[str] = []
    group_names: list[str] = []

    for raw_mention in mentions:
        mention = raw_mention.strip()
        lowered = mention.casefold()

        if lowered.startswith("@[friend:") and mention.endswith("]"):
            friend_usernames.append(mention[len("@[friend:"):-1].strip())
            continue
        if lowered.startswith("@[group:") and mention.endswith("]"):
            group_names.append(mention[len("@[group:"):-1].strip())
            continue
        if lowered.startswith("@group:"):
            group_names.append(mention[len("@group:"):].strip())
            continue
        if mention.startswith("@"):
            friend_usernames.append(mention[1:].strip())
            continue

        friend_usernames.append(mention)

    return _clean_name_list(friend_usernames), _clean_name_list(group_names)


def _merge_unique_names(primary: list[str], secondary: list[str]) -> list[str]:
    merged: list[str] = []
    seen: set[str] = set()
    for value in [*primary, *secondary]:
        normalized = value.casefold()
        if normalized in seen:
            continue
        seen.add(normalized)
        merged.append(value)
    return merged


def _resolve_friend_user_ids(db, user_id: int, usernames: list[str]) -> list[int]:
    if not usernames:
        return []

    resolved_ids: list[int] = []
    for username in usernames:
        normalized_username = _normalize_friend_reference(username)
        exact_matches = db.query(User).filter(func.lower(User.username) == normalized_username.lower()).all()
        matches = exact_matches or db.query(User).filter(
            func.lower(User.username).like(f"%{normalized_username.lower()}%")
        ).all()
        user = _resolve_single_match(matches, "friend", normalized_username)
        if not are_friends(db, user_id, user.id):
            raise ValueError(f"@{user.username} is not a friend of the current user.")
        resolved_ids.append(user.id)
    return resolved_ids


def _resolve_group_member_user_ids(db, user_id: int, group_names: list[str]) -> list[int]:
    if not group_names:
        return []

    resolved_ids: list[int] = []
    for group_name in group_names:
        normalized_group_name = _normalize_group_reference(group_name)
        exact_matches = (
            db.query(FriendGroup)
            .options(selectinload(FriendGroup.members))
            .filter(FriendGroup.user_id == user_id, func.lower(FriendGroup.name) == normalized_group_name.lower())
            .all()
        )
        matches = exact_matches or (
            db.query(FriendGroup)
            .options(selectinload(FriendGroup.members))
            .filter(
                FriendGroup.user_id == user_id,
                func.lower(FriendGroup.name).like(f"%{normalized_group_name.lower()}%"),
            )
            .all()
        )
        group = _resolve_single_match(matches, "group", normalized_group_name)
        resolved_ids.extend(member.friend_user_id for member in group.members)
    return resolved_ids


def _normalize_friend_reference(value: str) -> str:
    normalized = value.strip()
    lowered = normalized.casefold()
    if lowered.startswith("@[friend:") and normalized.endswith("]"):
        return normalized[len("@[friend:"):-1].strip()
    if lowered.startswith("@friend:"):
        return normalized[len("@friend:"):].strip()
    if normalized.startswith("@"):
        return normalized[1:].strip()
    return normalized


def _normalize_group_reference(value: str) -> str:
    normalized = value.strip()
    lowered = normalized.casefold()
    if lowered.startswith("@[group:") and normalized.endswith("]"):
        return normalized[len("@[group:"):-1].strip()
    if lowered.startswith("@group:"):
        return normalized[len("@group:"):].strip()
    if normalized.startswith("@"):
        return normalized[1:].strip()
    return normalized


def _resolve_list(db, user_id: int, arguments: dict[str, object]) -> ShoppingList:
    list_id = _read_optional_int(arguments, "list_id")
    if list_id is not None:
        return _get_editable_list(db, user_id, list_id)

    list_name = _read_optional_string(arguments, "list_name")
    if list_name is None:
        raise ValueError("Provide 'list_name' for natural-language list operations.")

    matches = (
        _get_accessible_list_query(db, user_id)
        .filter(func.lower(ShoppingList.name) == list_name.lower())
        .order_by(ShoppingList.id.desc())
        .all()
    )
    if not matches:
        partial_matches = (
            _get_accessible_list_query(db, user_id)
            .filter(func.lower(ShoppingList.name).like(f"%{list_name.lower()}%"))
            .order_by(ShoppingList.id.desc())
            .all()
        )
        matches = partial_matches

    return _resolve_single_match(matches, "list", list_name)


def _resolve_list_item(db, user_id: int, arguments: dict[str, object]) -> ListItem:
    item_id = _read_optional_int(arguments, "item_id")
    if item_id is not None:
        return _get_editable_item(db, user_id, item_id)

    shopping_list = _resolve_list(db, user_id, arguments)
    item_name = _read_optional_string(arguments, "item_name")
    if item_name is None:
        raise ValueError("Provide 'item_name' for natural-language item operations.")

    normalized_target = normalize_item_name(item_name)
    exact_matches = [
        item for item in shopping_list.items if normalize_item_name(item.name) == normalized_target
    ]
    if exact_matches:
        return _resolve_single_match(exact_matches, "list item", item_name)

    partial_matches = [
        item for item in shopping_list.items if normalized_target in normalize_item_name(item.name)
    ]
    return _resolve_single_match(partial_matches, "list item", item_name)


def _resolve_recipe(db, arguments: dict[str, object]) -> Recipe:
    recipe_id = _read_optional_int(arguments, "recipe_id")
    if recipe_id is not None:
        return _get_recipe_with_ingredients_or_404(db, recipe_id)

    recipe_name = _read_optional_string(arguments, "recipe_name")
    if recipe_name is None:
        raise ValueError("Provide 'recipe_name' for natural-language recipe operations.")

    exact_matches = (
        db.query(Recipe)
        .filter(func.lower(Recipe.name) == recipe_name.lower())
        .order_by(Recipe.id.asc())
        .all()
    )
    if exact_matches:
        return _resolve_single_match(exact_matches, "recipe", recipe_name)

    partial_matches = (
        db.query(Recipe)
        .filter(func.lower(Recipe.name).like(f"%{recipe_name.lower()}%"))
        .order_by(Recipe.id.asc())
        .all()
    )
    return _resolve_single_match(partial_matches, "recipe", recipe_name)


def _resolve_single_match(matches: list[Any], entity_label: str, requested_name: str) -> Any:
    if not matches:
        raise ValueError(f"No {entity_label} matched '{requested_name}'.")
    if len(matches) > 1:
        candidate_names = ", ".join(_display_name(match) for match in matches[:5])
        raise ValueError(
            f"Multiple {entity_label}s matched '{requested_name}': {candidate_names}. Be more specific."
        )
    return matches[0]


def _display_name(entity: Any) -> str:
    if hasattr(entity, "name"):
        return str(entity.name)
    return str(getattr(entity, "id", entity))


def _read_required_string(arguments: dict[str, object], key: str) -> str:
    value = _read_optional_string(arguments, key)
    if value is None:
        raise ValueError(f"'{key}' must be a non-empty string.")
    return value


def _read_optional_string(arguments: dict[str, object], key: str) -> str | None:
    value = arguments.get(key)
    if value is None:
        return None
    if not isinstance(value, str):
        raise ValueError(f"'{key}' must be a string.")
    stripped = value.strip()
    if not stripped:
        return None
    return stripped


def _read_string_list(arguments: dict[str, object], key: str) -> list[str]:
    value = arguments.get(key)
    if value is None:
        return []
    if not isinstance(value, list):
        raise ValueError(f"'{key}' must be an array of strings.")
    return _clean_name_list([item for item in value if isinstance(item, str)])


def _clean_name_list(values: list[str]) -> list[str]:
    cleaned = [value.strip() for value in values if value.strip()]
    return cleaned


def _read_required_int(arguments: dict[str, object], key: str) -> int:
    value = _read_optional_int(arguments, key)
    if value is None:
        raise ValueError(f"'{key}' must be an integer.")
    return value


def _read_optional_int(arguments: dict[str, object], key: str) -> int | None:
    value = arguments.get(key)
    if value is None:
        return None
    if isinstance(value, bool) or not isinstance(value, int):
        raise ValueError(f"'{key}' must be an integer.")
    return value


def _read_optional_number(arguments: dict[str, object], key: str) -> float | None:
    value = arguments.get(key)
    if value is None:
        return None
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ValueError(f"'{key}' must be a number.")
    return float(value)


def _read_optional_bool(arguments: dict[str, object], key: str) -> bool | None:
    value = arguments.get(key)
    if value is None:
        return None
    if isinstance(value, bool):
        return value
    if isinstance(value, str):
        normalized = value.strip().lower()
        if normalized in {"true", "1", "yes", "on"}:
            return True
        if normalized in {"false", "0", "no", "off"}:
            return False
    raise ValueError(f"'{key}' must be a boolean.")


def _read_optional_date(arguments: dict[str, object], key: str) -> dt_date | None:
    value = arguments.get(key)
    if value is None:
        return None
    if not isinstance(value, str):
        raise ValueError(f"'{key}' must be an ISO date string or null.")
    stripped = value.strip()
    if not stripped:
        return None
    try:
        return dt_date.fromisoformat(stripped)
    except ValueError as exc:
        raise ValueError(f"'{key}' must be a valid ISO date in YYYY-MM-DD format.") from exc


def _http_error_result(message: str, exc: HTTPException) -> ToolExecutionResult:
    detail = exc.detail if isinstance(exc.detail, str) else str(exc.detail)
    return ToolExecutionResult(success=False, message=message, error=detail)


def _validation_error_result(message: str, exc: ValueError) -> ToolExecutionResult:
    return ToolExecutionResult(success=False, message=message, error=str(exc))
