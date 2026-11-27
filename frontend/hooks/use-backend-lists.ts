"use client"

import { useAuth } from "@/features/auth/auth-context"
import { useCallback, useEffect, useState } from "react"
import { listsApi } from "@/features/lists/api"
import type { ListItemPayload, ListPayload, ShareListPayload } from "@/features/lists/api"
import { buildListState, mapBackendItem, mapBackendList, parseAmount } from "@/features/lists/api-mapping"
import type { ShopList } from "@/features/lists/types"
import type {
  BackendList,
  BackendListItem,
  ListItem,
} from "@/features/lists/types"

export function useBackendLists() {
  const { getToken, isLoaded: isAuthLoaded, isSignedIn } = useAuth()
  const [lists, setLists] = useState<ShopList[]>([])
  const [listItems, setListItems] = useState<Record<string, ListItem[]>>({})
  const [isLoadingLists, setIsLoadingLists] = useState(false)

  const loadLists = useCallback(async (tokenOverride?: string) => {
    const token = tokenOverride ?? await getToken()
    if (!token) {
      throw new Error("Missing local session token")
    }

    const response = await listsApi.getLists(token)

    const nextState = buildListState(response)
    setLists(nextState.lists)
    setListItems(nextState.listItems)
    return nextState.lists
  }, [getToken])

  useEffect(() => {
    if (!isAuthLoaded || !isSignedIn) {
      return
    }

    let isCancelled = false

    async function hydrateLists() {
      setIsLoadingLists(true)

      try {
        const token = await getToken()
        if (!token) {
          throw new Error("Missing local session token")
        }

        if (!isCancelled) {
          await loadLists(token)
        }
      } catch (error) {
        if (!isCancelled) {
          console.error("Failed to load lists", error)
        }
      } finally {
        if (!isCancelled) {
          setIsLoadingLists(false)
        }
      }
    }

    void hydrateLists()

    return () => {
      isCancelled = true
    }
  }, [getToken, isAuthLoaded, isSignedIn, loadLists])

  async function withToken<T>(callback: (token: string) => Promise<T>) {
    const token = await getToken()
    if (!token) {
      throw new Error("Missing local session token")
    }

    return callback(token)
  }

  async function syncListResponse(response: BackendList): Promise<ShopList> {
    const nextList = mapBackendList(response)
    setLists((prev) => {
      const exists = prev.some((list) => list.id === nextList.id)
      if (!exists) {
        return [nextList, ...prev]
      }
      return prev.map((list) => (list.id === nextList.id ? nextList : list))
    })
    setListItems((prev) => ({
      ...prev,
      [nextList.id]: response.items.map(mapBackendItem),
    }))
    return nextList
  }

  async function createList(payload: ListPayload): Promise<ShopList> {
    const response = await withToken((token) => listsApi.createList(token, payload))

    return await syncListResponse(response)
  }

  async function updateList(listId: string, payload: Partial<ListPayload>): Promise<ShopList> {
    const response = await withToken((token) => listsApi.updateList(token, listId, payload))

    return await syncListResponse(response)
  }

  async function shareList(listId: string, payload: ShareListPayload): Promise<ShopList> {
    const response = await withToken((token) => listsApi.shareList(token, listId, payload))

    return await syncListResponse(response)
  }

  async function removeListCollaborator(listId: string, memberUserId: string): Promise<ShopList> {
    const response = await withToken((token) => listsApi.removeListCollaborator(token, listId, memberUserId))

    return await syncListResponse(response)
  }

  async function deleteList(listId: string): Promise<void> {
    await withToken((token) => listsApi.deleteList(token, listId))

    setLists((prev) => prev.filter((list) => list.id !== listId))
    setListItems((prev) => {
      const { [listId]: _removed, ...rest } = prev
      return rest
    })
  }

  async function addItem(listId: string, payload: Required<Pick<ListItemPayload, "text">> & ListItemPayload): Promise<ListItem> {
    const parsedAmount = parseAmount(payload.amount ?? "")
    const response = await withToken((token) => listsApi.addItem(token, listId, {
      name: payload.text,
      quantity: parsedAmount.quantity ?? null,
      unit: parsedAmount.unit ?? null,
      checked: payload.checked ?? false,
    }))

    const nextItem = mapBackendItem(response)
    setListItems((prev) => ({
      ...prev,
      [listId]: [...(prev[listId] ?? []), nextItem],
    }))
    setLists((prev) =>
      prev.map((list) =>
        list.id === listId ? { ...list, itemCount: list.itemCount + 1 } : list
      )
    )
    return nextItem
  }

  async function updateItem(listId: string, itemId: string, payload: ListItemPayload): Promise<ListItem> {
    const nextPayload: Record<string, boolean | number | string | null> = {}
    if (payload.text !== undefined) {
      nextPayload.name = payload.text
    }
    if (payload.amount !== undefined) {
      const parsedAmount = parseAmount(payload.amount)
      nextPayload.quantity = parsedAmount.quantity ?? null
      nextPayload.unit = parsedAmount.unit ?? null
    }
    if (payload.checked !== undefined) {
      nextPayload.checked = payload.checked
    }

    const response = await withToken((token) => listsApi.updateItem(token, itemId, nextPayload))

    const nextItem = mapBackendItem(response)
    setListItems((prev) => ({
      ...prev,
      [listId]: (prev[listId] ?? []).map((item) => (item.id === itemId ? nextItem : item)),
    }))
    return nextItem
  }

  async function deleteItem(listId: string, itemId: string): Promise<void> {
    await withToken((token) => listsApi.deleteItem(token, itemId))

    setListItems((prev) => ({
      ...prev,
      [listId]: (prev[listId] ?? []).filter((item) => item.id !== itemId),
    }))
    setLists((prev) =>
      prev.map((list) =>
        list.id === listId ? { ...list, itemCount: Math.max(0, list.itemCount - 1) } : list
      )
    )
  }

  async function deleteItems(listId: string, itemIds: string[]): Promise<void> {
    await withToken((token) => listsApi.deleteItems(token, listId, itemIds))

    setListItems((prev) => ({
      ...prev,
      [listId]: (prev[listId] ?? []).filter((item) => !itemIds.includes(item.id)),
    }))
    setLists((prev) =>
      prev.map((list) =>
        list.id === listId
          ? { ...list, itemCount: Math.max(0, list.itemCount - itemIds.length) }
          : list
      )
    )
  }

  async function addRecipeToList(
    listId: string,
    recipeId: string,
    servings?: number | null
  ): Promise<void> {
    const response = await withToken((token) => listsApi.addRecipe(token, listId, recipeId, servings))

    await syncListResponse(response)
  }

  async function removeRecipeFromList(listId: string, recipeId: string): Promise<void> {
    const response = await withToken((token) => listsApi.removeRecipe(token, listId, recipeId))

    await syncListResponse(response)
  }

  return {
    lists,
    listItems,
    isLoadingLists,
    loadLists,
    syncListResponse,
    createList,
    updateList,
    shareList,
    removeListCollaborator,
    deleteList,
    addItem,
    updateItem,
    deleteItem,
    deleteItems,
    addRecipeToList,
    removeRecipeFromList,
  }
}
