import { useEffect, useRef, useState } from 'react'
import { AudioLines, PackageOpen, Pause, Play, Shuffle } from 'lucide-react'
import { registerModality, type PanelProps, type ThumbnailProps } from '@/core/registry'
import { ExportDialog } from '@/core/components/ExportDialog'
import { useJobNav } from '@/core/useJobNav'
import { Button } from '@/components/ui/button'
import { AudioViewer, audioContext, decode } from './AudioViewer'
import { tr } from '@/core/i18n'

type Stats = { duration: number; sample_rate: number; channels: number; peak_db: number; rms_db: number; lufs: number; clipped: number }

function AudioInfoPanel({ asset, project }: PanelProps) {
  const st = asset.extra?.audio as Stats | undefined
  const spec = asset.files.find((f) => f.path === 'spectrogram.png')
  const { submit, busy } = useJobNav(project, tr('Generating variations…'))
  const ex = asset.extra ?? {}
  const rows: [string, unknown][] = [
    [tr('Type'), ex.sound_type ?? asset.kind],
    ['BPM', ex.bpm],
    [tr('Key'), ex.key],
    ['Loop', ex.loop ? tr('yes') : null],
    ['Preset', ex.preset],
    [tr('Model'), ex.model],
  ]
  return (
    <div className="space-y-3 text-xs">
      {st ? (
        <div className="grid grid-cols-2 gap-x-3 gap-y-1">
          <span className="text-muted-foreground">{tr('Duration')}</span><span>{st.duration.toFixed(2)} s</span>
          <span className="text-muted-foreground">{tr('Loudness')}</span><span>{tr('{lufs} LUFS', { lufs: st.lufs })}</span>
          <span className="text-muted-foreground">{tr('Peak')}</span><span className={st.peak_db > -0.1 ? 'text-amber-400' : ''}>{st.peak_db} dBFS</span>
          <span className="text-muted-foreground">{tr('Format')}</span><span>{tr('{sample_rate} Hz · {channels}', { sample_rate: st.sample_rate, channels: st.channels === 1 ? 'mono' : tr('stereo') })}</span>
          {rows.filter(([, v]) => v != null && v !== '').map(([k, v]) => [
            <span key={k} className="text-muted-foreground">{k}</span>,
            <span key={k + 'v'} className="truncate">{String(v)}</span>,
          ])}
        </div>
      ) : (
        <p className="text-muted-foreground">{tr('No stats (imported file). Any edit computes them.')}</p>
      )}
      {spec && <img src={spec.url} alt={tr('spectrogram')} className="w-full rounded" title={tr('spectrogram (high frequencies on top)')} />}
      <div className="flex flex-wrap gap-2">
        <ExportDialog asset={asset} project={project} initial="audio.file" trigger={<Button size="sm"><PackageOpen />{' '}{tr('Export')}</Button>} />
        <Button
          size="sm"
          variant="outline"
          disabled={busy}
          title={tr('3 similar variations (audio → audio)')}
          onClick={() => submit('audio.variation', { input_asset: `${asset.slug}@v${String(asset.version).padStart(3, '0')}`, strength: 0.35, variations: 3 })}
        >
          <Shuffle />{' '}{tr('Variations')}
        </Button>
      </div>
    </div>
  )
}

/** Thumbnail for audio without waveform.png (imported): icon + play on hover. */
function AudioThumb({ url }: ThumbnailProps) {
  const [playing, setPlaying] = useState(false)
  const src = useRef<AudioBufferSourceNode | null>(null)
  useEffect(() => () => src.current?.stop(), [])
  const toggle = async (e: React.MouseEvent) => {
    e.preventDefault()
    e.stopPropagation()
    if (playing) {
      src.current?.stop()
      return
    }
    const buf = await decode(url)
    const ctx = audioContext()
    const s = ctx.createBufferSource()
    s.buffer = buf
    s.connect(ctx.destination)
    s.onended = () => setPlaying(false)
    s.start()
    src.current = s
    setPlaying(true)
  }
  return (
    <button onClick={toggle} className="group flex size-full flex-col items-center justify-center gap-1 text-muted-foreground hover:text-foreground">
      <AudioLines className="size-10" />
      {playing ? <Pause className="size-4" /> : <Play className="size-4 opacity-0 group-hover:opacity-100" />}
    </button>
  )
}

registerModality({
  name: 'audio',
  title: tr('Audio'),
  icon: AudioLines,
  viewers: [{ id: 'audio', match: (f) => f.role === 'primary' && f.mime.startsWith('audio/'), component: AudioViewer, priority: 10 }],
  thumbnail: AudioThumb,
  panels: [{ id: 'audio-info', title: tr('Audio'), placement: 'inspector', component: AudioInfoPanel }],
})
