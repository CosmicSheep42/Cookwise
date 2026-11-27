from fastapi import HTTPException, status
from sqlalchemy import or_
from sqlalchemy.orm import Session, selectinload

from app.core.normalization import normalize_item_name
from app.models.list_item import ListItem
from app.models.list_member import ListMember
from app.models.recipe import Recipe
from app.models.saved_recipe import SavedRecipe
from app.models.shopping_list import ShoppingList


def get_accessible_list_query(db: Session, user_id: int):
    return (
        db.query(ShoppingList)
        .options(
            selectinload(ShoppingList.user),
            selectinload(ShoppingList.items),
            selectinload(ShoppingList.recipe_links),
            selectinload(ShoppingList.shared_memberships).selectinload(ListMember.user),
        )
        .filter(
            or_(
                ShoppingList.user_id == user_id,
                ShoppingList.shared_memberships.any(ListMember.user_id == user_id),
            )
        )
    )


def get_accessible_list(db: Session, user_id: int, list_id: int) -> ShoppingList:
    shopping_list = get_accessible_list_query(db, user_id).filter(ShoppingList.id == list_id).first()
    if shopping_list is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="List not found")
    return shopping_list


def get_editable_list(db: Session, user_id: int, list_id: int) -> ShoppingList:
    # Shared lists grant collaborators edit access to list content and items.
    return get_accessible_list(db, user_id, list_id)


def require_list_owner(db: Session, user_id: int, list_id: int) -> ShoppingList:
    shopping_list = get_accessible_list(db, user_id, list_id)
    if shopping_list.user_id != user_id:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Only the list owner can perform this action")
    return shopping_list


def require_list_member_manager(db: Session, user_id: int, list_id: int) -> ShoppingList:
    return require_list_owner(db, user_id, list_id)


def get_owned_list_query(db: Session, user_id: int):
    return get_accessible_list_query(db, user_id).filter(ShoppingList.user_id == user_id)


def get_accessible_item(db: Session, user_id: int, item_id: int) -> ListItem:
    item = (
        db.query(ListItem)
        .join(ShoppingList, ListItem.list_id == ShoppingList.id)
        .filter(
            ListItem.id == item_id,
            or_(
                ShoppingList.user_id == user_id,
                ShoppingList.shared_memberships.any(ListMember.user_id == user_id),
            ),
        )
        .first()
    )
    if item is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="List item not found")
    return item


def get_editable_item(db: Session, user_id: int, item_id: int) -> ListItem:
    return get_accessible_item(db, user_id, item_id)


def get_recipe_with_ingredients(db: Session, recipe_id: int) -> Recipe:
    recipe = (
        db.query(Recipe)
        .options(selectinload(Recipe.ingredients))
        .filter(Recipe.id == recipe_id)
        .first()
    )
    if recipe is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Recipe not found")
    return recipe


def find_list_item_by_name_and_unit(shopping_list: ShoppingList, name: str, unit: str | None) -> ListItem | None:
    normalized_name = normalize_item_name(name)
    return next(
        (
            item
            for item in shopping_list.items
            if normalize_item_name(item.name) == normalized_name and item.unit == unit
        ),
        None,
    )


def servings_multiplier(custom_servings: int | None, recipe_servings: int | None) -> float:
    if not custom_servings or custom_servings <= 0 or not recipe_servings or recipe_servings <= 0:
        return 1.0
    return custom_servings / recipe_servings


def scale_ingredient_quantity(quantity: float | None, multiplier: float) -> float | None:
    return round(quantity * multiplier, 2) if quantity is not None else None


def resolve_list_recipe_servings(requested_servings: int | None, recipe_servings: int | None) -> int | None:
    if requested_servings is not None:
        return requested_servings
    return recipe_servings if recipe_servings is not None and recipe_servings > 0 else None


def merge_recipe_ingredients_into_list(
    db: Session, shopping_list: ShoppingList, recipe: Recipe, servings: int | None
) -> None:
    multiplier = servings_multiplier(servings, recipe.servings)
    for ingredient in recipe.ingredients:
        existing = find_list_item_by_name_and_unit(shopping_list, ingredient.name, ingredient.unit)
        quantity = scale_ingredient_quantity(ingredient.quantity, multiplier)
        if existing is not None:
            if existing.quantity is not None and quantity is not None:
                existing.quantity += quantity
            db.add(existing)
            continue
        item = ListItem(
            list_id=shopping_list.id,
            name=ingredient.name,
            quantity=quantity,
            unit=ingredient.unit,
            checked=False,
        )
        shopping_list.items.append(item)
        db.add(item)


def subtract_recipe_ingredients_from_list(
    db: Session, shopping_list: ShoppingList, recipe: Recipe, servings: int | None
) -> None:
    multiplier = servings_multiplier(servings, recipe.servings)
    for ingredient in recipe.ingredients:
        existing = find_list_item_by_name_and_unit(shopping_list, ingredient.name, ingredient.unit)
        if existing is None:
            continue
        quantity = scale_ingredient_quantity(ingredient.quantity, multiplier)
        if existing.quantity is None and quantity is None:
            shopping_list.items.remove(existing)
            db.delete(existing)
        elif existing.quantity is not None and quantity is not None:
            existing.quantity -= quantity
            if existing.quantity <= 0:
                shopping_list.items.remove(existing)
                db.delete(existing)
            else:
                db.add(existing)


def upsert_saved_recipe(db: Session, user_id: int, recipe_id: int, servings: int | None) -> None:
    saved_recipe = db.query(SavedRecipe).filter(
        SavedRecipe.user_id == user_id, SavedRecipe.recipe_id == recipe_id
    ).first()
    if saved_recipe is None:
        db.add(SavedRecipe(user_id=user_id, recipe_id=recipe_id, servings=servings))
    else:
        saved_recipe.servings = servings
        db.add(saved_recipe)
