import {
  mapAllergyFieldsToOptions,
  mapDietaryOptionsToAllergyPayload,
  type AllergyField,
  type DietaryOption,
} from "@/lib/dietary-options"

export interface BackendUser {
  id: number
  auth_user_id: string
  username: string | null
  username_updated_at: string | null
  have_username: boolean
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
}

export interface ProfileUser {
  id: number | null
  authUserId: string
  username: string | null
  usernameUpdatedAt: string | null
  haveUsername: boolean
  name: string
  avatar?: string
  allergies: DietaryOption[]
}

export function buildProfileUser(backendUser?: BackendUser | null): ProfileUser {
  return {
    id: backendUser?.id ?? null,
    authUserId: backendUser?.auth_user_id ?? "",
    username: backendUser?.username ?? null,
    usernameUpdatedAt: backendUser?.username_updated_at ?? null,
    haveUsername: backendUser?.have_username ?? false,
    name: backendUser?.username ?? "User",
    allergies: backendUser
      ? mapAllergyFieldsToOptions({
          vegan: backendUser.vegan,
          vegetarian: backendUser.vegetarian,
          lactose_free: backendUser.lactose_free,
          egg_free: backendUser.egg_free,
          gluten_free: backendUser.gluten_free,
          nut_free: backendUser.nut_free,
          shellfish_free: backendUser.shellfish_free,
          soy_free: backendUser.soy_free,
          sesame_free: backendUser.sesame_free,
          sulfite_free: backendUser.sulfite_free,
        })
      : [],
  }
}

export function buildAllergyPayload(options: DietaryOption[]): Record<AllergyField, boolean> {
  return mapDietaryOptionsToAllergyPayload(options)
}
