"use client"

import type { ShopList } from "@/features/lists/types"

interface UseMainPageFiltersParams {
  lists: ShopList[]
  listSearchQuery: string
}

export function useMainPageFilters({
  lists,
  listSearchQuery,
}: UseMainPageFiltersParams) {
  const normalizedQuery = listSearchQuery.trim().toLowerCase()

  const filteredLists = lists.filter((list) =>
    list.name.toLowerCase().includes(normalizedQuery)
  )

  return {
    filteredLists,
  }
}
