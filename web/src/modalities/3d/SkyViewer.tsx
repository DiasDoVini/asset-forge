// An HDRI: the panorama all around, with a mirror, a matte and a rough metal ball showing the light it gives.
import { OrbitControls } from "@react-three/drei"
import { Canvas, useThree } from "@react-three/fiber"
import { useEffect, useState } from "react"

import { Slider } from "@/components/ui/slider"
import { tr } from "@/core/i18n"
import type { ViewerProps } from "@/core/registry"

import { SkyEnvironment } from "./environment"

const BALLS = [
  { x: -2.3, metalness: 1, roughness: 0.03, color: "#ffffff" },
  { x: 0, metalness: 0, roughness: 0.9, color: "#b9b4ab" },
  { x: 2.3, metalness: 1, roughness: 0.4, color: "#e0b060" },
]

function Exposure({ value }: { value: number }) {
  const gl = useThree((s) => s.gl)
  useEffect(() => {
    gl.toneMappingExposure = value
  }, [gl, value])
  return null
}

export function SkyViewer({ url }: ViewerProps) {
  const [exposure, setExposure] = useState(1)
  const [error, setError] = useState<{ url: string; text: string } | null>(null)
  if (error?.url === url)
    return <div className="flex h-full items-center justify-center p-6 text-sm text-destructive">{tr('Could not open the sky: {error}', { error: error.text })}</div>
  return (
    <div className="relative h-full min-h-[320px] w-full overflow-hidden rounded-lg bg-muted/40">
      <Canvas dpr={[1, 2]} camera={{ position: [0, 0.4, 7], fov: 60 }}>
        <SkyEnvironment url={url} background onError={(e) => setError({ url, text: e instanceof Error ? e.message : String(e) })} />
        <Exposure value={exposure} />
        {BALLS.map((b) => (
          <mesh key={b.x} position={[b.x, 0, 0]}>
            <sphereGeometry args={[1, 64, 48]} />
            <meshStandardMaterial color={b.color} metalness={b.metalness} roughness={b.roughness} />
          </mesh>
        ))}
        <OrbitControls enablePan={false} minDistance={3} maxDistance={14} />
      </Canvas>
      <div className="absolute right-2 bottom-2 w-44 space-y-1.5 rounded-md bg-background/85 px-3 py-2 text-xs backdrop-blur">
        <div className="flex justify-between"><span>{tr('Exposure')}</span><span className="font-mono text-muted-foreground">{exposure.toFixed(2)}</span></div>
        <Slider min={10} max={300} value={[Math.round(exposure * 100)]} onValueChange={(v) => setExposure((Array.isArray(v) ? v[0] : (v as number)) / 100)} />
      </div>
    </div>
  )
}
