// Skies (HDRI) of a project: any of them can light the 3D viewer. The choice is remembered per project, in this browser.
import { useQuery } from "@tanstack/react-query"
import { useState } from "react"

import { api, type AssetRow } from "@/core/api"

const KEY = (project: string) => `forge3d.viewer.sky.${project}`

export type ProjectSky = { options: AssetRow[]; slug: string; url?: string; choose: (slug: string) => void }

function saved(project: string): string {
  try {
    return localStorage.getItem(KEY(project)) ?? ""
  } catch {
    return ""
  }
}

export function useProjectSky(project?: string): ProjectSky {
  const [chosen, setChosen] = useState(() => (project ? saved(project) : ""))
  const skies = useQuery({
    queryKey: ["assets", project, "hdri"],
    queryFn: () => api.assets(project!, { kind: "hdri" }),
    enabled: Boolean(project),
    staleTime: 30_000,
  })
  const options = skies.data ?? []
  const current = options.find((s) => s.slug === chosen)
  return {
    options,
    slug: current?.slug ?? "",
    url: current?.primary_url ?? undefined,
    choose: (slug) => {
      setChosen(slug)
      if (!project) return
      try {
        localStorage.setItem(KEY(project), slug)
      } catch {
        /* storage unavailable: only for this session */
      }
    },
  }
}
