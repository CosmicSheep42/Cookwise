"use client"

import { createContext, useCallback, useContext, useEffect, useRef, useState } from "react"
import { useRouter } from "next/navigation"
import { apiRequest } from "@/lib/api"
import type { BackendUser } from "@/features/profile/types"

const STORAGE_KEY = "cookwise-auth-token"

interface AccountResponse {
  access_token: string
  user: BackendUser
}

interface AuthContextValue {
  isLoaded: boolean
  isSignedIn: boolean
  user: BackendUser | null
  updateUser: (user: BackendUser) => void
  getToken: () => Promise<string | null>
  signIn: (username: string, password: string) => Promise<void>
  signUp: (username: string, password: string) => Promise<void>
  signOut: (options?: { redirectUrl?: string }) => Promise<void>
}

const AuthContext = createContext<AuthContextValue | null>(null)

export function AuthProvider({ children }: { children: React.ReactNode }) {
  const router = useRouter()
  const [token, setToken] = useState<string | null>(() =>
    typeof window === "undefined" ? null : window.sessionStorage.getItem(STORAGE_KEY)
  )
  const [user, setUser] = useState<BackendUser | null>(null)
  const [isLoaded, setIsLoaded] = useState(false)
  const didRestoreSession = useRef(false)

  useEffect(() => {
    if (didRestoreSession.current) return
    didRestoreSession.current = true
    if (!token) {
      queueMicrotask(() => setIsLoaded(true))
      return
    }

    void apiRequest<BackendUser>("/api/auth/me", { token })
      .then(setUser)
      .catch(() => {
        window.sessionStorage.removeItem(STORAGE_KEY)
        setToken(null)
      })
      .finally(() => setIsLoaded(true))
  }, [token])

  const saveSession = useCallback(async (path: "/api/auth/login" | "/api/auth/register", username: string, password: string) => {
    const session = await apiRequest<AccountResponse>(path, {
      method: "POST",
      body: JSON.stringify({ username, password }),
    })
    window.sessionStorage.setItem(STORAGE_KEY, session.access_token)
    setToken(session.access_token)
    setUser(session.user)
  }, [])

  const signIn = useCallback((username: string, password: string) =>
    saveSession("/api/auth/login", username, password), [saveSession])

  const signUp = useCallback((username: string, password: string) =>
    saveSession("/api/auth/register", username, password), [saveSession])

  const signOut = useCallback(async (options?: { redirectUrl?: string }) => {
    try {
      if (token) await apiRequest<void>("/api/auth/logout", { method: "POST", token })
    } finally {
      window.sessionStorage.removeItem(STORAGE_KEY)
      setToken(null)
      setUser(null)
      router.replace(options?.redirectUrl ?? "/login")
    }
  }, [router, token])

  const getToken = useCallback(async () => token, [token])

  return (
    <AuthContext.Provider value={{ isLoaded, isSignedIn: Boolean(user), user, updateUser: setUser, getToken, signIn, signUp, signOut }}>
      {children}
    </AuthContext.Provider>
  )
}

export function useAuth() {
  const auth = useContext(AuthContext)
  if (!auth) throw new Error("useAuth must be used inside AuthProvider")
  return auth
}

export function useUser() {
  const { isLoaded, user } = useAuth()
  return { isLoaded, user }
}
