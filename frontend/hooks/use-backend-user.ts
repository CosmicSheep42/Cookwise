"use client"

import { useMemo, useState } from "react"
import { useAuth, useUser } from "@/features/auth/auth-context"
import { apiRequest } from "@/lib/api"
import { buildAllergyPayload, buildProfileUser, type BackendUser } from "@/features/profile/types"
import type { DietaryOption } from "@/lib/dietary-options"

export function useBackendUser() {
  const { getToken, isLoaded: isAuthLoaded, isSignedIn, updateUser } = useAuth()
  const { user: authUser } = useUser()
  const [isSavingUser, setIsSavingUser] = useState(false)
  const [isSavingUsername, setIsSavingUsername] = useState(false)

  async function saveUserAllergies(allergies: DietaryOption[]) {
    setIsSavingUser(true)
    try {
      const token = await getToken()
      const nextUser = await apiRequest<BackendUser>("/api/auth/me/allergies", {
        method: "PUT",
        token,
        body: JSON.stringify(buildAllergyPayload(allergies)),
      })
      updateUser(nextUser)
    } finally {
      setIsSavingUser(false)
    }
  }

  async function saveUsername(username: string) {
    setIsSavingUsername(true)
    try {
      const token = await getToken()
      const nextUser = await apiRequest<BackendUser>("/api/auth/me/username", {
        method: "PUT",
        token,
        body: JSON.stringify({ username }),
      })
      updateUser(nextUser)
      return nextUser
    } finally {
      setIsSavingUsername(false)
    }
  }

  const profileUser = useMemo(
    () => buildProfileUser(isSignedIn ? authUser : null),
    [authUser, isSignedIn]
  )

  return {
    user: profileUser,
    isLoadingUser: isAuthLoaded && isSignedIn && !authUser,
    hasResolvedUser: isAuthLoaded && (!isSignedIn || Boolean(authUser)),
    isSavingUser,
    isSavingUsername,
    saveUserAllergies,
    saveUsername,
  }
}
