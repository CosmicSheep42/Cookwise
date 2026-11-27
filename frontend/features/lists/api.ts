import { apiRequest } from "@/lib/api"
import type { BackendList, BackendListItem } from "@/features/lists/types"

export interface ListPayload {
  name: string
  color: string
  date?: string | null
}

export interface ShareListPayload {
  friend_user_id?: number | null
  friend_user_ids?: number[]
  group_ids?: number[]
}

export interface ListItemPayload {
  text?: string
  amount?: string
  checked?: boolean
}

export const listsApi = {
  getLists: (token: string) => apiRequest<BackendList[]>("/api/lists", { method: "GET", token }),
  createList: (token: string, payload: ListPayload) => apiRequest<BackendList>("/api/lists", {
    method: "POST", token, body: JSON.stringify(payload),
  }),
  updateList: (token: string, listId: string, payload: Partial<ListPayload>) => apiRequest<BackendList>(
    `/api/lists/${listId}`, { method: "PATCH", token, body: JSON.stringify(payload) },
  ),
  shareList: (token: string, listId: string, payload: ShareListPayload) => apiRequest<BackendList>(
    `/api/lists/${listId}/share`, { method: "POST", token, body: JSON.stringify(payload) },
  ),
  removeListCollaborator: (token: string, listId: string, memberUserId: string) => apiRequest<BackendList>(
    `/api/lists/${listId}/members/${memberUserId}`, { method: "DELETE", token },
  ),
  deleteList: (token: string, listId: string) => apiRequest<{ success: boolean }>(
    `/api/lists/${listId}`, { method: "DELETE", token },
  ),
  addItem: (token: string, listId: string, payload: Record<string, unknown>) => apiRequest<BackendListItem>(
    `/api/lists/${listId}/items`, { method: "POST", token, body: JSON.stringify(payload) },
  ),
  updateItem: (token: string, itemId: string, payload: Record<string, unknown>) => apiRequest<BackendListItem>(
    `/api/lists/items/${itemId}`, { method: "PATCH", token, body: JSON.stringify(payload) },
  ),
  deleteItem: (token: string, itemId: string) => apiRequest<{ success: boolean }>(
    `/api/lists/items/${itemId}`, { method: "DELETE", token },
  ),
  deleteItems: (token: string, listId: string, itemIds: string[]) => apiRequest<{ success: boolean }>(
    `/api/lists/${listId}/items/bulk-delete`, {
      method: "POST", token, body: JSON.stringify({ item_ids: itemIds.map(Number) }),
    },
  ),
  addRecipe: (token: string, listId: string, recipeId: string, servings?: number | null) => apiRequest<BackendList>(
    `/api/lists/${listId}/recipes/${recipeId}`, {
      method: "POST", token, body: JSON.stringify({ servings: servings ?? null }),
    },
  ),
  removeRecipe: (token: string, listId: string, recipeId: string) => apiRequest<BackendList>(
    `/api/lists/${listId}/recipes/${recipeId}`, { method: "DELETE", token },
  ),
}
