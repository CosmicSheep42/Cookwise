"use client"

import { useEffect, useRef } from "react"
import type { PointerEvent } from "react"

export function useListTabDrag(draggedRecipeId: string | null) {
  const autoScrollDirectionRef = useRef<1 | -1 | 0>(0)
  const autoScrollFrameRef = useRef<number | null>(null)
  const savedTabsScrollRef = useRef<HTMLDivElement | null>(null)
  const savedTabsDragStateRef = useRef<{
    pointerId: number
    startX: number
    startScrollLeft: number
  } | null>(null)

  useEffect(() => {
    if (!draggedRecipeId) return
    const edgeThreshold = 96
    const scrollStep = 10

    function tick() {
      if (autoScrollDirectionRef.current === 0) {
        autoScrollFrameRef.current = null
        return
      }
      window.scrollBy({ top: scrollStep * autoScrollDirectionRef.current, behavior: "auto" })
      autoScrollFrameRef.current = window.requestAnimationFrame(tick)
    }

    function stopAutoScroll() {
      autoScrollDirectionRef.current = 0
      if (autoScrollFrameRef.current !== null) cancelAnimationFrame(autoScrollFrameRef.current)
      autoScrollFrameRef.current = null
    }

    function handleDragOver(event: globalThis.DragEvent) {
      const y = event.clientY
      autoScrollDirectionRef.current = y <= edgeThreshold ? -1 : y >= window.innerHeight - edgeThreshold ? 1 : 0
      if (autoScrollDirectionRef.current && autoScrollFrameRef.current === null) {
        autoScrollFrameRef.current = window.requestAnimationFrame(tick)
      }
    }

    window.addEventListener("dragover", handleDragOver)
    window.addEventListener("drop", stopAutoScroll)
    window.addEventListener("dragend", stopAutoScroll)
    return () => {
      window.removeEventListener("dragover", handleDragOver)
      window.removeEventListener("drop", stopAutoScroll)
      window.removeEventListener("dragend", stopAutoScroll)
      stopAutoScroll()
    }
  }, [draggedRecipeId])

  function handleSavedTabsPointerDown(event: PointerEvent<HTMLDivElement>) {
    if (event.pointerType !== "mouse" || !savedTabsScrollRef.current) return
    const container = savedTabsScrollRef.current
    savedTabsDragStateRef.current = { pointerId: event.pointerId, startX: event.clientX, startScrollLeft: container.scrollLeft }
    container.setPointerCapture(event.pointerId)
  }

  function handleSavedTabsPointerMove(event: PointerEvent<HTMLDivElement>) {
    const container = savedTabsScrollRef.current
    const drag = savedTabsDragStateRef.current
    if (container && drag?.pointerId === event.pointerId) {
      container.scrollLeft = drag.startScrollLeft - (event.clientX - drag.startX)
    }
  }

  function handleSavedTabsPointerEnd(event: PointerEvent<HTMLDivElement>) {
    const container = savedTabsScrollRef.current
    const drag = savedTabsDragStateRef.current
    if (!container || drag?.pointerId !== event.pointerId) return
    savedTabsDragStateRef.current = null
    container.releasePointerCapture(event.pointerId)
  }

  return { savedTabsScrollRef, handleSavedTabsPointerDown, handleSavedTabsPointerMove, handleSavedTabsPointerEnd }
}
