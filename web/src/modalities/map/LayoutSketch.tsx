// Schematic top view of a map layout, for the cards of the New map page: drawn here, not a render of the map.
import type { ReactNode } from 'react'

const land = 'fill-mod/18'
const line = 'fill-none stroke-foreground/45'
const water = 'fill-none stroke-sky-400/70'
const wall = 'fill-foreground/25'

const Base = ({ x, y, b }: { x: number; y: number; b?: boolean }) => <circle cx={x} cy={y} r="6" className={b ? 'fill-red-400/90' : 'fill-sky-400/90'} />
const Dots = ({ at, r = 2.5, className = 'fill-mod' }: { at: [number, number][]; r?: number; className?: string }) => <>{at.map(([x, y]) => <circle key={`${x},${y}`} cx={x} cy={y} r={r} className={className} />)}</>
const Trees = ({ at }: { at: [number, number][] }) => <Dots at={at} r={3.5} className="fill-emerald-500/50" />
const Ground = () => <rect x="8" y="6" width="144" height="78" rx="6" className={land} />

const SKETCHES: Record<string, ReactNode> = {
  blank: <><Ground /><path d="M44 6v78M80 6v78M116 6v78M8 32h144M8 58h144" className="fill-none stroke-foreground/12" /></>,
  island: <><rect width="160" height="90" className="fill-sky-400/12" /><path d="M36 48c-4-20 20-34 46-32s46 12 42 34-26 26-50 26-34-8-38-28z" className={land} /><ellipse cx="80" cy="46" rx="26" ry="16" strokeWidth="3" className={line} /><Trees at={[[74, 42], [84, 50], [88, 41]]} /></>,
  highlands: <><Ground /><path d="M20 72 46 26l16 26 20-34 24 40 12-16 22 30z" className={wall} /><path d="m82 18-7 12 7-3 6 4z M46 26l-5 9 5-2 5 3z" className="fill-foreground/70" /><path d="M14 80c30-10 40 2 66-6s36-4 66-2" strokeWidth="3" className={line} /></>,
  river_valley: <><Ground /><path d="M36 6c10 24 40 24 46 42s20 22 42 36" strokeWidth="8" className={water} /><path d="M8 62c40-6 70-36 144-34" strokeWidth="3" className={line} /><Dots at={[[108, 24], [118, 20], [116, 34]]} /><Trees at={[[26, 40], [34, 50], [130, 60]]} /></>,
  town: <><Ground /><path d="M8 45h144M80 6v78" strokeWidth="4" className={line} /><path d="M20 14h20v20H20zM48 14h18v20H48zM94 14h20v20H94zM122 14h20v20h-20zM20 56h20v20H20zM48 56h18v20H48zM94 56h20v20H94zM122 56h20v20h-20z" className={wall} /><circle cx="80" cy="45" r="9" className="fill-mod/80" /></>,
  arena: <><circle cx="80" cy="45" r="36" strokeWidth="4" className="fill-mod/18 stroke-foreground/45" /><path d="M66 34h8v8h-8zM86 48h8v8h-8z" className={wall} /><Dots at={[[80, 17], [80, 73], [52, 45], [108, 45]]} r={4} /></>,
  moba: <><Ground /><path d="M24 16 138 76" strokeWidth="7" className={water} /><path d="M24 74V14h112M24 74h112V14M24 74 136 14" strokeWidth="3" className={line} /><Trees at={[[52, 34], [68, 24], [94, 64], [112, 54]]} /><Base x={24} y={74} /><Base x={136} y={14} b /></>,
  moba_vr: <><Ground /><path d="M24 45c20-34 92-34 112 0M24 45c20 34 92 34 112 0" strokeWidth="3" className={line} /><ellipse cx="80" cy="45" rx="16" ry="9" className="fill-mod/60" /><Dots at={[[58, 45], [102, 45]]} r={4} /><Base x={24} y={45} /><Base x={136} y={45} b /></>,
  battle_royale: <><rect width="160" height="90" className="fill-sky-400/12" /><path d="M22 40c4-26 40-30 66-30s52 10 50 36-30 36-62 34-58-14-54-40z" className={land} /><path d="M46 32 84 52l34-22M84 52l-14 20" strokeWidth="2" className={line} /><Dots at={[[46, 32], [118, 30], [70, 72], [84, 52], [112, 62]]} r={3.5} /><circle cx="84" cy="46" r="24" strokeDasharray="4 3" strokeWidth="1.5" className="fill-none stroke-mod" /></>,
  shooter: <><Ground /><path d="M30 20h26v18H30zM30 52h26v18H30zM74 30h22v30H74zM110 20h18v14h-18zM110 56h18v14h-18z" className={wall} /><Dots at={[[136, 27], [136, 63]]} r={5} /><Base x={18} y={45} /></>,
  capture: <><Ground /><path d="M24 45h112M24 45c24-36 88-36 112 0M24 45c24 36 88 36 112 0" strokeWidth="3" className={line} /><path d="M78 36v18M78 36l10 4-10 4" strokeWidth="2" className="fill-mod stroke-mod" /><Base x={24} y={45} /><Base x={136} y={45} b /></>,
  racing: <><Ground /><path d="M36 66c-20-10-14-46 12-46 20 0 18 22 36 22s18-24 38-20 24 40-2 46-60 6-84-2z" strokeWidth="8" strokeLinejoin="round" className={line} /><path d="M70 64v12" strokeWidth="3" className="stroke-mod" /></>,
  tower_defense: <><Ground /><path d="M8 24h50v42h44V32h34" strokeWidth="6" className={line} /><Dots at={[[42, 40], [74, 50], [86, 50], [118, 48]]} r={4} /><Base x={138} y={32} /></>,
  dungeon: <><path d="M40 28h70M58 28v36h56" strokeWidth="5" className={line} /><path d="M20 14h34v28H20zM74 16h22v22H74zM108 12h32v26h-32zM44 54h28v24H44zM102 50h40v30h-40z" className={wall} /><Dots at={[[122, 65]]} r={6} className="fill-red-400/80" /></>,
  open_world: <><Ground /><path d="M58 38 78 12l20 26z" className={wall} /><path d="M78 36c-4 14 16 16 12 28s24 10 26 20" strokeWidth="5" className={water} /><Trees at={[[24, 24], [34, 32], [24, 40], [128, 28], [138, 38]]} /><Dots at={[[40, 66], [128, 62], [62, 56]]} r={3.5} /></>,
  vr_arena: <><circle cx="80" cy="45" r="34" strokeWidth="3" className="fill-mod/18 stroke-foreground/45" /><circle cx="80" cy="45" r="9" className="fill-mod/70" /><path d="M56 32h10v5H56zM94 32h10v5H94zM56 54h10v5H56zM94 54h10v5H94z" className={wall} /></>,
  vr_waves: <><Ground /><path d="M80 70 26 16M80 70V12M80 70l54-54" strokeWidth="3" strokeDasharray="5 4" className={line} /><Dots at={[[26, 16], [80, 12], [134, 16]]} r={4.5} className="fill-red-400/80" /><circle cx="80" cy="70" r="9" className="fill-sky-400/80" /></>,
  vr_climb: <><path d="M34 84 56 50h12l14-26h12l14 60z" className={wall} /><path d="M46 78l18-24 8-4 16-28" strokeWidth="2.5" strokeDasharray="4 3" className="fill-none stroke-mod" /><path d="M112 34h22l-6 8h-10zM22 38h18l-5 7h-8z" className="fill-mod/50" /><Dots at={[[64, 54], [88, 22]]} r={4} /></>,
  vr_hub: <><circle cx="80" cy="45" r="30" className={land} /><circle cx="80" cy="45" r="8" className="fill-sky-400/60" /><path d="M66 12h28v8H66z" className={wall} /><Dots at={[[42, 32], [40, 58], [118, 32], [120, 58], [80, 80]]} r={5} /></>,
}

export function LayoutSketch({ id }: { id: string }) {
  return (
    <svg viewBox="0 0 160 90" aria-hidden className="aspect-video w-full bg-background/60" strokeLinecap="round">
      {SKETCHES[id] ?? SKETCHES.blank}
    </svg>
  )
}
