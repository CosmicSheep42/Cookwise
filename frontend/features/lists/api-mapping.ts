import type { ShopList } from "@/features/lists/types"
import type {
  BackendList,
  BackendListItem,
  BackendListUser,
  ListItem,
  ListMemberUser,
} from "@/features/lists/types"

function formatAmount(quantity: number | null, unit: string | null): string {
  if (quantity === null && !unit) return ""
  if (quantity === null) return unit ?? ""
  return unit ? `${quantity} ${unit}` : String(quantity)
}

export function parseAmount(value: string): { quantity?: number | null; unit?: string | null } {
  const rawValue = value.trim()
  if (!rawValue) return { quantity: null, unit: null }
  const match = rawValue.match(/^(\d+(?:[.,]\d+)?)(?:\s*(.*))?$/)
  if (!match) return { quantity: null, unit: rawValue }
  return {
    quantity: Number.parseFloat(match[1].replace(",", ".")),
    unit: match[2]?.trim() || null,
  }
}

export function mapBackendItem(item: BackendListItem): ListItem {
  return { id: String(item.id), text: item.name, amount: formatAmount(item.quantity, item.unit), checked: item.checked }
}

function mapBackendListUser(user: BackendListUser, avatars: Record<string, string>): ListMemberUser {
  return {
    id: String(user.id),
    username: user.username,
    authUserId: user.auth_user_id,
    avatar: avatars[user.auth_user_id] ?? user.avatar ?? null,
  }
}

export function mapBackendList(list: BackendList, avatars: Record<string, string> = {}): ShopList {
  return {
    id: String(list.id),
    name: list.name,
    color: list.color,
    itemCount: list.items.length,
    owner: mapBackendListUser(list.owner, avatars),
    collaborators: list.collaborators.map((user) => mapBackendListUser(user, avatars)),
    linkedRecipeIds: list.recipe_ids.map(String),
    listRecipes: list.list_recipes.map(({ recipe_id, servings }) => ({ recipeId: String(recipe_id), servings })),
    date: list.date ?? undefined,
  }
}

export function buildListState(lists: BackendList[], avatars: Record<string, string> = {}) {
  return {
    lists: lists.map((list) => mapBackendList(list, avatars)),
    listItems: Object.fromEntries(
      lists.map((list) => [String(list.id), list.items.map(mapBackendItem)])
    ) as Record<string, ListItem[]>,
  }
}
