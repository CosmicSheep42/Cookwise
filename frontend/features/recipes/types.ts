"use client"

import type { DietaryOption } from "@/lib/dietary-options"

export interface RecipeIngredient {
  name: string
  quantity: number | null
  unit: string | null
  amount: string
}

export interface BackendRecipeIngredient {
  name: string
  quantity: number | null
  unit: string | null
}

export type RecipeTagCategory =
  | "meal_type"
  | "cuisine"
  | "occasion"
  | "weather"
  | "difficulty"
  | "cooking_method"
  | "main_protein"

export interface RecipeTag {
  id: number
  name: string
  slug: string
  category: RecipeTagCategory
}

export interface RecipeHoliday {
  id: number
  name: string
  slug: string
}

export interface BackendRecipe {
  id: number
  name: string
  description: string
  image: string
  prep_time_minutes: number
  servings: number | null
  ingredients: BackendRecipeIngredient[]
  instructions: string[]
  vegan: boolean
  vegetarian: boolean
  lactose_free: boolean
  egg_free: boolean
  gluten_free: boolean
  nut_free: boolean
  shellfish_free: boolean
  soy_free: boolean
  sesame_free: boolean
  sulfite_free: boolean
  tags: RecipeTag[]
  holidays: RecipeHoliday[]
  average_rating: number | null
  ratings_count: number
  user_rating: number | null
  is_favorite: boolean
  is_saved: boolean
  saved_servings: number | null
  saved_notes: string | null
}

export interface Recipe {
  id: string
  name: string
  description: string
  image: string
  prep_time_minutes: number
  servings: number | null
  ingredients: RecipeIngredient[]
  instructions: string[]
  vegan: boolean
  vegetarian: boolean
  lactose_free: boolean
  egg_free: boolean
  gluten_free: boolean
  nut_free: boolean
  shellfish_free: boolean
  soy_free: boolean
  sesame_free: boolean
  sulfite_free: boolean
  tags: RecipeTag[]
  holidays: RecipeHoliday[]
  dietaryOptions: DietaryOption[]
  average_rating: number | null
  ratings_count: number
  user_rating: number | null
  is_favorite: boolean
  is_saved: boolean
  saved_servings: number | null
  saved_notes: string | null
}

export interface BackendTagGroups {
  meal_type: RecipeTag[]
  cuisine: RecipeTag[]
  occasion: RecipeTag[]
  weather: RecipeTag[]
  difficulty: RecipeTag[]
  cooking_method: RecipeTag[]
  main_protein: RecipeTag[]
  holidays: RecipeHoliday[]
}

export interface RecipeRatingSummary {
  success: boolean
  recipe_id: number
  average_rating: number | null
  ratings_count: number
  user_rating: number | null
}

export interface FavoriteRecipeResponse {
  success: boolean
  recipe_id: number
  is_favorite: boolean
}

export interface SavedRecipeResponse {
  success: boolean
  recipe_id: number
  servings: number | null
  notes: string | null
}

export type RecipeServingsContext =
  | { type: "saved" }
  | { type: "list"; listId: string }
  | { type: "meal-planner"; entryId: string }

export type TimeFilter = "under_15m" | "under_30m" | "under_60m" | "above_60m"

export interface ActiveRecipeFilters {
  dietary: DietaryOption[]
  tags: string[]
  holidays: string[]
  timeFilter: TimeFilter | null
}

export interface RecipeFilters {
  search: string
  dietary: DietaryOption[]
  tags: string[]
  holidays: string[]
  timeFilter: TimeFilter | null
}

export function getRecipeDietaryOptions(recipe: Omit<Recipe, "dietaryOptions"> | BackendRecipe): DietaryOption[] {
  const options: DietaryOption[] = []

  if (recipe.vegan) options.push("vegan")
  if (!recipe.vegan && recipe.vegetarian) options.push("vegetarian")
  if (recipe.lactose_free) options.push("lactose-free")
  if (recipe.egg_free) options.push("egg-free")
  if (recipe.gluten_free) options.push("gluten-free")
  if (recipe.nut_free) options.push("nut-free")
  if (recipe.shellfish_free) options.push("shellfish-free")
  if (recipe.soy_free) options.push("soy-free")
  if (recipe.sesame_free) options.push("sesame-free")
  if (recipe.sulfite_free) options.push("sulfite-free")

  return options
}

function formatAmount(quantity: number | null, unit: string | null) {
  if (quantity === null && !unit) {
    return ""
  }

  const quantityText =
    quantity === null
      ? ""
      : Number.isInteger(quantity)
        ? String(quantity)
        : String(quantity)

  if (!quantityText) {
    return unit ?? ""
  }

  return unit ? `${quantityText} ${unit}` : quantityText
}

export function mapBackendRecipe(recipe: BackendRecipe): Recipe {
  return {
    ...recipe,
    id: String(recipe.id),
    ingredients: recipe.ingredients.map((ingredient) => ({
      name: ingredient.name,
      quantity: ingredient.quantity,
      unit: ingredient.unit,
      amount: formatAmount(ingredient.quantity, ingredient.unit),
    })),
    dietaryOptions: getRecipeDietaryOptions(recipe),
  }
}

export function scaleIngredientAmount(
  quantity: number | null,
  unit: string | null,
  multiplier: number
) {
  if (quantity === null) {
    return formatAmount(quantity, unit)
  }

  return formatAmount(Number((quantity * multiplier).toFixed(2)), unit)
}

export function scaleRecipeIngredients(recipe: Recipe, servings: number | null) {
  const baseServings = recipe.servings
  const multiplier =
    servings && servings > 0 && baseServings && baseServings > 0
      ? servings / baseServings
      : 1

  return recipe.ingredients.map((ingredient) => ({
    ...ingredient,
    amount: scaleIngredientAmount(ingredient.quantity, ingredient.unit, multiplier),
  }))
}

export function withRecipeServingsOverride(
  recipe: Recipe,
  servings: number | null | undefined
): Recipe {
  if (servings === undefined || servings === recipe.servings) {
    return recipe
  }

  return {
    ...recipe,
    servings,
    saved_servings: recipe.is_saved ? servings : recipe.saved_servings,
  }
}

export function formatPrepTime(prepTimeMinutes: number) {
  if (prepTimeMinutes < 60) {
    return `${prepTimeMinutes} min`
  }

  const hours = Math.floor(prepTimeMinutes / 60)
  const minutes = prepTimeMinutes % 60
  if (minutes === 0) {
    return `${hours}h`
  }

  return `${hours}h ${minutes}m`
}
