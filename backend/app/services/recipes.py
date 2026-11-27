from typing import Literal

from fastapi import HTTPException, status
from sqlalchemy import case, func
from sqlalchemy.orm import Session, selectinload

from app.models.favorite_recipe import FavoriteRecipe
from app.models.recipe import Recipe
from app.models.recipe_holiday import RecipeHoliday
from app.models.recipe_rating import RecipeRating
from app.models.recipe_tag import RecipeTag
from app.models.saved_recipe import SavedRecipe
from app.models.user import User
from app.schemas.recipe import (
    HolidayResponse,
    RecipeIngredient as RecipeIngredientSchema,
    RecipeResponse,
    TagResponse,
    TimeFilter,
)

DietaryFilterName = Literal[
    "vegan",
    "vegetarian",
    "lactose_free",
    "egg_free",
    "gluten_free",
    "nut_free",
    "shellfish_free",
    "soy_free",
    "sesame_free",
    "sulfite_free",
]
DIETARY_FILTER_FIELDS: tuple[DietaryFilterName, ...] = (
    "vegan",
    "vegetarian",
    "lactose_free",
    "egg_free",
    "gluten_free",
    "nut_free",
    "shellfish_free",
    "soy_free",
    "sesame_free",
    "sulfite_free",
)


def normalize_slug_filters(values: list[str] | None) -> list[str]:
    return sorted({value.strip() for value in values or [] if value.strip()})


def get_recipe_or_404(db: Session, recipe_id: int) -> Recipe:
    recipe = (
        db.query(Recipe)
        .options(
            selectinload(Recipe.tag_links).selectinload(RecipeTag.tag),
            selectinload(Recipe.holiday_links).selectinload(RecipeHoliday.holiday),
            selectinload(Recipe.ingredients),
        )
        .filter(Recipe.id == recipe_id)
        .first()
    )
    if recipe is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Recipe not found")
    return recipe


def apply_time_filter(query, time_filter: TimeFilter):
    if time_filter == "under_15m":
        return query.filter(Recipe.prep_time_minutes < 15)
    if time_filter == "under_30m":
        return query.filter(Recipe.prep_time_minutes < 30)
    if time_filter == "under_60m":
        return query.filter(Recipe.prep_time_minutes < 60)
    return query.filter(Recipe.prep_time_minutes >= 60)


def build_recipe_query(db: Session, current_user: User):
    ratings = (
        db.query(
            RecipeRating.recipe_id.label("recipe_id"),
            func.avg(RecipeRating.rating).label("average_rating"),
            func.count(RecipeRating.user_id).label("ratings_count"),
        )
        .group_by(RecipeRating.recipe_id)
        .subquery()
    )
    user_ratings = (
        db.query(RecipeRating.recipe_id.label("recipe_id"), RecipeRating.rating.label("user_rating"))
        .filter(RecipeRating.user_id == current_user.id)
        .subquery()
    )
    favorites = (
        db.query(FavoriteRecipe.recipe_id.label("recipe_id"))
        .filter(FavoriteRecipe.user_id == current_user.id)
        .subquery()
    )
    saved = (
        db.query(
            SavedRecipe.recipe_id.label("recipe_id"),
            SavedRecipe.servings.label("saved_servings"),
            SavedRecipe.notes.label("saved_notes"),
        )
        .filter(SavedRecipe.user_id == current_user.id)
        .subquery()
    )
    return (
        db.query(
            Recipe,
            ratings.c.average_rating,
            func.coalesce(ratings.c.ratings_count, 0).label("ratings_count"),
            user_ratings.c.user_rating,
            case((favorites.c.recipe_id.is_not(None), True), else_=False).label("is_favorite"),
            case((saved.c.recipe_id.is_not(None), True), else_=False).label("is_saved"),
            saved.c.saved_servings,
            saved.c.saved_notes,
        )
        .options(
            selectinload(Recipe.tag_links).selectinload(RecipeTag.tag),
            selectinload(Recipe.holiday_links).selectinload(RecipeHoliday.holiday),
            selectinload(Recipe.ingredients),
        )
        .outerjoin(ratings, ratings.c.recipe_id == Recipe.id)
        .outerjoin(user_ratings, user_ratings.c.recipe_id == Recipe.id)
        .outerjoin(favorites, favorites.c.recipe_id == Recipe.id)
        .outerjoin(saved, saved.c.recipe_id == Recipe.id)
    )


def serialize_recipe(
    recipe: Recipe,
    average_rating: float | None,
    ratings_count: int,
    user_rating: int | None,
    is_favorite: bool,
    is_saved: bool,
    saved_servings: int | None,
    saved_notes: str | None,
) -> RecipeResponse:
    return RecipeResponse(
        id=recipe.id,
        name=recipe.name,
        description=recipe.description,
        image=recipe.image,
        prep_time_minutes=recipe.prep_time_minutes,
        servings=recipe.servings,
        ingredients=[RecipeIngredientSchema.model_validate(item) for item in recipe.ingredients],
        instructions=recipe.instructions,
        vegan=recipe.vegan,
        vegetarian=recipe.vegetarian,
        lactose_free=recipe.lactose_free,
        egg_free=recipe.egg_free,
        gluten_free=recipe.gluten_free,
        nut_free=recipe.nut_free,
        shellfish_free=recipe.shellfish_free,
        soy_free=recipe.soy_free,
        sesame_free=recipe.sesame_free,
        sulfite_free=recipe.sulfite_free,
        tags=[TagResponse.model_validate(link.tag) for link in recipe.tag_links if link.tag is not None],
        holidays=[
            HolidayResponse.model_validate(link.holiday)
            for link in recipe.holiday_links
            if link.holiday is not None
        ],
        average_rating=float(average_rating) if average_rating is not None else None,
        ratings_count=ratings_count,
        user_rating=user_rating,
        is_favorite=is_favorite,
        is_saved=is_saved,
        saved_servings=saved_servings,
        saved_notes=saved_notes,
    )
