"use client"

import { useEffect, useState } from "react"
import type { FormEvent } from "react"
import { useRouter } from "next/navigation"
import { Leaf } from "lucide-react"
import { loginFeatures } from "@/data/mock"
import { Button } from "@/components/ui/button"
import { Input } from "@/components/ui/input"
import { useAuth } from "@/features/auth/auth-context"

export default function LoginPage() {
  const { isLoaded, isSignedIn, signIn, signUp } = useAuth()
  const router = useRouter()
  const [isRegistering, setIsRegistering] = useState(false)
  const [username, setUsername] = useState("")
  const [password, setPassword] = useState("")
  const [error, setError] = useState<string | null>(null)
  const [isSubmitting, setIsSubmitting] = useState(false)

  useEffect(() => {
    if (isLoaded && isSignedIn) router.replace("/")
  }, [isLoaded, isSignedIn, router])

  async function handleSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    setError(null)
    setIsSubmitting(true)
    try {
      await (isRegistering ? signUp(username, password) : signIn(username, password))
      router.replace("/")
    } catch (submitError) {
      setError(submitError instanceof Error ? submitError.message : "Não foi possível autenticar.")
    } finally {
      setIsSubmitting(false)
    }
  }

  return (
    <div className="min-h-screen bg-background flex">
      <div className="hidden lg:flex lg:flex-1 flex-col justify-center px-12 bg-card border-r border-border">
        <div className="max-w-md">
          <div className="flex items-center gap-2 mb-8">
            <Leaf className="h-8 w-8 text-primary" />
            <span className="text-2xl font-semibold">Cookwise</span>
          </div>
          <h1 className="text-3xl font-bold mb-4 text-balance">
            Your kitchen companion for shopping and cooking
          </h1>
          <p className="text-muted-foreground mb-8">
            Organize your grocery lists and discover delicious recipes all in one place.
          </p>
          <div className="space-y-4">
            {loginFeatures.map((feature) => (
              <div key={feature.title} className="flex gap-4">
                <div className="flex-shrink-0 h-10 w-10 rounded-lg bg-primary/10 flex items-center justify-center">
                  <feature.icon className="h-5 w-5 text-primary" />
                </div>
                <div>
                  <h3 className="font-medium">{feature.title}</h3>
                  <p className="text-sm text-muted-foreground">{feature.description}</p>
                </div>
              </div>
            ))}
          </div>
        </div>
      </div>

      <div className="flex-1 flex flex-col items-center justify-center gap-6 p-8">
        <div className="flex items-center justify-center gap-2 lg:hidden">
          <Leaf className="h-6 w-6 text-primary" />
          <span className="text-xl font-semibold">Cookwise</span>
        </div>
        <div className="w-full max-w-sm space-y-5 rounded-xl border bg-card p-6 shadow-sm">
          <div>
            <h2 className="text-xl font-semibold">{isRegistering ? "Criar conta" : "Entrar"}</h2>
            <p className="mt-1 text-sm text-muted-foreground">
              {isRegistering ? "Crie um usuário para começar a usar o Cookwise." : "Entre com seu usuário e senha."}
            </p>
          </div>
          <form className="space-y-4" onSubmit={handleSubmit}>
            <label className="block space-y-2 text-sm font-medium">
              Usuário
              <Input
                autoComplete="username"
                minLength={5}
                maxLength={50}
                pattern="[A-Za-z0-9_-]+"
                required
                value={username}
                onChange={(event) => setUsername(event.target.value)}
              />
            </label>
            <label className="block space-y-2 text-sm font-medium">
              Senha
              <Input
                type="password"
                autoComplete={isRegistering ? "new-password" : "current-password"}
                minLength={8}
                maxLength={128}
                required
                value={password}
                onChange={(event) => setPassword(event.target.value)}
              />
            </label>
            {error && <p role="alert" className="text-sm text-destructive">{error}</p>}
            <Button type="submit" className="w-full" disabled={isSubmitting || !isLoaded}>
              {isSubmitting ? "Aguarde..." : isRegistering ? "Criar conta" : "Entrar"}
            </Button>
          </form>
          <button
            type="button"
            className="w-full text-sm text-primary underline-offset-4 hover:underline"
            onClick={() => { setError(null); setIsRegistering((current) => !current) }}
          >
            {isRegistering ? "Já tem uma conta? Entrar" : "Ainda não tem conta? Criar conta"}
          </button>
        </div>
      </div>
    </div>
  )
}
